"""Read-only validation of the separate table wheel (docs/protocol/operator-library.md)."""

from email.parser import BytesParser
import io
import os
from pathlib import Path
import re
import stat
import zipfile
import zlib

from . import analysis_files as files
from .analysis import parse_table_metadata
from .capsules import documentation
from .capsules.interpreter import check_trusted
from .capsules.validation import COMPANIONS, check_files
from .graphs.bindings import _identity


BASE = {"table.group", "chart.bar", "report.summary"}
ALL = BASE | {"table.m49_region"}
OPERATOR_FILES = frozenset({"operator.py", *COMPANIONS})


def layout(names: set[str]) -> set[str]:
    if not BASE <= names <= ALL:
        raise ValueError("unexpected table operators")
    return {f"{name}/{member}" for name in names for member in OPERATOR_FILES}


def verified(wheel: Path) -> dict[str, bytes]:
    if not present(wheel):
        raise ValueError(f"table library wheel not found: {wheel}")
    try:
        with zipfile.ZipFile(wheel) as archive:
            return _contents(archive)
    except (RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as error:
        raise ValueError("unreadable table wheel") from error


def release_bytes(wheel: Path, *, require_region=False) -> bytes:
    """Validate the exact bytes served or published, including the distribution filename."""
    if len(wheel.name) > 128 or not re.fullmatch(
            r"operonsi_table_library-[0-9]+\.[0-9]+\.[0-9]+-py3-none-any\.whl", wheel.name):
        raise ValueError("invalid table wheel filename")
    before = files._lstat(wheel, None)
    limit = 2 * 1024 * 1024
    if not files._regular(before) or not 0 < before.st_size <= limit:
        raise ValueError("invalid table wheel file")
    with os.fdopen(files._open(wheel, None, folder=False), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not files._regular(info) or not os.path.samestat(before, info):
            raise ValueError("table wheel changed")
        payload = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        if (not files._regular(after) or not os.path.samestat(after, files._lstat(wheel, None))
                or len(payload) != info.st_size or len(payload) > limit
                or info.st_mtime_ns != after.st_mtime_ns or info.st_ctime_ns != after.st_ctime_ns):
            raise ValueError("table wheel changed")
    info = wheel.name.removesuffix("-py3-none-any.whl") + ".dist-info"
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if not all(any(item.filename == info + "/" + key and item.file_size for item in archive.infolist())
                       for key in ("METADATA", "WHEEL", "RECORD")):
                raise ValueError("missing or mismatched table wheel metadata")
            content = _contents(archive)
            if require_region and set(content) != layout(ALL):
                raise ValueError("the release needs the complete table library")
    except (RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as error:
        raise ValueError("unreadable table wheel") from error
    return payload


def _contents(archive: zipfile.ZipFile) -> dict[str, bytes]:
    prefix = "library/tables/"
    entries = archive.infolist()
    if any(stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG) for item in entries):
        raise ValueError("unexpected link or special file in table wheel")
    if sum(item.file_size for item in entries) > 1024 * 1024:
        raise ValueError("oversized table library member")
    members = set(archive.namelist())
    if len(entries) != len(members):
        raise ValueError("duplicate table wheel member")
    metadata = [name for name in members
                if re.fullmatch(r"operonsi_table_library-[a-zA-Z0-9_.+!]+\.dist-info/METADATA", name)]
    if len(metadata) != 1:
        raise ValueError("expected the separate table library wheel")
    info = metadata[0].split("/")[0]
    required = {f"{info}/{key}" for key in ("METADATA", "WHEEL", "RECORD")}
    if not required <= members:
        raise ValueError("incomplete table wheel metadata")
    if archive.testzip() is not None:
        raise ValueError("corrupt table wheel")
    version = info.removeprefix("operonsi_table_library-").removesuffix(".dist-info")
    headers = BytesParser().parsebytes(archive.read(metadata[0]), headersonly=True)
    if (headers.get_all("Name") != ["operonsi-table-library"]
            or headers.get_all("Version") != [version]):
        raise ValueError("unexpected table wheel identity")
    payload = members - required - {f"{info}/top_level.txt"}
    names = {path.removeprefix(prefix).split("/")[0] for path in payload}
    files = layout(names)
    if payload != {prefix + name for name in files}:
        raise ValueError("expected the separate table library wheel")
    content = {name: archive.read(prefix + name) for name in files}
    for name, reviewed in reviewed_descriptions(content, version).items():
        if content[f"{name}/operator.md"] != reviewed.encode():
            raise ValueError("Table operator description differs from its reviewed text")
    return content


def reviewed_descriptions(content: dict[str, bytes], version: str) -> dict[str, str]:
    """Build and check the same independent files before packaging and before installation."""
    names = {path.split("/", 1)[0] for path in content}
    if set(content) | {f"{name}/operator.md" for name in names} != layout(names):
        raise ValueError("Incomplete table operator files")
    operators = {}
    for name in names:
        metadata = parse_table_metadata(content[name + "/operator.json"])
        source = content[name + "/operator.py"].decode("utf-8")
        key = _identity(metadata)
        if key != ("tables", version, name):
            raise ValueError("operator identity does not match the table wheel")
        operators[key] = (metadata, source)
    check_trusted(operators)
    descriptions = documentation.build({"nodes": []}, operators)
    definitions = {}
    for key, pair in operators.items():
        members = {part: content[f"{key[2]}/{part}"] for part in OPERATOR_FILES - {"operator.md"}}
        check_files(key, pair, {**members, "operator.md": descriptions[key].encode()}, definitions=definitions)
    return {key[2]: text for key, text in descriptions.items()}


def present(path: Path, *, directory=False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    ordinary = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not ordinary or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"unexpected link or file type: {path}")
    return True
