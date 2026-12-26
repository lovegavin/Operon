"""Account-local storage and operations for docs/protocol/{graph,capsule,capsule-run}.md."""

from __future__ import annotations

import csv as csv_reader
import errno
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree

from .assets import AssetError, blob_store, local_files
from .assets.plan import _exclusive as _asset_writer
from .authorization import is_admin
from . import _form_info, form_info_help
from .capsules import exchange, frozen, interpreter
from .graphs.bindings import _identifier, _identity, normalize, operator_ref
from .nodes import placement_fields


TABLES = Path(__file__).resolve().parents[1] / 'library' / 'tables'
_REVISION = re.compile('[0-9a-f]{64}')
_CAPSULE = re.compile('cap_[0-9a-f]{64}')
_RUN = re.compile('run_[0-9a-f]{32}')
_REQUEST = re.compile('[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
_MAX_INPUT = 1024 * 1024
_MAX_GRAPH = 65536
_MAX_EXCHANGE_PLAN = exchange.MAX_PLAN
_MAX_EXCHANGE_RECORD = 32 * 1024 * 1024


class AnalysisError(Exception):
    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = details


def _encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')


def _check_input_text(text):
    # Match Studio without trimming any bytes from the frozen input.
    if '\x00' in text or not re.search(r'[^\s\ufeff]', text):
        raise AnalysisError('invalid_inputs', 'Expected non-blank UTF-8 input without NUL characters')


def read_csv_stream(stream):
    """Preserve UTF-8 BOM and line endings for docs/protocol/capsule.md."""
    try:
        raw = getattr(stream, 'buffer', stream).read(_MAX_INPUT + 1)
        if len(raw) > _MAX_INPUT or (isinstance(raw, str) and len(raw.encode('utf-8')) > _MAX_INPUT):
            raise AnalysisError('invalid_inputs', f'Inputs JSON exceeds {_MAX_INPUT} bytes')
        text = raw.decode('utf-8') if isinstance(raw, bytes) else raw
        _check_input_text(text)
        return text
    except (OSError, ValueError) as exc:
        raise AnalysisError('invalid_inputs', 'Cannot read UTF-8 CSV from stdin') from exc


def _digest(obj):
    return hashlib.sha256(_encode(obj)).hexdigest()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON field')
    return obj


def _parse(text, limit, code):
    try:
        if len(text.encode('utf-8')) > limit:
            raise ValueError(f'JSON exceeds {limit} bytes')
        obj = json.loads(text, object_pairs_hook=_unique)
        if not isinstance(obj, dict):
            raise ValueError('expected a JSON object')
        _encode(obj)
        return obj
    except (ValueError, RecursionError) as exc:
        raise AnalysisError(code, str(exc)) from exc


def _publish(path, obj):
    """Publish a complete snapshot atomically, never overwriting a prior file."""
    if not _create(path, obj) and (path.is_symlink() or path.read_bytes() != _encode(obj)):
        raise AnalysisError('integrity_error', 'Existing record does not match its identity')


def _exchange_file(document, limit):
    data = _encode(document)
    if len(data) > limit:
        raise AnalysisError('exchange_too_large', 'Document exceeds the size allowed for offline transfer')
    return {'media_type': 'application/json', 'content': data.decode('utf-8'),
            'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def _exchange_document(text, limit, code):
    if not isinstance(text, str):
        raise AnalysisError(code, 'Expected a UTF-8 JSON document')
    if text.startswith('\ufeff'):
        text, limit = text[1:], limit - 3
    return _parse(text, limit, code)


def _stage_import(staged, files):
    """Under the asset writer lock, resume only an exact prefix left by an interrupted import."""
    _local_paths(staged)
    if staged.is_file():
        raise AnalysisError('integrity_error', 'Unexpected import staging path')
    staged.mkdir(parents=True, exist_ok=True, mode=0o700)
    offsets = {}
    for path in staged.iterdir():
        _regular_file(path)
        if path.name not in files or path.lstat().st_nlink != 1:
            raise AnalysisError('integrity_error', 'Unexpected import staging entry')
        data = files[path.name]
        with path.open('rb') as stream:
            prefix = stream.read(len(data) + 1)
        if not data.startswith(prefix):
            raise AnalysisError('integrity_error', 'Damaged import staging data')
        offsets[path.name] = len(prefix)
    for name, data in files.items():
        mode = 'ab' if name in offsets else 'xb'
        with open(staged / name, mode, opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
            stream.write(data[offsets.get(name, 0):])
            stream.flush()
            os.fsync(stream.fileno())


def _publish_import(path, plan, original):
    """Keep the first verified serialization without changing local plan storage."""
    canonical = _encode(plan)
    if path.parent.exists():
        if not path.is_file() or path.read_bytes() != canonical:
            raise AnalysisError('integrity_error', 'Existing capsule does not match its identity')
        _exchange_bytes(path.parent, canonical)
        return
    digest = hashlib.sha256(original if original is not None else canonical).hexdigest()
    files = {path.name: canonical}
    if original is not None and original != canonical:
        files.update({'exchange': original, 'exchange.sha256': digest.encode('ascii')})
    # The staging directory itself becomes the published capsule in one rename.
    staged = path.parent.with_name('.import-' + digest)
    _stage_import(staged, files)
    staged.rename(path.parent)


def _exchange_bytes(directory, canonical):
    """Only the outer JSON representation can differ from the verified local plan."""
    source = directory / 'exchange'
    checksum = directory / 'exchange.sha256'
    _local_paths(source, checksum)
    if not source.exists() and not checksum.exists():
        return canonical
    try:
        _regular_file(source)
        _regular_file(checksum)
        with source.open('rb') as stream:
            raw = stream.read(_MAX_EXCHANGE_PLAN + 1)
        with checksum.open('rb') as stream:
            expected = stream.read(65)
        if len(raw) > _MAX_EXCHANGE_PLAN or hashlib.sha256(raw).hexdigest().encode('ascii') != expected:
            raise ValueError
        plan = _exchange_document(raw.decode('utf-8'), _MAX_EXCHANGE_PLAN, 'integrity_error')
        if _encode(plan) != canonical:
            raise ValueError
        return raw
    except (AnalysisError, OSError, ValueError):
        raise AnalysisError('integrity_error', 'Damaged capsule exchange data') from None


def _create(path, obj, *, replace=False, draft=None):
    """Link an immutable snapshot once, or update a mutable index under its writer lock."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = _encode(obj)
    if draft is None:
        stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    else:
        stream = open(draft, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600))
    tmp = Path(stream.name)
    try:
        with stream as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            for attempt in range(6):
                try:
                    os.replace(tmp, path)
                    tmp = None
                    return True
                except PermissionError as exc:
                    # A concurrent poll can briefly block MoveFileEx on Windows.
                    if (os.name != 'nt' or path.parent.name not in ('running', 'outgoing') or path.suffix != '.progress'
                            or getattr(exc, 'winerror', None) not in (5, 32) or attempt == 5):
                        raise
                    time.sleep(0.01 * (attempt + 1))
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        return True
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


@contextmanager
def _edit_graphs(directory):
    """Serialize graph saves across CLI, MCP and HTTP processes for one account."""
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / 'edit.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _local_paths(*paths):
    """Reject links and Windows reparse points in account-local analysis paths."""
    for path in paths:
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if (not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise AnalysisError('integrity_error', 'Unexpected entry in local analysis storage')


@contextmanager
def _worker_lease(job, *, name='worker.lock', create=True):
    """A separate non-reentrant handle per probe. Close releases the OS lock."""
    path = job / name
    _local_paths(job, path)
    from .engine.fs import try_file_lease

    with try_file_lease(path, create=create) as acquired:
        yield acquired


def _run_cache(cache, binding, *, fresh=False):
    """Limit each lease to the environment tree bound to its own durable request."""
    environment = cache / _id(_REVISION, binding)
    _local_paths(cache.parent.parent.parent, cache.parent.parent, cache.parent, cache, environment)
    if fresh and environment.exists():
        raise AnalysisError('integrity_error', 'Run environment already exists')
    return environment


def _remove_readonly_mount(operation, filename, error):
    # A stopped worker can leave a read-only copy made by interpreter._prepare.
    # Never change permissions on the installed asset or a link to another file.
    if os.name != 'nt' or operation is not os.unlink or not isinstance(error, PermissionError):
        raise error
    path = Path(filename)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY):
        raise error
    path.chmod(stat.S_IWRITE)
    operation(path)


def _retire_cache(cache, binding):
    environment = _run_cache(cache, binding)
    if not cache.parent.is_dir() or not cache.is_dir():
        return
    try:
        if environment.exists():
            if sys.version_info >= (3, 12):
                shutil.rmtree(environment, onexc=_remove_readonly_mount)
            else:
                shutil.rmtree(environment, onerror=lambda op, path, exc: _remove_readonly_mount(op, path, exc[1]))
        try:
            cache.rmdir()
        except OSError as exc:
            # The run directory may also contain unrelated files, which must survive.
            if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                raise
    except OSError as exc:
        raise AnalysisError('cleanup_failed', 'Cannot remove the run environment cache') from exc


def _valid_resume(source, run):
    return (isinstance(source, dict) and source.keys() == {'run_id', 'sha256', 'count'}
            and isinstance(source['run_id'], str) and _RUN.fullmatch(source['run_id'])
            and source['run_id'] != run and type(source['count']) is int and 1 <= source['count'] <= 16
            and isinstance(source['sha256'], str) and _REVISION.fullmatch(source['sha256']))


def _request_claim(key, signature, capsule, run, resume=None):
    binding = {'key': key, 'signature': signature, 'capsule_id': capsule, 'run_id': run}
    if resume is not None:
        binding['resume'] = resume
    return {**binding, 'sha256': _digest(binding)}


def _read_snapshot(path):
    # A worker or collection can retire a receipt or progress snapshot during a poll.
    if os.name != 'nt' or (path.parent.name, path.suffix) not in (
            ('running', '.progress'), ('running', '.pending'), ('outgoing', '.progress')):
        return path.read_bytes()
    import _winapi
    import msvcrt

    # FILE_SHARE_READ | FILE_SHARE_DELETE, FILE_FLAG_OPEN_REPARSE_POINT.
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 5, 0, _winapi.OPEN_EXISTING, 0x00200000, 0)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        _winapi.CloseHandle(handle)
        raise
    with os.fdopen(fd, 'rb') as stream:
        return stream.read()


def _read(path):
    try:
        _regular_file(path)
        data = _read_snapshot(path)
        obj = json.loads(data)
        if not isinstance(obj, dict) or _encode(obj) != data:
            raise ValueError('invalid document')
        return obj
    except FileNotFoundError as exc:
        raise AnalysisError('not_found', 'No such analysis record in this account') from exc
    except (ValueError, RecursionError) as exc:
        raise AnalysisError('integrity_error', 'Damaged analysis record') from exc


_TABLE_VERSION = '1.1.0'
_TABLE_RELEASES = ('1.0.2', _TABLE_VERSION)
_REGION = 'table.m49_region'
_SPATIAL_DESCRIPTIONS = {
    'spatial.normalize': ('按样本总计数归一化并取对数。', 'Log-normalize counts by full sample totals.'),
    'spatial.neighbors': ('按六角网格构建空间邻接图。', 'Build a six-neighbor spatial graph on a hexagonal grid.'),
    'spatial.smooth': ('按空间邻接图平滑特征，保留中心点。', 'Smooth features over spatial neighbors including self.'),
    'spatial.partition': ('用固定随机种子的 K 均值聚类划分样本。', 'Partition features by seeded k-means clustering.'),
    'spatial.agreement': ('按点位标识对齐分区和参考标签，计算调整兰德指数 ARI。',
                          'Compare assignments by spot ID with reference labels using adjusted Rand index (ARI).'),
}
_LAYOUT_RELEASES = ('2.1.0', '2.2.0', '2.3.0', '2.3.1', '2.3.2', '2.3.3')
_MATRIX_RELEASES = ('2.0.0', '2.0.1', '2.0.2', '2.0.3', *_LAYOUT_RELEASES)
_TABLE_READERS = tuple(('operon-seed', v, 'operon-seed.read_table') for v in _LAYOUT_RELEASES)
_CSV_WRITERS = {('operon-seed', version, 'operon-seed.to_csv') for version in _MATRIX_RELEASES}
_READER_HELP = {
    'format': {
        'zh': '确认首行是否为表头。JSON 支持记录数组或按列存放的对象。',
        'en': 'Confirm whether the first row is a header. JSON accepts records or columns.',
        'choices': [
            {'value': 'csv_header', 'zh': 'CSV · 有表头', 'en': 'CSV · With header'},
            {'value': 'csv_no_header', 'zh': 'CSV · 无表头', 'en': 'CSV · No header'},
            {'value': 'tsv_header', 'zh': 'TSV · 有表头', 'en': 'TSV · With header'},
            {'value': 'tsv_no_header', 'zh': 'TSV · 无表头', 'en': 'TSV · No header'},
            {'value': 'json', 'zh': 'JSON', 'en': 'JSON'},
        ],
    },
    'column_names': {
        'zh': '仅用于无表头文件。按原顺序用逗号分隔全部列名，未指定时使用 column_1、column_2 等。',
        'en': 'Only for files without headers. List all names in order, separated by commas. '
              'Omit for column_1, column_2, etc.',
    },
    'columns': {
        'zh': '数值测量列，用逗号分隔。未指定时读取所有非注释列。指定后只保留选中的测量列和注释列。',
        'en': 'Comma-separated numeric measurements. Omit to read all non-annotation columns. '
              'A selection keeps only these measurements and the annotations.',
    },
    'info_columns': {
        'zh': '填写标识、分组和类别列名，例如 id,batch。保留 001 和 1 的区别。',
        'en': 'List identifiers, groups and categories here, e.g. id,batch. Keeps 001 distinct from 1.',
    },
}


_EXACT_READER_HELP = {
    **_READER_HELP,
    'column_names': {
        'zh': _READER_HELP['column_names']['zh'] + '列名中有逗号时用双引号括起，例如 "样本,编号",x。',
        'en': _READER_HELP['column_names']['en'] + ' Quote names containing commas, e.g. "sample,id",x.',
    },
    'columns': {
        'zh': _READER_HELP['columns']['zh'] + '显式选择测量列可精确保留大整数。含逗号的列名用双引号括起。',
        'en': _READER_HELP['columns']['en'] + ' Select measurements explicitly to keep large integers exact. '
              'Quote names containing commas.',
    },
    'info_columns': {
        'zh': _READER_HELP['info_columns']['zh'] + '含逗号的列名用双引号括起。',
        'en': _READER_HELP['info_columns']['en'] + ' Quote names containing commas.',
    },
}
_TRANSFORM_HELP = {
    'dim': {
        'zh': '沿哪个维度计算。对于样本为行、特征为列的矩阵，默认 feature 按行计算。填写 sample 可按列计算。',
        'en': 'Dimension to operate along. For a sample-by-feature matrix, feature (default) works '
              'row by row and sample works column by column.',
    },
    'sample_dim': {'zh': '样本维度名称，默认为 sample。', 'en': 'Sample dimension name, default sample.'},
    'feature_dim': {'zh': '特征维度名称，默认为 feature。也用于 dim 的默认值。',
                    'en': 'Feature dimension name, default feature. Also the default for dim.'},
}
_IMPUTE_HELP = {
    'method': {
        'zh': '若一整列或一整行均缺失，均值和中位数改用全表统计值，并在摘要中列出对应标签。',
        'en': 'For an entirely missing group, mean and median use the full matrix statistic '
              'and report that label in the summary.',
        'choices': [
            {'value': 'median', 'zh': '中位数', 'en': 'Median'},
            {'value': 'mean', 'zh': '均值', 'en': 'Mean'},
            {'value': 'min', 'zh': '全表最小值乘以倍率', 'en': 'Global minimum times scale'},
        ],
    },
    'dim': {'zh': '填写 feature 按特征填补，或 sample 按样本填补。最小值始终取自全表。',
            'en': 'Use feature to fill per feature or sample to fill per sample. The minimum is always global.'},
    'min_scale': {'zh': '仅用于最小值法。填写正数，默认为 1。',
                  'en': 'Positive multiplier for the minimum method, default 1.'},
}
_PARAMETER_HELP = {
    **dict.fromkeys(_TABLE_READERS, _READER_HELP),
    **{('operon-seed', version, 'operon-seed.read_table'): _EXACT_READER_HELP
       for version in ('2.3.0', '2.3.1', '2.3.2', '2.3.3')},
    **{('operon-seed', version, 'operon-seed.' + name): hints
       for version in ('2.2.0', '2.3.0', '2.3.1', '2.3.2', '2.3.3')
       for name, hints in (('impute', _IMPUTE_HELP), ('min_max_scale', _TRANSFORM_HELP),
                           ('softmax', _TRANSFORM_HELP))},
}


def _reader_example(reader):
    return {
        'graph': {
            'graph_id': 'read_measurements',
            'inputs': {'source': {'file': 'measurements.csv', 'type': 'text'}},
            'nodes': [{'id': 'reader', 'operator': operator_ref(reader),
                       'inputs': {'text': 'input.source'},
                       'params': {'format': 'csv_no_header', 'column_names': 'batch,value',
                                  'info_columns': 'batch', 'columns': 'value'}}],
            'outputs': {'measurements': 'reader.form'},
        },
        'inputs': {'source': '001,2\n1,4\n001,6\n'},
    }


_MATRIX_DESCRIPTIONS = {
    'read_table': ('表格读取器。CSV 和 TSV 首行必须是表头。数字标识和分组列须用 info_columns 保留原文。支持 JSON。',
                   'Table reader. CSV and TSV require a header. Set info_columns for identifiers and groups. Also reads JSON.'),
    'to_csv': ('CSV 写出器。将数值 Form 和样本注释写成 CSV。将 csv 端口设为最终输出即可预览和下载。',
               'CSV writer. Encode a numeric Form and sample annotations as CSV. Select csv as a final output to preview and download it.'),
    'describe': ('数据概览：描述形状、缺失值和总体统计量。', 'Describe shape, missing values and global statistics.'),
    'missing': ('按缺失率上限筛选样本或特征。', 'Filter samples or features by maximum missing fraction.'),
    'impute': ('填补缺失值，保留原有观测值。可选均值、中位数或全表最小值。',
               'Impute missing values with the mean, median or global minimum. Preserve observed values.'),
    'min_max_scale': ('最小最大缩放到 0 至 1。缺失值和常量序列置零。',
                      'Min-max scaling to [0, 1]. Set missing values and constant vectors to zero.'),
    'softmax': ('沿指定维度计算 Softmax 概率。缺失值按零参与计算。',
                'Compute softmax probabilities along one dimension. Treat missing inputs as zero.'),
    'scale_features': ('按总体标准差标准化，可限制绝对值。', 'Standardize by population deviation, with optional clipping.'),
    'zscore': ('用样本标准差计算 Z 分数，缺失得分置零。', 'Compute sample z-scores and set missing scores to zero.'),
    'robust_scale': ('用中位数和四分位距进行稳健标准化。', 'Scale by the median and interquartile range.'),
    'winsorize': ('按百分位数对各特征缩尾。', 'Winsorize each feature at selected percentiles.'),
    'rank_transform': ('秩变换，可转换为正态分数。', 'Transform ranks, optionally to normal scores.'),
    'log_transform': ('加伪计数后做对数变换。', 'Apply a logarithm after adding a pseudocount.'),
    'transpose': ('转置矩阵，保留各轴标签与注释。', 'Transpose a matrix, retaining axis labels and annotations.'),
}
_READER_DESCRIPTIONS = {
    ('operon-seed', version, 'operon-seed.read_table'): (
        '表格读取器。读取 CSV、TSV 或 JSON 为数值 Form。请选择表头格式，用 info_columns 保留标识和分组。',
        'Table reader. Read CSV, TSV or JSON into a numeric Form. Select the header layout and use '
        'info_columns for identifiers and groups.',
    ) if version in _LAYOUT_RELEASES else _MATRIX_DESCRIPTIONS['read_table']
    for version in _MATRIX_RELEASES
}
_DESCRIPTIONS = {
    'table.group': {
        'en': 'Group CSV rows by one column. Count, sum and average nonblank measurements in another.',
        'zh': '按一列对 CSV 分组，计算另一列非空数值的数量、合计和均值。',
    },
    'chart.bar': {
        'en': 'Draw an SVG bar chart of the mean for each group.',
        'zh': '将各组均值绘制成 SVG 条形图。',
    },
    'report.summary': {
        'en': 'Write a plain text report of grouped counts, sums and means.',
        'zh': '生成各组计数、合计和均值的纯文本汇总报告。',
    },
    _REGION: {
        'en': 'Replace three-digit UN M49 region codes in a CSV column with English region names. '
              'Requires m49-regions.csv in the local asset library. Country codes are unsupported.',
        'zh': '将 CSV 一列中的联合国 M49 三位地区代码转换成英文大区名称。需要本地资产库中的 '
              'm49-regions.csv，不支持国家代码。',
    },
}


def _library_entry(path, *, directory=False, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return False
        raise
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('unexpected table library entry')
    return True


def _library_file(path) -> bytes:
    _library_entry(path)
    with path.open('rb') as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError('oversized table library member')
    return data


def parse_table_metadata(data: bytes) -> dict:
    # Match the installed catalog before publishing or replacing a table library.
    metadata = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
    if not isinstance(metadata, dict) or _identity(metadata)[:2] != ('tables', _TABLE_VERSION):
        raise ValueError('invalid operator metadata')
    return metadata


def _portable():
    prefix = Path(sys.prefix)
    system = {'win32': 'windows', 'linux': 'linux', 'darwin': 'macos'}.get(sys.platform)
    if prefix.name == 'python' and system:
        try:
            _library_entry(prefix.parent / 'tables.py')
            _library_entry(prefix.parent / ('tables.cmd' if os.name == 'nt' else 'tables'))
        except (OSError, ValueError):
            return None
        return system
    return None


class _Catalog(dict):
    """A single observation of the installed tables for docs/protocol/operator-library.md."""

    def __init__(self, tables: Path | None = None):
        super().__init__()
        tables = TABLES if tables is None else tables
        self.local = tables == TABLES
        self.missing = []
        self.invalid = []
        try:
            _library_entry(tables.parent, directory=True)
            _library_entry(tables, directory=True)
        except FileNotFoundError:
            self.state = 'absent'
            self.missing = [name for name in _DESCRIPTIONS if name != _REGION]
            return
        except (OSError, ValueError):
            self.state = 'invalid'
            self.invalid = list(_DESCRIPTIONS)
            return
        for name in _DESCRIPTIONS:
            directory = tables / name
            try:
                # The standalone three-operator library has no M49 directory.
                if not _library_entry(directory, directory=True, optional=name == _REGION):
                    continue
                metadata = parse_table_metadata(_library_file(directory / 'operator.json'))
                source = _library_file(directory / 'operator.py').decode('utf-8')
                key = _table_key(name)
                if _identity(metadata) != key:
                    raise ValueError('Mismatched table operator')
                interpreter.check_trusted({key: (metadata, source)})
            except FileNotFoundError:
                self.missing.append(name)
            except (OSError, TypeError, KeyError, ValueError, RecursionError):
                self.invalid.append(name)
            else:
                self[key] = (metadata, source)
        self.state = 'invalid' if self.invalid else 'incomplete' if self.missing else 'ready'

    def check(self, key, available):
        if key == _table_key(key[2]) and key[2] in self.invalid:
            if key not in available or not _supported(key, available[key]):
                raise AnalysisError('library_invalid', f'Cannot verify installed operator {key[2]}')

    def public(self):
        return {'state': self.state, 'operators': [key[2] for key in self],
                'library_id': 'tables', 'library_version': _TABLE_VERSION,
                'missing': self.missing, 'invalid': self.invalid, 'portable': _portable() if self.local else None}


def _catalog():
    return _Catalog()


def table_library(tables: Path | None = None):
    """Inspect an installation without changing where graphs find operators."""
    return (_catalog() if tables is None else _Catalog(tables)).public()


def _table_key(operator_id):
    return 'tables', _TABLE_VERSION, operator_id


def _group_graph(group, value):
    def node(key, name, inputs, **params):
        return {'id': key, 'operator': operator_ref(_table_key(name)),
                'params': params, 'inputs': inputs}

    return {'graph_id': 'grouped_csv', 'name': 'Grouped CSV',
             'inputs': {'csv': {'file': 'data.csv', 'type': 'text'}},
             'nodes': [node('grouped', 'table.group', {'csv': 'input.csv'}, group=group, value=value),
                       node('chart', 'chart.bar', {'groups': 'grouped.groups'}),
                       node('summary', 'report.summary', {'groups': 'grouped.groups'})],
             'outputs': {'groups': 'grouped.groups', 'chart': 'chart.svg', 'report': 'summary.report'}}


def _region_graph(group, value):
    graph = _group_graph(group, value)
    graph.update(graph_id='grouped_m49_csv', name='Grouped CSV by UN M49 region')
    graph['nodes'][0]['inputs']['csv'] = 'regions.csv'
    graph['nodes'].insert(0, {
        'id': 'regions', 'operator': operator_ref(_table_key(_REGION)),
        'params': {'column': group}, 'inputs': {'csv': 'input.csv'},
    })
    return graph


def _available(data, standalone, **selection):
    if data is None or not os.path.lexists(Path(data) / 'libraries'):
        return dict(standalone), {}, set()
    from .analysis_catalog import select
    return select(Path(data), standalone, **selection)


def _supported(key, pair):
    try:
        interpreter.check_trusted({key: pair})
    except ValueError:
        return False
    return True


def _ambiguous(key):
    return AnalysisError('operator_ambiguous',
                         f'Conflicting installations for {key[0]}@{key[1]}:{key[2]}', operator_ref(key))


def _graph_catalog(graph, *, data, building=False, sources=None, require_approved=False):
    tables = _catalog()
    requested = set()
    if isinstance(graph.get('nodes'), list):
        for node in graph['nodes']:
            ref = node.get('operator') if isinstance(node, dict) else None
            if isinstance(ref, dict):
                try:
                    requested.add(_identity(ref))
                except (KeyError, ValueError, TypeError):
                    pass  # normalize() reports invalid bindings, never substitutes a release.
    catalog, _, conflicts = _available(data, tables, requested=requested, building=building, sources=sources)
    for key in sorted(requested):
        if key in conflicts:
            raise _ambiguous(key)
        tables.check(key, catalog)
        if require_approved and key in catalog and not _supported(key, catalog[key]):
            raise AnalysisError('invalid_plan', f'Unapproved operator {key[0]}@{key[1]}:{key[2]}')
    return catalog


def _table_assets(data, names=None, version=None):
    tables = _catalog()
    available, _, conflicts = _available(data, tables)
    if names is not None:
        if version != _TABLE_VERSION:
            raise AnalysisError('operator_not_found', 'Select the exact installed table library version')
        available = tables
    requested = {_table_key(name) for name in (names or _DESCRIPTIONS)}
    for key in sorted(requested):
        if key in conflicts:
            raise _ambiguous(key)
        tables.check(key, available)
    return {key: pair for key, pair in available.items()
            if key in requested and _supported(key, pair)}


def discover(query=None, operator_id=None, library_version=None, *, library_id=None, data=None):
    """Find declarations by library release and local ID (docs/protocol/operator-library.md)."""
    filters = (library_id, library_version, operator_id)
    for field, value in zip(('query', 'library_id', 'library_version', 'operator_id'), (query, *filters)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise AnalysisError('invalid_argument', f'Expected a nonempty {field}')

    def matches(key):
        return all(selection is None or selection == item for selection, item in zip(filters, key))

    words = (query or '').casefold().split()
    tables = _catalog()
    original = {} if not words and not any(filters) else None
    catalog, titles, conflicts = _available(data, tables, original_catalog=original)
    if filters in conflicts:
        raise _ambiguous(filters)
    if operator_id and matches(_table_key(operator_id)):
        tables.check(_table_key(operator_id), catalog)
    operators, descriptions, unsupported = [], [], []
    supported = set()
    for key, pair in catalog.items():
        approved = _supported(key, pair)
        if approved:
            supported.add(key)
        elif key == _table_key(key[2]) and key[2] in tables.invalid:
            continue
        if not matches(key):
            continue
        meta, _ = pair
        title = titles.get(key, key[2])
        description = (_DESCRIPTIONS[key[2]] if approved and key == _table_key(key[2]) and key[2] in _DESCRIPTIONS
                       else {'en': title, 'zh': title})
        if approved:
            if key in _READER_DESCRIPTIONS:
                labels = _READER_DESCRIPTIONS[key]
            elif key[0] == 'operon-seed' and key[1] in _MATRIX_RELEASES:
                labels = _MATRIX_DESCRIPTIONS.get(key[2].removeprefix('operon-seed.'))
            elif key[0] == 'operon-spatial' and key[1] in ('1.0.0', '1.0.1', '1.0.2'):
                labels = _SPATIAL_DESCRIPTIONS.get(key[2])
            else:
                labels = None
            if labels:
                description = {'zh': labels[0], 'en': labels[1]}
        terms = [*key, f'{key[0]}@{key[1]}', *description.values(), *meta['inputs'], *meta['outputs'],
                 *meta['parameters'], *meta['environment']]
        info_help = form_info_help.description(key) if approved else None
        if info_help:
            terms.extend(info_help.values())
        for asset in meta['assets']:
            terms.extend((asset['id'], asset['mount'], asset['selector']['sha256']))
        hints = _PARAMETER_HELP.get(key, {}) if approved else {}
        for help_text in hints.values():
            terms.extend((help_text['zh'], help_text['en']))
            for choice in help_text.get('choices', ()):
                terms.extend(choice.values())
        text = ' '.join(terms).casefold()
        if all(word in text for word in words):
            operators.append(meta)
            entry = {**operator_ref(key), **description}
            if info_help:
                entry['form_info'] = info_help
            if hints:
                entry['parameter_help'] = deepcopy(hints)
            descriptions.append(entry)
            if not approved:
                unsupported.append(operator_ref(key))

    example = None
    if operator_id == _REGION or (len(operators) == 1 and _identity(operators[0]) == _table_key(_REGION)):
        graph = _region_graph('region', 'value')
        sample = 'region,value\n002,1\n142,4\n002,3\n'
    else:
        graph = _group_graph('group', 'value')
        sample = 'group,value\nA,1\nB,4\nA,3\n'
    required = {_identity(node['operator']) for node in graph['nodes']}
    if required <= supported and any(_identity(op) in required for op in operators):
        example = {'graph': graph, 'inputs': {'csv': sample}}
    else:
        visible = supported.intersection(_identity(op) for op in operators)
        for key in reversed(_TABLE_READERS):
            if key in visible:
                example = _reader_example(key)
                break
    result = {'operators': operators, 'operator_descriptions': descriptions, 'target': 'local',
              'form_info': _form_info.catalog(),
              'max_inputs_json_bytes': _MAX_INPUT, 'example': example, 'table_library': tables.public()}
    if unsupported:
        result['unsupported_operators'] = unsupported
    if original:
        result['official_catalog'] = original
    ambiguous = [operator_ref(key) for key in sorted(conflicts)
                 if matches(key) and all(word in ' '.join((*key, f'{key[0]}@{key[1]}')).casefold() for word in words)]
    if ambiguous:
        result['ambiguous_operators'] = ambiguous
    return result


def _id(pattern, value):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise AnalysisError('invalid_argument', 'Invalid analysis identifier')
    return value


def _static_chart(svg):
    # A downloaded file may be opened outside Studio's image sandbox.
    ns = '{http://www.w3.org/2000/svg}'
    tags = {ns + tag for tag in ('svg', 'title', 'g', 'rect', 'text', 'line')}
    attrs = {'width', 'height', 'viewBox', 'role', 'fill', 'font-family', 'font-size',
             'x', 'y', 'rx', 'x1', 'x2', 'y1', 'y2', 'stroke', 'text-anchor'}
    if not isinstance(svg, str) or '<!' in svg or '<?' in svg:
        return False
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError:
        return False
    if root.tag != ns + 'svg':
        return False
    for node in root.iter():
        if node.tag not in tags or node.attrib.keys() - attrs:
            return False
        for key in ('fill', 'stroke'):
            if key in node.attrib and not re.fullmatch('white|#[0-9a-fA-F]{6}', node.get(key)):
                return False
    return True


def _rounded_groups_agree(total, count, mean):
    if any(type(x) not in (int, float) or not -sys.float_info.max <= x <= sys.float_info.max
           or type(x) is int and abs(x) < 2**53 for x in (total, mean)):
        return False
    if type(mean) is int:
        return type(total) is int and mean * count == total
    if type(total) is int and total % count == 0 and abs(total // count) >= 2**53:
        return False
    if not total or not mean:
        return total == mean
    if total / count == mean:
        return True
    if type(total) is int:
        return False
    # A decimal sum and its mean round independently. Check whether a single
    # unrounded sum could give both floats, including subnormal tie boundaries.
    left, right = Fraction(total), Fraction(mean) * count
    direction = math.inf if left < right else -math.inf
    adjacent = math.nextafter(total, direction)
    other = math.nextafter(mean, -direction)
    if not math.isfinite(adjacent) or not math.isfinite(other):
        return False
    a = (left + Fraction(adjacent)) / 2
    b = (right + Fraction(other) * count) / 2
    if a == b:
        return float(a) == total and float(a / count) == mean
    return a > b if left < right else a < b


def _valid_groups(rows, *, legacy=False):
    if not isinstance(rows, list) or not rows:
        return False
    previous = ''
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {'group', 'count', 'sum', 'mean'}:
            return False
        label, count = row['group'], row['count']
        if (not isinstance(label, str) or label <= previous or not label.strip()
                or not label.isprintable() or legacy and label != label.strip()):
            return False
        previous = label
        if type(count) is not int or not 0 < count <= _MAX_INPUT:
            return False
        total, mean = row['sum'], row['mean']
        if legacy:
            if type(total) is not float or type(mean) is not float or total / count != mean:
                return False
        elif not _rounded_groups_agree(total, count, mean):
            return False
    return True


def _group_outputs(graph):
    nodes = {node['id']: node for node in graph['nodes']}
    outputs = graph['outputs']
    expected = {'groups': ('table.group', 'groups'), 'chart': ('chart.bar', 'svg'),
                'report': ('report.summary', 'report')}
    if outputs.keys() != expected.keys():
        return False
    for name, (operator, port) in expected.items():
        owner, output = outputs[name].split('.')
        node = nodes[owner]
        if _identity(node['operator']) not in {('tables', v, operator) for v in _TABLE_RELEASES} or output != port:
            return False
        if name != 'groups' and node['inputs']['groups'] != outputs['groups']:
            return False
    return True


def _regular_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise AnalysisError('integrity_error', 'Unexpected analysis record type')


def _children(directory):
    _local_paths(directory)
    try:
        return sorted(directory.iterdir())
    except FileNotFoundError:
        return []


def _graph_marker(path):
    marker = _read(path)
    graph_id, revision = marker.get('graph_id'), marker.get('revision')
    if (marker.keys() != {'graph_id', 'revision'} or not isinstance(graph_id, str)
            or _digest(graph_id) != path.name or not isinstance(revision, str)
            or not _REVISION.fullmatch(revision)):
        raise AnalysisError('integrity_error', 'Invalid current graph revision')
    return graph_id, revision


def _table_group_node(node):
    library, release, name = _identity(node['operator'])
    return library == 'tables' and release in _TABLE_RELEASES and name == 'table.group'


def _matching_groups(graph, group, value):
    # The verified frozen graph is in dependency order (docs/protocol/graph.md).
    needed = {ref.split('.')[0] for ref in graph['outputs'].values()}
    matches = []
    for node in reversed(graph['nodes']):
        if node['id'] not in needed:
            continue
        needed.update(ref.split('.')[0] for ref in node['inputs'].values())
        if _table_group_node(node):
            params = node['params']
            if params['group'].strip() == group and params['value'].strip() == value:
                matches.append(node['id'])
    return matches[::-1]


def _check_table_columns(graph, catalog):
    """Validate input-independent selectors for approved implementations (docs/protocol/graph.md)."""
    for node in graph['nodes']:
        ref = node['operator']
        key = _identity(ref)
        if (key[0] != 'tables' or key[1] not in _TABLE_RELEASES or key[2] not in ('table.group', _REGION)
                or not _supported(key, catalog[key])):
            continue
        params = node['params']
        if key[2] == _REGION:
            if not params['column'].strip():
                raise ValueError(f"{node['id']}.params.column: expected an M49 region column")
        else:
            group, value = params['group'].strip(), params['value'].strip()
            if not group or not value or group == value:
                raise ValueError(f"{node['id']}.params: select distinct nonempty group and value columns")


class _RunStorage:
    """Run records and temporary outcomes are private to one account binding."""

    def __init__(self, base):
        self.base = base
        self.capsules = base / 'capsules'
        self._checkpoint_scope = _digest(base.name)

    def _staging(self, run):
        path = self.base / 'running' / (_id(_RUN, run) + '.pending')
        _local_paths(self.base.parent, self.base, path.parent, path)
        return path

    def _progress(self, run):
        path = self._staging(run).with_suffix('.progress')
        _local_paths(path)
        return path

    def _draft(self, run, binding):
        name = '.' + _digest([_id(_RUN, run), _id(_REVISION, binding)]) + '.tmp'
        path = self.base / 'running' / name
        _local_paths(self.base.parent, self.base, path.parent, path)
        return path

    def _discard_draft(self, run, binding):
        # Only the recovering lease holder can discard an unpublished checkpoint.
        path = self._draft(run, binding)
        try:
            _regular_file(path)
            if path.lstat().st_nlink != 1:
                raise AnalysisError('integrity_error', 'Unexpected checkpoint link')
            path.unlink()
        except FileNotFoundError:
            pass

    def _retire_progress(self, run):
        self._progress(run).unlink(missing_ok=True)

    def _published(self, path):
        obj = _read(path)
        pending = self._staging(path.stem)
        if not pending.exists():
            return obj
        try:
            saved = _read(pending)
        except AnalysisError as exc:
            # Publication can retire the matching temporary copy during a read.
            if exc.code == 'not_found':
                return obj
            raise
        if _encode(saved.get('outcome')) != _encode(obj):
            raise AnalysisError('integrity_error', 'Published and pending run records disagree')
        return obj

    def _resume(self, capsule, resume_from, verified, *, scope=None, obj=None):
        """Resolve an explicit parent under its original account, before claiming work."""
        if resume_from is None:
            return None
        graph, _, operators = verified
        source = _id(_RUN, resume_from)
        if obj is None:
            path = self.capsules / _id(_CAPSULE, capsule) / 'runs' / (source + '.json')
            _local_paths(self.base.parent, self.base, self.capsules, path.parent.parent, path.parent, path)
            try:
                obj = self._published(path)
            except AnalysisError as exc:
                if exc.code != 'not_found':
                    raise
                raise AnalysisError('resume_unavailable', 'No completed run record for this capsule') from exc
        record = Workspace._verify_record(capsule, source, graph, operators, obj)
        if (record['status'] != 'failed' or not record.get('checkpoint_sha256')
                or record.get('checkpoint_scope') != (self._checkpoint_scope if scope is None else _digest(scope))):
            raise AnalysisError('resume_unavailable', 'No verified checkpoint for this execution account')
        self._verify_reuse(record, graph, operators, admission=True)
        return {'run_id': source, 'sha256': obj['sha256'], 'count': record['checkpoint_count']}

    def _verify_reuse(self, record, graph, operators, request=None, *, scope=None, admission=False):
        """Check the immediate source only. A known fresh request must have no source."""
        expected = request.get('resume') if request is not None else None
        if request is not None and (expected is None) != ('resume_from' not in record):
            raise AnalysisError('integrity_error', 'Run source does not match its request')
        if 'resume_from' not in record:
            return
        source, count = record['resume_from'], record['reused_steps']
        if expected is not None and (source != expected['run_id'] or record['resume_sha256'] != expected['sha256']
                                     or count != min(len(record['steps']), expected['count'])):
            raise AnalysisError('integrity_error', 'Unexpected number or source of reused steps')
        if not record['steps']:
            # A failure during preparation can be the loss of the parent itself.
            return
        capsule = record['capsule_id']
        path = self.capsules / capsule / 'runs' / (source + '.json')
        _local_paths(path.parent, path)
        try:
            obj = self._published(path)
        except AnalysisError as exc:
            raise AnalysisError('integrity_error', 'Cannot verify the source of reused steps') from exc
        parent = Workspace._verify_record(capsule, source, graph, operators, obj)
        available = parent.get('checkpoint_count')
        if (parent['status'] != 'failed' or not available
                or parent['checkpoint_scope'] != (scope if scope is not None else self._checkpoint_scope)
                or obj['sha256'] != record['resume_sha256']
                or (expected is not None and available != expected['count'])
                or count != min(len(record['steps']), available)
                or _encode(record['steps'][:count]) != _encode(parent['steps'][:count])):
            raise AnalysisError('integrity_error', 'Reused steps differ from the selected run')

    def _envelope(self, capsule, run, revision, outcome, resume=None):
        record = dict(outcome, capsule_id=capsule, revision=revision, run_id=run)
        completed = len(record['steps'])
        if completed and record['steps'][-1]['status'] != 'succeeded':
            completed -= 1
        if resume:
            record.update(resume_from=resume['run_id'], resume_sha256=resume['sha256'],
                          reused_steps=min(completed, resume['count']))
        if (completed and record['status'] == 'failed' and record['error']['code'] in
                ('step_failed', 'step_timeout', 'worker_interrupted', 'cancelled', 'compute_node_unavailable')):
            record.update(checkpoint_scope=self._checkpoint_scope, checkpoint_count=completed)
            record['checkpoint_sha256'] = interpreter.checkpoint_digest(record)
        return {'record': record, 'sha256': _digest(record)}

    def _interruption(self, capsule, run, revision, steps, resume=None, *, placement=None):
        error = {'code': 'worker_interrupted', 'message': 'Worker exited without a published result'}
        outcome = {'status': 'failed', 'steps': steps, 'error': error, **(placement or {})}
        return self._envelope(capsule, run, revision, outcome, resume)

    def _snapshot(self, capsule, run, graph, operators, binding, request):
        try:
            saved = _read(self._progress(run))
        except AnalysisError as exc:
            if exc.code != 'not_found':
                raise
            return None
        obj, running = saved.get('outcome'), saved.get('running')
        if (type(running) is not bool or saved.keys() != {'outcome', 'running', 'sha256'}
                or saved['sha256'] != _digest([binding, running, obj])):
            raise AnalysisError('integrity_error', 'Damaged step checkpoint')
        record = Workspace._verify_record(capsule, run, graph, operators, obj)
        self._verify_reuse(record, graph, operators, request)
        if (record.get('error', {}).get('code') != 'worker_interrupted'
                or (running and len(record['steps']) < request.get('resume', {}).get('count', 0))
                or (record['steps'] and record.get('checkpoint_scope') != self._checkpoint_scope)
                or (running and len(record['steps']) == len(graph['nodes']))):
            raise AnalysisError('integrity_error', 'Unexpected step checkpoint')
        return obj, running

    def _live(self, capsule, run, graph, operators, request):
        saved = self._snapshot(capsule, run, graph, operators, _digest(request), request)
        if saved is None:
            return None
        obj, running = saved
        record = obj['record']
        completed, total = len(record['steps']), len(graph['nodes'])
        if not running and (not completed or completed < request.get('resume', {}).get('count', 0)):
            return None
        progress = {'completed': completed, 'total': total, 'reused': record.get('reused_steps', 0),
                    'current': completed + 1 if running else None,
                    'operator': graph['nodes'][completed]['operator'] if running else None}
        return {'progress': progress, **placement_fields(record)}

    def _lost(self, capsule, run, graph, operators, binding, request):
        saved = self._snapshot(capsule, run, graph, operators, binding, request)
        return saved[0] if saved else self._interruption(capsule, run, _digest(graph), [], request.get('resume'))

    def _execute(self, capsule, run, graph, raw, operators, cache, *, binding=None, resume=None, **options):
        revision = _digest(graph)
        reuse = ()
        if resume is not None:
            try:
                source = _id(_RUN, resume['run_id'])
                path = self.capsules / capsule / 'runs' / (source + '.json')
                _local_paths(path.parent, path)
                parent = self._published(path)
                expected = self._resume(capsule, source, (graph, raw, operators), obj=parent)
                if source == run or _encode(expected) != _encode(resume):
                    raise AnalysisError('resume_unavailable', 'Checkpoint changed after admission')
                reuse = parent['record']['steps'][:resume['count']]
            except (OSError, AnalysisError):
                error = {'code': 'resume_unavailable', 'message': 'Cannot verify prior checkpoint before execution'}
                return self._envelope(capsule, run, revision, {'status': 'failed', 'steps': [], 'error': error}, resume)

        placement = {}

        def checkpoint(steps, *, running):
            obj = self._interruption(capsule, run, revision, steps, resume, placement=placement)
            saved = {'outcome': obj, 'running': running, 'sha256': _digest([binding, running, obj])}
            try:
                _create(self._progress(run), saved, replace=True, draft=self._draft(run, binding))
            except AnalysisError as exc:
                raise ValueError('Cannot publish this step checkpoint') from exc

        result = interpreter.execute(graph, raw, operators, cache, reuse=reuse, on_placement=placement.update,
                                     checkpoint=checkpoint if binding else None, **options)
        return self._envelope(capsule, run, revision, result, resume)

    def _check_destination(self, result, binding):
        directory = result.parent
        _local_paths(self.base.parent, self.base, self.capsules, directory.parent, directory, result)
        staged = self._staging(result.stem)
        if (result.exists() or staged.exists() or self._progress(result.stem).exists()
                or self._draft(result.stem, binding).exists()):
            raise AnalysisError('integrity_error', 'Run identity already exists')
        # Probe with the same user as _create before claiming or starting this run.
        for target in (directory, staged.parent):
            with tempfile.NamedTemporaryFile(dir=target if target.exists() else target.parent):
                pass

    def _stage(self, cache, binding, obj):
        # Keep the completed outcome separate from the disposable environment until publication.
        try:
            path = self._staging(cache.name)
            _publish(path, {'outcome': obj, 'sha256': _digest([binding, obj])})
        except OSError:
            # A failed temporary write must not discard a completed result if runs is writable.
            if self._staging(cache.name).exists():
                raise
            return None
        finally:
            _retire_cache(cache, binding)
        self._retire_progress(cache.name)
        return path

    @staticmethod
    def _pending_outcome(path, binding):
        saved = _read(path)
        obj = saved.get('outcome')
        if (not isinstance(obj, dict)
                or saved != {'outcome': obj, 'sha256': _digest([binding, obj])}):
            raise AnalysisError('integrity_error', 'Damaged pending run record')
        return obj


class Workspace(_RunStorage):
    def __init__(self, data: Path, account: dict):
        # Bind the verified account incarnation, not a user-controlled path or a reusable name.
        if not account.get('username') or not account.get('created_at'):
            raise AnalysisError('not_logged_in', 'Verified account required')
        self.data = data
        self.username = account['username']
        self.created_at = account['created_at']
        self.admin = is_admin(account)
        super().__init__(data / 'analysis' / _digest([account['username'], account['created_at']]))
        self.graphs = self.base / 'graphs'
        # Account names and even creation timestamps can coincide across different roots.
        from .root_state import read_root_id
        self._checkpoint_scope = _digest([os.path.normcase(str(data.resolve())), read_root_id(data.parent),
                                          self.base.name])

    def group(self, csv, group, value, request_id=None):
        """Run the standard local graph with the supplied CSV, never sample data."""
        group, value = group.strip(), value.strip()
        try:
            inputs = _encode({'csv': csv})
            if len(inputs) > _MAX_INPUT:
                raise ValueError(f'Inputs JSON exceeds {_MAX_INPUT} bytes')
            _check_input_text(csv)
            rows = csv_reader.reader(io.StringIO(csv.removeprefix('\ufeff'), newline=''), strict=True)
            header = [name.strip() for name in next(rows, [])]
            if not header or not all(header) or len(set(header)) != len(header):
                raise ValueError('CSV requires non-empty, unique column names')
            if group == value or group not in header or value not in header:
                raise ValueError('Select distinct group and value columns from the CSV header')
        except (ValueError, csv_reader.Error) as exc:
            raise AnalysisError('invalid_inputs', str(exc)) from exc

        def build():
            graph = _group_graph(group, value)
            saved = self.save(_encode(graph).decode('utf-8'), _require_approved=True, _keep_current=True)
            return self.build(saved['revision'], inputs.decode('utf-8'), _require_approved=True)['capsule_id']

        if request_id is None:
            return self.run(build())
        return self._run_once(request_id, ['group', csv, group, value], build)

    def _current_revision(self, graph_id):
        path = self.graphs / 'current' / _digest(graph_id)
        _local_paths(self.base.parent, self.base, self.graphs, path.parent)
        try:
            owner, revision = _graph_marker(path)
        except AnalysisError as exc:
            if exc.code == 'not_found':
                return None
            raise
        if owner != graph_id:
            raise AnalysisError('integrity_error', 'Invalid current graph revision')
        try:
            graph = self.show(revision)['graph']
        except AnalysisError as exc:
            raise AnalysisError('integrity_error', 'Invalid current graph revision') from exc
        if graph.get('graph_id') != graph_id:
            raise AnalysisError('integrity_error', 'Current revision belongs to another graph')
        return revision

    def draft(self, graph):
        """Publish a first revision for human review, never edit an existing graph."""
        return self.save(graph, create_only=True)

    def save(self, graph, base_revision=None, create_only=False, *, _require_approved=False, _keep_current=False):
        if not isinstance(create_only, bool):
            raise AnalysisError('invalid_argument', 'create_only must be a boolean')
        if create_only and base_revision is not None:
            raise AnalysisError('invalid_argument', 'Choose either create_only or base_revision')
        obj = _parse(graph, _MAX_GRAPH, 'invalid_graph')
        catalog = _graph_catalog(obj, data=self.data, require_approved=_require_approved)
        try:
            if isinstance(obj.get('nodes'), list) and len(obj['nodes']) > 16:
                raise ValueError('At most 16 nodes per local analysis')
            obj = normalize(obj, {k: meta for k, (meta, _) in catalog.items()})
            _check_table_columns(obj, catalog)
        except ValueError as exc:
            raise AnalysisError('invalid_graph', str(exc)) from exc
        revision = _digest(obj)
        graph_id = obj['graph_id']
        _local_paths(self.base.parent, self.base, self.graphs, self.graphs / 'edit.lock',
                     self.graphs / (revision + '.json'))
        with _edit_graphs(self.graphs):
            if base_revision is not None and self.show(base_revision)['graph']['graph_id'] != graph_id:
                raise AnalysisError('invalid_argument', 'The base revision belongs to another graph')
            current = self._current_revision(graph_id)
            if ((create_only and current is not None)
                    or (base_revision is not None and current not in (None, base_revision, revision))):
                message = (f'Graph ID already exists. Review the current revision {current} before editing'
                           if create_only else 'Open the current revision and review changes before saving')
                raise AnalysisError('revision_conflict', message,
                                    {'graph_id': graph_id, 'base_revision': base_revision, 'current_revision': current})
            _publish(self.graphs / (revision + '.json'), obj)
            # A shortcut may freeze its own revision, but is not an edit of the user's current graph.
            if current != revision and not (_keep_current and current is not None):
                _create(self.graphs / 'current' / _digest(graph_id),
                        {'graph_id': graph_id, 'revision': revision}, replace=True)
        return {'revision': revision, 'graph': obj}

    def show(self, revision):
        _local_paths(self.base.parent, self.base, self.graphs)
        graph = _read(self.graphs / (_id(_REVISION, revision) + '.json'))
        if _digest(graph) != revision:
            raise AnalysisError('integrity_error', 'Graph revision digest mismatch')
        return {'revision': revision, 'graph': graph}

    def check(self, revision):
        """Recheck a selected revision against the current library per docs/protocol/capsule.md."""
        graph = self.show(revision)['graph']
        try:
            if len(_encode(graph)) > _MAX_GRAPH or (isinstance(graph.get('nodes'), list) and len(graph['nodes']) > 16):
                raise ValueError('Analysis exceeds graph limits')
            sources = {}
            catalog = _graph_catalog(graph, data=self.data, building=True, sources=sources)
            requirements = frozen.check_requirements(graph, catalog, sources=sources)
            _check_table_columns(graph, catalog)
        except ValueError as exc:
            raise AnalysisError('build_failed', str(exc)) from exc
        return {'revision': revision, 'valid': True, 'node_count': len(graph['nodes']),
                'inputs_checked': False, **requirements}

    def build(self, revision, inputs, *, _require_approved=False):
        graph = self.show(revision)['graph']
        raw = _parse(inputs, _MAX_INPUT, 'invalid_inputs')
        try:
            sources = {}
            catalog = _graph_catalog(graph, data=self.data, building=True, sources=sources,
                                     require_approved=_require_approved)
            plan = frozen.freeze(graph, raw, catalog, sources=sources)
            # freeze has validated keys and value types. Only apply the local
            # input policy to new builds, not to imported or existing plans.
            for text in raw.values():
                _check_input_text(text)
            _check_table_columns(graph, catalog)
        except ValueError as exc:
            raise AnalysisError('build_failed', str(exc)) from exc
        capsule = plan['capsule_id']
        path = self.capsules / capsule / 'plan.json'
        _local_paths(self.base.parent, self.base, self.capsules, path.parent, path)
        with _asset_writer(self.data):
            _publish(path, plan)
        return {'revision': revision, 'capsule_id': capsule}

    def _plan(self, capsule, *, review=False, history=False):
        path = self.capsules / _id(_CAPSULE, capsule) / 'plan.json'
        _local_paths(self.base.parent, self.base, self.capsules, path.parent)
        plan = _read(path)
        return plan, self._verify_plan(capsule, plan, review=review, history=history)

    def _verified(self, capsule):
        return self._plan(capsule)[1]

    def capsule_asset_plan(self, creator, capsule):
        """Wrap the exact file from docs/protocol/capsule.md in a local selection."""
        from .assets.plan import finalize_plan

        plan, _ = self._plan(capsule, review=True)
        content = plan['files'][frozen.ASSET_PLAN]
        original = {'content': content, 'sha256': plan['manifest'][frozen.ASSET_PLAN]}
        body = json.loads(content)
        if creator is not None:
            body['created_by'] = creator
        return finalize_plan({**body, 'capsule_id': capsule}), original

    def asset_plan(self, creator, *, capsule=None, names=None, version=None):
        if capsule is not None:
            if names or version is not None:
                raise AnalysisError('invalid_argument', 'Select a library or a frozen capsule')
            return self.capsule_asset_plan(creator, capsule)[0]
        if not names or len(names) != len(set(names)):
            raise AnalysisError('invalid_argument', 'Select distinct installed operators')
        operators = _table_assets(self.data, names, version)
        if len(operators) != len(names) or {key[2] for key in operators} != set(names):
            raise AnalysisError('operator_not_found', 'Selected operator or implementation is unavailable')
        return local_files.selection(operators, creator)

    def _requirements(self, capsule):
        if capsule is None:
            operators = _table_assets(self.data)
        else:
            operators = self._verified(capsule)[2]
        try:
            return local_files.requirements(operators)
        except AssetError as exc:
            raise AnalysisError(exc.code, 'Cannot combine the declared file requirements') from exc

    def assets(self, capsule=None):
        """Inspect declared files without running a step or preparing an environment."""
        files = []
        for item in self._requirements(capsule)['requirements']:
            issue = None
            try:
                blob_store.supply(self.data, item['selector'], None)
            except blob_store.BlobStoreError as exc:
                issue = exc.code
            files.append({'id': item['id'], 'mount': item['mount'], 'selector': item['selector'],
                          'verified': issue is None, 'error': issue})
        return {'capsule_id': capsule, 'files': files}

    def link(self, sources, capsule=None):
        """Acquire exactly the selected files per docs/protocol/asset-plan.md."""
        if not self.admin:
            raise AnalysisError('forbidden', 'Only an administrator can add shared files')
        selected = _parse(sources, _MAX_GRAPH, 'invalid_argument')
        requirements = self._requirements(capsule)
        actor = self.username
        try:
            plan = local_files.link_plan(self.data, actor, requirements, selected, capsule_id=capsule,
                                         created_at=self.created_at)
            receipts = local_files.link(self.data, actor, requirements, plan)
        except AssetError as exc:
            # The resolver's diagnostic may include a host path.
            raise AnalysisError(exc.code, 'Check the workspace files and digests in analysis.assets') from exc
        return {'capsule_id': capsule, 'files': receipts}

    @staticmethod
    def _verify_plan(capsule, plan, *, review=False, history=False):
        try:
            if not isinstance(plan, dict) or plan.get('capsule_id') != capsule:
                raise ValueError('Unexpected capsule identity')
            # Static inspection of local plans cannot confer run admission (docs/protocol/capsule-run.md).
            inspect = frozen.verify
            if history and isinstance(plan.get('files'), dict) and frozen.ASSET_PLAN not in plan['files']:
                inspect = frozen.inspect_archive
            graph, raw, operators = inspect(plan, check_operators=None if review else interpreter.check_trusted)
            if (len(graph['nodes']) > 16 or len(_encode(graph)) > _MAX_GRAPH
                    or len(_encode(raw)) > _MAX_INPUT):
                raise ValueError('Analysis exceeds input or graph limits')
            return graph, raw, operators
        except (ValueError, RecursionError) as exc:
            raise AnalysisError('invalid_plan', str(exc)) from exc

    @staticmethod
    def _reject_archived(directory):
        """Keep verified historical queues and interrupted markers read-only."""
        try:
            _local_paths(directory.parent.parent, directory.parent, directory)
            plan = _read(directory / 'plan.json')
            if not isinstance(plan.get('files'), dict) or frozen.ASSET_PLAN in plan['files']:
                return
            Workspace._verify_plan(directory.name, plan, history=True)
        except AnalysisError:
            # Keep the normal failure/recovery rules for damaged current plans.
            return
        raise AnalysisError('invalid_plan', 'Archived capsules are read-only')

    def preview(self, capsule, *, expanded=False, require_approved=False):
        """Describe the verified plan, not transport overhead or an authorization."""
        if not isinstance(expanded, bool):
            raise AnalysisError('invalid_argument', 'expanded must be a boolean')
        try:
            plan, (graph, raw, operators) = self._plan(capsule, review=not require_approved)
        except AnalysisError as exc:
            if exc.code != 'invalid_plan':
                raise
            # Validation errors can quote untrusted graph fields.
            raise AnalysisError('invalid_plan', 'Cannot verify the frozen plan') from exc
        return self._describe_plan(plan, graph, raw, operators, expanded=expanded)

    @staticmethod
    def _describe_plan(plan, graph, raw, operators, *, expanded):
        capsule = plan['capsule_id']
        inputs = [{'id': key, 'bytes': len(text.encode('utf-8'))} for key, text in sorted(raw.items())]
        result = {
            'capsule_id': capsule, 'revision': _digest(graph), 'plan_bytes': len(_encode(plan)),
            'inputs': inputs, 'input_bytes': sum(item['bytes'] for item in inputs),
            'operators': [operator_ref(key) for key in sorted(operators)],
            'includes': ['graph', 'raw_inputs', 'operator_source', 'operator_metadata', 'asset_plan', 'manifest'],
            'excludes': ['run_results', 'asset_contents', 'environments', 'interpreter'],
            'sent': False, 'target': None, 'cost': None,
        }
        unsupported = [operator_ref(key) for key, pair in operators.items()
                       if not _supported(key, pair)]
        if unsupported:
            result['unsupported_operators'] = unsupported
        if expanded:
            result.update(frozen.describe_verified(plan, graph, operators))
        return result

    @staticmethod
    def _incoming_plan(text):
        try:
            if isinstance(text, str) and text.startswith(exchange.PREFIX):
                text = exchange.decode(text[len(exchange.PREFIX):])
            original = exchange.unpack(text) if isinstance(text, bytes) else None
            if original is not None:
                text = original.decode('utf-8')
            plan = _exchange_document(text, _MAX_EXCHANGE_PLAN, 'invalid_plan')
            capsule = _id(_CAPSULE, plan.get('capsule_id'))
            # As for remote admission, check source approval before parsing supplied Python.
            verified = Workspace._verify_plan(capsule, plan)
            graph, _, operators = verified
            _check_table_columns(graph, operators)
            return plan, verified, original
        except (AnalysisError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            raise AnalysisError('invalid_plan', 'Cannot verify the frozen plan or its operator implementations') from exc

    def inspect_capsule(self, plan):
        document, verified, _ = self._incoming_plan(plan)
        return self._describe_plan(document, *verified, expanded=True)

    def import_capsule(self, plan, capsule):
        """Publish only a verified docs/protocol/capsule.md plan. Neither edit a graph nor start a job."""
        _id(_CAPSULE, capsule)
        document, (graph, _, _), original = self._incoming_plan(plan)
        if document['capsule_id'] != capsule:
            raise AnalysisError('capsule_changed', 'Review the selected capsule again before importing')
        path = self.capsules / capsule / 'plan.json'
        with _asset_writer(self.data):
            _local_paths(self.base.parent, self.base, self.capsules, path.parent, path)
            _publish_import(path, document, original)
        return {'capsule_id': capsule, 'revision': _digest(graph)}

    def export_capsule(self, capsule, run=None, format=None):
        """Keep the optional reference record outside the immutable plan."""
        if format not in (None, 'operon'):
            raise AnalysisError('invalid_argument', 'Use operon for single-file capsule exchange')
        plan, (graph, _, _) = self._plan(capsule)
        if format == 'operon':
            raw = _exchange_bytes(self.capsules / capsule, _encode(plan))
            if len(raw) > _MAX_EXCHANGE_PLAN:
                raise AnalysisError('exchange_too_large', 'Document exceeds the size allowed for offline transfer')
            files = {exchange.NAME: exchange.attachment(raw)}
        else:
            files = {exchange.PLAN: _exchange_file(plan, _MAX_EXCHANGE_PLAN)}
        result = {'capsule_id': capsule, 'revision': _digest(graph), 'files': files}
        if run is not None:
            _, record = self._record(capsule, run)
            result['run_id'] = run
            result['files']['record.json'] = _exchange_file(
                {'record': record, 'sha256': _digest(record)}, _MAX_EXCHANGE_RECORD)
        return result

    def compare(self, capsule, run, reference):
        """Compare verified output bytes. An external record is neither proof of origin nor a local checkpoint."""
        _, current = self._record(capsule, run)
        graph, _, operators = self._verified(capsule)
        try:
            obj = _exchange_document(reference, _MAX_EXCHANGE_RECORD, 'invalid_reference')
            previous = _id(_RUN, obj['record']['run_id'])
            if previous == run or obj['record'].get('status') != 'succeeded':
                raise ValueError('expected a distinct, successful reference')
            original = self._verify_record(capsule, previous, graph, operators, obj)
        except (AnalysisError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            raise AnalysisError('invalid_reference', 'Expected a different successful run of this exact capsule') from exc
        steps = []
        for actual, expected in zip(current['steps'], original['steps'], strict=True):
            steps.append({'id': actual['id'], 'operator': actual['operator'],
                          'match': _encode(actual['outputs']) == _encode(expected['outputs']),
                          'outputs_sha256': actual['outputs_sha256'],
                          'reference_sha256': expected['outputs_sha256']})
        final = _encode(current['result']) == _encode(original['result'])
        outputs = []
        for name, port in graph['outputs'].items():
            value = current['result'][name]
            prior = original['result'][name]
            outputs.append({'name': name, 'source': port, 'match': _encode(value) == _encode(prior),
                            'sha256': _digest(value), 'reference_sha256': _digest(prior)})
        return {'capsule_id': capsule, 'revision': current['revision'], 'run_id': run,
                'reference_run_id': previous, 'reference_authenticated': False,
                'remote': bool((self._indexed_request(current) or {}).get('target')),
                'reused_steps': current.get('reused_steps', 0),
                'reference_reused_steps': original.get('reused_steps', 0),
                'match': final and all(item['match'] for item in steps), 'steps': steps, 'outputs': outputs,
                'result_match': final, 'result_sha256': current['result_sha256'],
                'reference_result_sha256': original['result_sha256']}

    def _request_directory(self, key):
        path = self.base / 'requests' / _id(_REVISION, key)
        _local_paths(self.base.parent, self.base, path.parent, path)
        return path

    def _claim(self, job):
        path = job / 'claim.json'
        _local_paths(path)
        claim = _read(path)
        capsule, run, signature = claim.get('capsule_id'), claim.get('run_id'), claim.get('signature')
        if (not isinstance(capsule, str) or not _CAPSULE.fullmatch(capsule)
                or not isinstance(run, str) or not _RUN.fullmatch(run)
                or not isinstance(signature, str) or not _REVISION.fullmatch(signature)
                or ('resume' in claim and not _valid_resume(claim['resume'], run))
                or claim != _request_claim(job.name, signature, capsule, run, claim.get('resume'))):
            raise AnalysisError('integrity_error', 'Invalid analysis request binding')
        return claim

    def _request_marker(self, key):
        marker = self.base / 'running' / (_id(_REVISION, key) + '.json')
        _local_paths(self.base.parent, self.base, marker.parent, marker)
        return marker

    def _staged(self, path, binding, capsule, run, revision, request, *, expected=()):
        obj = self._pending_outcome(path, binding)
        if obj not in expected:
            graph, _, operators = self._verified(capsule)
            record = self._verify_record(capsule, run, graph, operators, obj)
            self._verify_reuse(record, graph, operators, request)
            if record['revision'] != revision:
                raise AnalysisError('integrity_error', 'Pending run revision mismatch')
        return obj

    def _sync_paths(self, capsule, run, claim):
        result = self.capsules / _id(_CAPSULE, capsule) / 'runs' / (_id(_RUN, run) + '.json')
        marker = self._request_marker(claim['key']) if claim else self.base / 'running' / (run + '.json')
        cache = self.base / 'cache' / run
        _local_paths(self.base.parent, self.base, self.capsules, result.parent.parent, result.parent, result,
                     marker.parent, marker, cache.parent, cache)
        return result, marker, cache

    @contextmanager
    def _anonymous_lease(self, run, *, create):
        directory = self.base / 'running'
        _local_paths(self.base.parent, self.base, directory)
        if create:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = run + '.lock'
        acquired = False
        try:
            with _worker_lease(directory, name=lock, create=create) as acquired:
                yield acquired
        finally:
            if acquired and not (directory / (run + '.json')).exists():
                (directory / lock).unlink(missing_ok=True)

    def _marker(self, capsule, run, revision, claim, resume=None):
        binding = {'owner': self.base.name, 'capsule_id': capsule, 'run_id': run,
                   'revision': revision, 'request': claim}
        if resume is not None:
            binding['resume'] = resume
        return {**binding, 'sha256': _digest(binding)}

    def _recover_sync(self, marker, claim):
        """Called with the original lease. Never guess which steps returned before a crash."""
        binding = _read(marker)
        capsule, run, revision = (binding.get(k) for k in ('capsule_id', 'run_id', 'revision'))
        result, expected, cache = self._sync_paths(capsule, run, claim)
        if (marker != expected or not isinstance(revision, str) or not _REVISION.fullmatch(revision)
                or ('resume' in binding and not _valid_resume(binding['resume'], run))
                or (claim and claim.get('resume') != binding.get('resume'))
                or binding != self._marker(capsule, run, revision, claim, binding.get('resume'))
                or (claim and (claim['capsule_id'] != capsule or claim['run_id'] != run))):
            raise AnalysisError('integrity_error', 'Invalid running analysis binding')
        self._reject_archived(self.capsules / capsule)
        pending = self._staging(run)
        if pending.exists():
            obj = self._staged(pending, binding['sha256'], capsule, run, revision, binding)
            _retire_cache(cache, binding['sha256'])
            _publish(result, obj)
            pending.unlink()
        elif not result.exists():
            _retire_cache(cache, binding['sha256'])
            self._discard_draft(run, binding['sha256'])
            if self._progress(run).exists():
                graph, _, operators = self._verified(capsule)
                obj = self._lost(capsule, run, graph, operators, binding['sha256'], binding)
            else:
                obj = self._interruption(capsule, run, revision, [], binding.get('resume'))
            _publish(result, obj)
        self._retire_progress(run)
        marker.unlink()

    def _recover_one(self):
        """Probe only outstanding synchronous runs, never the entire run history."""
        directory = self.base / 'running'
        _local_paths(self.base.parent, self.base, directory)
        if not directory.is_dir():
            return False
        for marker in directory.glob('*.json'):
            try:
                _local_paths(marker)
                if _RUN.fullmatch(marker.stem):
                    with self._anonymous_lease(marker.stem, create=False) as acquired:
                        if not acquired:
                            continue
                        self._recover_sync(marker, None)
                elif _REVISION.fullmatch(marker.stem):
                    job = self._request_directory(marker.stem)
                    with _worker_lease(job, create=False) as acquired:
                        if not acquired or any((job / name).exists() for name in ('queue.json', 'action.json')):
                            continue
                        self._recover_sync(marker, self._claim(job))
                else:
                    continue
                return True
            except (AnalysisError, OSError):
                # A racing completion or a damaged marker must not block unrelated work.
                continue
        return False

    def _start_sync(self, capsule, run, verified, claim=None, resume=None):
        result, marker, cache = self._sync_paths(capsule, run, claim)
        binding = self._marker(capsule, run, _digest(verified[0]), claim, resume)
        self._check_destination(result, binding['sha256'])
        if marker.exists() or cache.exists():
            raise AnalysisError('integrity_error', 'Run identity already exists')
        if claim:
            _publish(self._request_directory(claim['key']) / 'claim.json', claim)
        _publish(marker, binding)
        environment = _run_cache(cache, binding['sha256'], fresh=True)
        obj = self._execute(capsule, run, *verified, environment, data=self.data,
                            binding=binding['sha256'], resume=resume)
        pending = self._stage(cache, binding['sha256'], obj)
        _local_paths(self.base.parent, self.base, self.capsules, result.parent.parent, result.parent, result)
        _publish(result, obj)
        if pending is None:
            self._retire_progress(run)
        if pending is not None:
            pending.unlink()
        marker.unlink()
        return obj['record']

    @contextmanager
    def _locked_request(self, request_id, arguments):
        """Keep the request binding outside the immutable docs/protocol/capsule.md plan."""
        if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
            raise AnalysisError('invalid_argument', 'Use 1-64 ASCII letters, digits, _ or - for request_id, '
                                'starting with a letter or digit')
        key = _digest([self.base.name, request_id])
        signature = _digest([key, arguments])
        job = self._request_directory(key)
        job.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = job / 'claim.json'
        with _worker_lease(job) as acquired:
            if not acquired:
                raise AnalysisError('request_in_progress', 'Request is active. Retry with the same request_id')
            if any((job / name).exists() or (job / name).is_symlink() for name in ('queue.json', 'action.json')):
                raise AnalysisError('request_conflict', 'Request ID already used for queued analysis')
            if path.exists() or path.is_symlink():
                claim = self._claim(job)
                if claim['signature'] != signature:
                    raise AnalysisError('request_conflict', 'Request ID already used with different arguments')
            else:
                if self._request_marker(key).exists():
                    raise AnalysisError('integrity_error', 'Missing analysis request binding')
                claim = None
            yield key, signature, claim

    def _run_once(self, request_id, arguments, prepare, resume_from=None):
        with self._locked_request(request_id, arguments) as (key, signature, claim):
            if claim:
                capsule, run = claim['capsule_id'], claim['run_id']
                result, marker, _ = self._sync_paths(capsule, run, claim)
                if marker.exists():
                    self._recover_sync(marker, claim)
                elif self._staging(run).exists():
                    raise AnalysisError('integrity_error', 'Missing running analysis binding')
                elif not result.exists():
                    graph, _, _ = self._verified(capsule)
                    if self._progress(run).exists():
                        raise AnalysisError('integrity_error', 'Missing running analysis binding')
                    _publish(result, self._interruption(capsule, run, _digest(graph), [], claim.get('resume')))
                return self._record(capsule, run, request=claim)[1]

            capsule = prepare()
            verified = self._verified(capsule)
            run = 'run_' + uuid.uuid4().hex
            resume = self._resume(capsule, resume_from, verified)
            claim = _request_claim(key, signature, capsule, run, resume)
            return self._outcome(self._start_sync(capsule, run, verified, claim, resume))

    def run(self, capsule, request_id=None, resume_from=None):
        if request_id is not None:
            arguments = ['run', capsule]
            if resume_from is not None:
                arguments.append(_id(_RUN, resume_from))
            return self._run_once(request_id, arguments, lambda: capsule, resume_from)
        verified = self._verified(capsule)
        resume = self._resume(capsule, resume_from, verified)
        run = 'run_' + uuid.uuid4().hex
        with self._anonymous_lease(run, create=True) as acquired:
            if not acquired:
                raise AnalysisError('request_in_progress', 'Run is active')
            record = self._start_sync(capsule, run, verified, resume=resume)
        return self._outcome(record)

    @staticmethod
    def _outcome(record):
        if record['status'] == 'failed':
            details = {k: record[k] for k in ('status', 'run_id', 'capsule_id', 'revision')}
            details.update(placement_fields(record))
            details['failed_step'] = next((s['id'] for s in record['steps'] if s['status'] == 'failed'), None)
            if record['error'].get('reason') == 'asset_not_found':
                details['reason'] = 'asset_not_found'
            raise AnalysisError(record['error']['code'], record['error']['message'], details)
        return record

    def result(self, capsule, run, *, include_failed=False):
        if type(include_failed) is not bool:
            raise AnalysisError('invalid_argument', 'include_failed must be a boolean')
        record = self._record(capsule, run, include_failed=include_failed)[1]
        # Query success and execution failure are distinct on HTTP and MCP.
        return {'record': record} if include_failed else record

    def _record(self, capsule, run, *, request=None, include_failed=False):
        plan, (graph, _, operators) = self._plan(capsule, history=True)
        path = self.capsules / capsule / 'runs' / (_id(_RUN, run) + '.json')
        _local_paths(path.parent)
        obj = self._published(path)
        record = self._verify_record(capsule, run, graph, operators, obj)
        missing = record.get('error', {}).get('reason') == 'asset_not_found'
        if missing and request is None:
            request = self._indexed_request(record)
        self._verify_reuse(record, graph, operators, request)
        checkpoint = None
        if request is None and 'checkpoint_sha256' in record:
            scope = record['checkpoint_scope']
            local = scope == self._checkpoint_scope
            if local or self._remote_checkpoint(capsule, run, scope):
                checkpoint = {'completed': record['checkpoint_count'], 'total': len(graph['nodes']),
                              'remote': not local}
        if include_failed and record['status'] == 'failed':
            # An explicit inspection is not a successful export or a resumption grant.
            fields = ('capsule_id', 'run_id', 'revision', 'status', 'steps', 'error')
            visible = {key: record[key] for key in fields}
            if 'resume_from' in record:
                visible.update(resume_from=record['resume_from'], reused_steps=record['reused_steps'])
            if checkpoint:
                visible['checkpoint'] = checkpoint
            return graph, {**visible, **placement_fields(record)}
        try:
            return graph, self._outcome(record)
        except AnalysisError as exc:
            if missing and request and 'target' in request and frozen.ASSET_PLAN in plan['manifest']:
                target = request['target']
                exc.details.update(remote=True, root_id=target['root_id'], account=target['account'],
                                   asset_plan_sha256=plan['manifest'][frozen.ASSET_PLAN])
            if checkpoint:
                exc.details['checkpoint'] = checkpoint
            raise

    def _indexed_request(self, record):
        from .analysis_delegation import Outbox
        from .analysis_queue import _queue_entry

        run = record['run_id']
        queue = self.base / 'queue' / (run + '.json')
        outgoing = self.base / 'outgoing' / (run + '.json')
        _local_paths(queue.parent, queue, outgoing.parent, outgoing)
        try:
            if queue.exists():
                entry = _queue_entry(self, run)
                if (outgoing.exists() or entry['capsule_id'] != record['capsule_id']
                        or entry['revision'] != record['revision']):
                    raise AnalysisError('integrity_error', 'Conflicting analysis job')
                return entry
            if outgoing.exists():
                return Outbox(self)._outgoing(run)
        except AnalysisError as exc:
            raise AnalysisError('integrity_error', 'Cannot verify the original run request') from exc
        return None

    def _verify_reuse(self, record, graph, operators, request=None, *, admission=False):
        if request is None and (admission or record['status'] == 'succeeded' or 'resume_from' in record):
            request = self._indexed_request(record)
        scope = None
        if request is not None and 'target' in request:
            from .analysis_delegation import Outbox

            target = request['target']
            if (request['capsule_id'] != record['capsule_id'] or request['run_id'] != record['run_id']
                    or target.keys() != {'root_id', 'account', 'binding'}
                    or not all(isinstance(v, str) and v.strip() for v in target.values())):
                raise AnalysisError('integrity_error', 'Wrong outgoing capsule or target')
            if record.get('reused_steps'):
                try:
                    parent = Outbox(self).request(record['resume_from'], target)
                except AnalysisError as exc:
                    raise AnalysisError('integrity_error', 'Cannot verify the outgoing source') from exc
                if parent['capsule_id'] != record['capsule_id']:
                    raise AnalysisError('integrity_error', 'Wrong outgoing source capsule')
            scope = _digest(target['binding'])
        super()._verify_reuse(record, graph, operators, request, scope=scope)

    def _remote_checkpoint(self, capsule, run, scope):
        from .analysis_delegation import Outbox

        try:
            request = Outbox(self)._outgoing(run)
        except (AnalysisError, OSError):
            # A missing or damaged outgoing request must not mask the original failure.
            return False
        target = request['target']
        return (request['capsule_id'] == capsule and target.keys() == {'root_id', 'account', 'binding'}
                and all(isinstance(v, str) and v.strip() for v in target.values())
                and _digest(target['binding']) == scope)

    @staticmethod
    def _verify_record(capsule, run, graph, operators, obj):
        if not isinstance(obj, dict):
            raise AnalysisError('integrity_error', 'Missing run record')
        record = obj.get('record')
        if (obj.keys() != {'record', 'sha256'} or not isinstance(record, dict)
                or obj.get('sha256') != _digest(record)
                or record.get('capsule_id') != capsule or record.get('run_id') != run
                or record.get('revision') != _digest(graph)):
            raise AnalysisError('integrity_error', 'Run record digest or identity mismatch')
        try:
            interpreter.verify_record(record, graph, operators)
        except ValueError as exc:
            raise AnalysisError('integrity_error', 'Run record does not match the verified plan') from exc
        return record

    def export(self, capsule, run, format=None, output=None):
        """Return exact UTF-8 artifacts, never client-selected server paths."""
        if output is not None and (not isinstance(output, str) or not output or format is not None):
            raise AnalysisError('invalid_argument', 'Select one final writer output without a format override')
        if format is not None and format != 'json':
            raise AnalysisError('invalid_argument', 'Use json for named outputs or omit format for grouped files')
        graph, record = self._record(capsule, run)
        result = record['result']
        if output is not None:
            # Resolve the final port in the verified plan. A graph name is never a filename.
            source = graph['outputs'].get(output)
            if source is None:
                raise AnalysisError('invalid_argument', 'Select a final graph output by its exact name')
            owner, port = source.split('.')
            node = next(node for node in graph['nodes'] if node['id'] == owner)
            if _identity(node['operator']) not in _CSV_WRITERS or port != 'csv':
                raise AnalysisError('unsupported_export', 'Select a final CSV output of operon-seed.to_csv')
            artifacts = [('result.csv', 'text/csv', result[output])]
        elif format == 'json':
            # Graph output names are JSON keys, never filenames or hints to render active content.
            artifacts = [('outputs.json', 'application/json', _encode(result).decode('utf-8'))]
        else:
            if not _group_outputs(graph):
                raise AnalysisError('unsupported_export', 'Expected table, chart and report from the same grouping')
            owner = graph['outputs']['groups'].split('.')[0]
            release = next(node['operator']['library_version'] for node in graph['nodes'] if node['id'] == owner)
            if (not _valid_groups(result['groups'], legacy=release == '1.0.2')
                    or not _static_chart(result['chart']) or not result['report'].strip()):
                raise AnalysisError('integrity_error', 'Invalid grouped table, static chart or report')
            artifacts = [
                ('groups.json', 'application/json', _encode(result['groups']).decode('utf-8')),
                ('chart.svg', 'image/svg+xml', result['chart']),
                ('report.txt', 'text/plain', result['report']),
            ]
        files = {}
        for name, media, content in artifacts:
            data = content.encode('utf-8')
            files[name] = {'media_type': media, 'content': content, 'bytes': len(data),
                           'sha256': hashlib.sha256(data).hexdigest()}
        bundle = {key: record[key] for key in ('revision', 'capsule_id', 'run_id', 'status', 'result_sha256')}
        if output is not None:
            bundle['output'] = output
        return {**bundle, 'files': files}

    def history_state(self):
        """A navigation hint only. Identifiers, plan checks and results belong to list and result."""
        try:
            _local_paths(self.base.parent, self.base)
            # A surviving current marker also takes the user to the incomplete inventory.
            for directory, pattern, suffix in ((self.graphs, _REVISION, '.json'),
                                               (self.capsules, _CAPSULE, ''),
                                               (self.graphs / 'current', _REVISION, '')):
                _local_paths(directory)
                try:
                    with os.scandir(directory) as entries:
                        for entry in entries:
                            if entry.name.endswith(suffix) and pattern.fullmatch(entry.name.removesuffix(suffix)):
                                return 'present'
                except FileNotFoundError:
                    continue
            return 'empty'
        except (OSError, AnalysisError):
            return 'unavailable'

    def _graph_history(self):
        """Check each saved revision once. A broken pointer never promotes an older save."""
        rows, damaged = {}, set()
        for path in _children(self.graphs):
            if path.suffix != '.json' or not _REVISION.fullmatch(path.stem):
                continue
            try:
                graph = self.show(path.stem)['graph']
                graph_id = graph['graph_id']
                _identifier(graph_id, 'graph_id')
                name = graph.get('name', graph_id)
                if (not isinstance(name, str) or not name.strip() or not isinstance(graph['nodes'], list)
                        or not 1 <= len(graph['nodes']) <= 16 or not isinstance(graph['inputs'], dict)
                        or not isinstance(graph['outputs'], dict) or not graph['outputs']):
                    raise ValueError('Invalid graph summary')
                rows[path.stem] = {'revision': path.stem, 'graph_id': graph_id, 'current': False,
                                   'name': name, 'node_count': len(graph['nodes']),
                                   'edge_count': sum(len(node['inputs']) for node in graph['nodes']),
                                   'input_count': len(graph['inputs']), 'output_count': len(graph['outputs'])}
            except (AnalysisError, OSError, KeyError, ValueError, TypeError):
                damaged.add(path.stem)

        missing = {_digest(row['graph_id']) for row in rows.values()}
        unavailable = len(damaged)
        try:
            markers = _children(self.graphs / 'current')
        except (AnalysisError, OSError):
            return list(rows.values()), unavailable + max(len(missing), 1)
        for path in markers:
            if not _REVISION.fullmatch(path.name):
                continue
            missing.discard(path.name)
            try:
                graph_id, revision = _graph_marker(path)
                if revision in damaged:
                    continue
                row = rows.get(revision)
                if not row or row['graph_id'] != graph_id:
                    unavailable += 1
                else:
                    row['current'] = True
            except (AnalysisError, OSError):
                unavailable += 1
        return list(rows.values()), unavailable + len(missing)

    def list(self, group=None, value=None, *, include_unsupported=True):
        filtered = group is not None or value is not None
        if filtered:
            group, value = (group or '').strip(), (value or '').strip()
            if not group or not value or group == value:
                raise AnalysisError('invalid_argument', 'Provide both distinct group and value column names')
        _local_paths(self.base.parent, self.base)
        if filtered:
            result = {'group': group, 'value': value, 'matches': []}
            unavailable = 0
        else:
            graphs, unavailable = self._graph_history()
            result = {'graphs': graphs, 'capsules': []}

        for directory in _children(self.capsules):
            capsule = directory.name
            if not _CAPSULE.fullmatch(capsule):
                continue
            try:
                plan, (graph, _, operators) = self._plan(capsule, review=include_unsupported and not filtered,
                                                         history=True)
                if filtered:
                    matches = _matching_groups(graph, group, value)
                    if not matches:
                        continue
                    # Even a standard table, chart and report can come from one of several groups.
                    show_steps = not _group_outputs(graph) or sum(
                        _table_group_node(node) for node in graph['nodes']) > 1
            except (AnalysisError, OSError):
                unavailable += 1
                continue
            runs = []
            if not filtered:
                row = {'capsule_id': capsule, 'revision': _digest(graph), 'runs': runs}
                if frozen.ASSET_PLAN not in plan['files'] or any(
                        not _supported(key, pair) for key, pair in operators.items()):
                    row['run_supported'] = False
                result['capsules'].append(row)
            try:
                files = _children(directory / 'runs')
            except (AnalysisError, OSError):
                unavailable += 1
                continue
            for file in files:
                run = file.stem
                if file.suffix != '.json' or not _RUN.fullmatch(run):
                    continue
                try:
                    # A list-only grant must never open a run or report its status.
                    if not filtered:
                        _regular_file(file)
                        runs.append(run)
                        continue
                    record = self._verify_record(capsule, run, graph, operators, self._published(file))
                    self._verify_reuse(record, graph, operators)
                    row = {key: record[key] for key in ('revision', 'capsule_id', 'run_id', 'status')}
                    if show_steps:
                        row['matched_steps'] = matches
                    result['matches'].append(row)
                except (AnalysisError, OSError):
                    unavailable += 1
        if unavailable:
            result['unavailable_count'] = unavailable
        return result
