"""Isolated environment planning, state and safety checks."""
import json
import sys
import threading
from pathlib import Path

import pytest

from operonsi import environment_install, environments


def manifest(root: Path, entries: dict) -> Path:
    (root / 'operonsi').mkdir(parents=True, exist_ok=True)
    (root / 'operonsi' / 'environments.json').write_text(
        json.dumps({'version': 1, 'environments': entries}), encoding='utf-8')
    return root



def test_a_quiet_download_is_not_judged_a_stall():
    import os

    from operonsi import environment_install

    assert environment_install.PIP_STARTUP_SECONDS >= 3600.0
    mine = environment_install._process_io(os.getpid())
    assert mine is None or mine >= 0
    assert environment_install._process_io(2 ** 22 + 12345) is None

def test_plan_marks_missing_and_used_by(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': []}})
    plan = environment_install.plan(tmp_path / 'external', [
        {'id': 'alpha', 'resources': {'environment': 'demo'}},
        {'id': 'beta'},
    ], source=source)
    assert plan['demo']['status'] == 'missing'
    assert plan['demo']['used_by'] == ['alpha']
    assert plan['demo']['interpreter'] == ''
    assert plan['demo']['error'] == ''


def test_state_ready_and_stale_from_receipt(tmp_path, monkeypatch):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': ['json']}})
    root = tmp_path / 'external'
    entry = environments.load(source)['demo']
    python = root / 'demo' / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\n', encoding='utf-8')
    python.chmod(0o755)
    assert environment_install.state('demo', root, source)['status'] == 'stale'
    (root / 'demo' / 'receipt.json').write_text(
        json.dumps({'spec_sha256': environment_install.spec_sha256(entry)}), encoding='utf-8')
    monkeypatch.setattr(environment_install, 'dependency_status', lambda entry, location: (1, 1, []))
    ready = environment_install.state('demo', root, source)
    assert ready['status'] == 'ready'
    assert ready['interpreter'] == str(python)


def test_prepare_creates_shared_venv_environment(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': [], 'venv_shared': True}})
    runtime = environment_install.prepare('demo', tmp_path / 'external', source)
    assert runtime['status'] == 'ready'
    assert Path(runtime['interpreter']).is_file()
    assert (tmp_path / 'external' / 'demo' / 'receipt.json').is_file()
    assert environment_install.plan(tmp_path / 'external', source=source)['demo']['status'] == 'ready'


def test_prepare_rejects_unsafe_sources_before_writing(tmp_path):
    source = manifest(tmp_path / 'source', {
        'demo': {'python': '3.11', 'requirements': ['file:///etc/passwd']}})
    root = tmp_path / 'external'
    with pytest.raises(ValueError, match='unsupported package source'):
        environment_install.prepare('demo', root, source)
    assert not (root / 'demo').exists()


def test_prepare_rejects_absolute_python(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '../3.11'}})
    with pytest.raises(ValueError, match='invalid Python version'):
        environment_install.prepare('demo', tmp_path / 'external', source)


def test_unknown_environment_is_reported(tmp_path):
    source = manifest(tmp_path / 'source', {})
    with pytest.raises(ValueError, match='unknown isolated environment'):
        environment_install.state('nope', tmp_path / 'external', source)


def test_control_reports_cancellation():
    stop = threading.Event()
    control = environment_install._Control(stop)
    control.check()
    assert control.stopped is False
    stop.set()
    assert control.stopped is True
    with pytest.raises(environment_install.Cancelled):
        control.check()


def test_run_kills_the_child_when_cancelled():
    control = environment_install._Control()
    timer = threading.Timer(0.5, control.stop)
    timer.start()
    try:
        with pytest.raises(environment_install.Cancelled):
            environment_install._run(
                [sys.executable, '-c', 'import time; time.sleep(30)'], log=None, control=control)
    finally:
        timer.cancel()


def test_run_reports_cancellation_even_when_the_kill_lands_first():
    control = environment_install._Control()
    timer = threading.Timer(0.2, control.stop)
    timer.start()
    try:
        with pytest.raises(environment_install.Cancelled):
            environment_install._run(
                [sys.executable, '-c', 'import time; time.sleep(30)'], log=None, control=control)
    finally:
        timer.cancel()


def test_prepare_stops_early_without_recording_a_failure(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': []}})
    control = environment_install._Control()
    control.stop()
    with pytest.raises(environment_install.Cancelled):
        environment_install.prepare('demo', tmp_path / 'external', source, control=control)
    progress = environment_install.read_progress('demo', tmp_path / 'external')
    assert progress['phase'] == 'cancelled'
    assert 'error' not in progress
    assert not (tmp_path / 'external' / '.operonsi-environment-errors' / 'demo.json').exists()

def test_mark_cancelled_reports_a_stalled_preparation(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install.environments, 'root', lambda: tmp_path)
    environment_install._write_progress('openfold', tmp_path,
                                        {'name': 'openfold', 'phase': 'creating', 'detail': 'download'})
    environment_install.mark_cancelled('openfold')
    progress = environment_install.read_progress('openfold')
    assert progress['phase'] == 'cancelled'
    assert progress['detail'] == 'cancelled by user'
    environment_install.mark_cancelled('openfold')
    assert environment_install.read_progress('openfold')['phase'] == 'cancelled'


def test_progress_writes_from_several_threads_do_not_collide(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install.environments, 'root', lambda: tmp_path)
    errors = []

    def worker(index):
        try:
            for step in range(20):
                environment_install._write_progress(
                    'openfold', None,
                    {'name': 'openfold', 'phase': 'installing', 'step': step, 'writer': index},
                )
        except BaseException as error:  # noqa: BLE001 - the test reports what escaped
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    recorded = environment_install.read_progress('openfold', None)
    assert recorded['name'] == 'openfold'
    assert recorded['phase'] == 'installing'


def test_a_worker_failure_does_not_overwrite_a_recorded_cancellation(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install.environments, 'root', lambda: tmp_path)
    environment_install._write_progress('openfold', None, {'name': 'openfold', 'phase': 'installing'})
    environment_install.mark_cancelled('openfold', None)
    environment_install._write_progress('openfold', None, {'name': 'openfold', 'phase': 'failed', 'error': 'boom'})
    assert environment_install.read_progress('openfold', None)['phase'] == 'cancelled'


def test_cpu_fallback_drops_cuda_torch_pins() -> None:
    from operonsi.environment_install import _cpu_entry

    entry = {'requirements': ['torch==2.6.0', 'esm==3.2.0', 'torchvision==0.21.0'],
             'pip_wheels': ['torchaudio==2.6.0'], 'torch_cuda': True}
    updated = _cpu_entry(entry)
    assert updated['torch_cpu'] is True
    assert updated['torch_cuda'] is False
    assert updated['requirements'] == ['esm==3.2.0']
    assert updated['pip_wheels'] == []
    assert entry['requirements'][0] == 'torch==2.6.0'


def test_mark_cancelled_reports_terminal_state(tmp_path: Path) -> None:
    environment_install._write_progress('core', tmp_path, {'phase': 'ready', 'detail': 'done', 'bytes': 10})
    assert environment_install.mark_cancelled('core', tmp_path) is False
    assert environment_install.read_progress('core', tmp_path)['phase'] == 'ready'

    environment_install._write_progress('core', tmp_path, {'phase': 'installing', 'detail': 'pip'})
    assert environment_install.mark_cancelled('core', tmp_path) is True
    assert environment_install.read_progress('core', tmp_path)['phase'] == 'cancelled'


def test_track_line_keeps_download_bytes_ahead_of_disk_usage() -> None:
    progress: dict = {}
    environment_install._track_line(
        'Downloading torch-2.15.0+cpu-cp311-cp311-win_amd64.whl (201.4 MB)', progress)
    assert progress['fetched'] == int(201.4 * 1024 ** 2)
    assert progress['bytes'] == progress['fetched']
    assert progress['stage'] == 'downloading'


def test_run_waits_for_the_first_line_before_the_stall_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install, 'STARTUP_SECONDS', 10.0)
    code = 'import time; time.sleep(1.2); print("done")'
    output = environment_install._run([sys.executable, '-c', code], log=lambda line: None,
                                      timeout=30, stall=0.4)
    assert 'done' in output


def test_run_aborts_when_the_command_never_starts_talking(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install, 'STARTUP_SECONDS', 0.6)
    code = 'import time; time.sleep(3)'
    with pytest.raises(RuntimeError, match='printed nothing'):
        environment_install._run([sys.executable, '-c', code], log=lambda line: None,
                                 timeout=30, stall=0.4)


def test_probe_announces_each_import_and_gets_the_full_timeout_as_grace(tmp_path, monkeypatch):
    from operonsi import environment_install

    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return ''

    monkeypatch.setattr(environment_install, '_run', fake_run)
    monkeypatch.setattr(environment_install, '_probe_environment', lambda python: {'PATH': ''})
    python = tmp_path / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('', encoding='utf-8')

    script = environment_install._probe(
        python, {'imports': ['json', 'math']}, lambda line: None)

    assert script == 'import json;import math'
    argv, kwargs = calls[0]
    code = argv[-1]
    assert code.count('sys.stdout.write') == 2
    assert code.index('sys.stdout.write("import json') < code.index('import json')
    assert code.index('sys.stdout.write("import math') < code.index('import math')
    assert kwargs['startup'] == kwargs['timeout'] == 600


def test_pip_runs_unbuffered_so_a_quiet_resolve_is_not_a_stall(tmp_path, monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return ''

    monkeypatch.setattr(environment_install, '_run', fake_run)
    monkeypatch.setattr(environment_install, '_python', lambda staging: Path(sys.executable))
    monkeypatch.setattr(environment_install, '_pip_prefix', lambda staging: [])
    environment_install._install({'requirements': ['demo==1']}, tmp_path / 'staging',
                                 lambda line: None)

    assert calls
    for argv, kwargs in calls:
        assert 'pip' in argv
        assert kwargs['env']['PYTHONUNBUFFERED'] == '1'
        assert kwargs['env']['PIP_PROGRESS_BAR'] == 'off'
        # The flag wins over the environment variable, so it must say off too.
        if '--progress-bar' in argv:
            assert argv[argv.index('--progress-bar') + 1] == 'off'
        assert kwargs['startup'] == environment_install.PIP_STARTUP_SECONDS

def test_prepare_keeps_an_unsupported_platform_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install, 'PLATFORM', 'windows')
    source = manifest(tmp_path / 'source', {'gated': {'python': '3.11', 'imports': [],
                                                     'platforms': ['linux'], 'platform_note': 'linux only'}})
    root = tmp_path / 'external'
    with pytest.raises(RuntimeError, match='linux'):
        environment_install.prepare('gated', root, source)
    assert environment_install.state('gated', root, source)['status'] == 'missing'
    assert (root / '.operonsi-environment-errors' / 'gated.json').is_file()

def test_repair_rewrites_stale_staging_shebangs(tmp_path, monkeypatch):
    from operonsi import environment_install

    root = tmp_path / 'environments'
    target = root / 'demo'
    nested = target / 'bin' / 'nested'
    nested.mkdir(parents=True)
    top = target / 'bin' / 'tool'
    deep = nested / 'deep_tool'
    top.write_text('#!/tmp/.staging-demo-abcd1234/bin/python\nprint(1)\n', encoding='utf-8')
    deep.write_text('#!/tmp/.staging-demo-abcd1234/bin/python3\nprint(2)\n', encoding='utf-8')

    monkeypatch.setattr(environment_install.environments, 'root', lambda: root)
    result = environment_install.repair('demo')

    assert result['rewritten'] == 2
    expected = f'#!{target.as_posix()}/bin/python'
    assert top.read_text(encoding='utf-8').splitlines()[0] == expected
    assert deep.read_text(encoding='utf-8').splitlines()[0] == f'#!{target.as_posix()}/bin/python3'
    # a second run is a no-op
    assert environment_install.repair('demo')['rewritten'] == 0


def test_repair_rejects_an_unknown_environment(tmp_path, monkeypatch):
    from operonsi import environment_install

    monkeypatch.setattr(environment_install.environments, 'root', lambda: tmp_path)
    try:
        environment_install.repair('missing')
    except ValueError as error:
        assert 'not installed' in str(error)
    else:  # pragma: no cover - defensive
        raise AssertionError('repair should reject an unknown environment')
def test_one_optional_binding_does_not_stop_the_best_effort_batch():
    """vina has no cp311 wheel, and a batch install let it cancel pyarrow too."""

    from operonsi import environment_install

    attempted = []
    logged = []

    def attempt(item):
        attempted.append(item)
        if item.startswith('vina'):
            raise RuntimeError('Failed building wheel for vina')

    skipped = environment_install._attempt_best_effort(
        ['vina==1.2.5', 'pyarrow>=15', 'pysam>=0.22'], attempt, logged.append)

    assert attempted == ['vina==1.2.5', 'pyarrow>=15', 'pysam>=0.22']
    assert skipped == ['vina==1.2.5']
    assert any('vina==1.2.5' in line for line in logged)

def test_a_build_without_isolation_uses_the_declared_dependencies(tmp_path, monkeypatch):
    staging = tmp_path / 'env'
    (staging / 'bin').mkdir(parents=True)
    (staging / 'bin' / 'python').write_text('', encoding='utf-8')
    commands = []
    monkeypatch.setattr(environment_install, '_run',
                        lambda command, **kwargs: commands.append(command))
    monkeypatch.setattr(environment_install, '_pip_prefix', lambda staging: [])
    environment_install._install({'no_build_isolation': ['cooltools>=0.6']}, staging, None)
    built = [command for command in commands if 'cooltools>=0.6' in command]
    assert built, commands
    assert '--no-build-isolation' in built[0]
    assert '--no-deps' in built[0]


def test_a_bare_requirement_may_build_without_isolation():
    from operonsi import environment_install

    environment_install._validate({'no_build_isolation': ['cooltools>=0.6']})
    environment_install._validate({'no_build_isolation': ['pkg @ https://example.test/pkg.whl']})
    with pytest.raises(ValueError):
        environment_install._validate({'no_build_isolation': ['http://example.test/pkg.tar.gz']})


def test_a_failed_preparation_records_why(tmp_path):
    from operonsi import environment_install

    environment_install._write_progress('demo', tmp_path, {'name': 'demo', 'phase': 'installing'})
    assert environment_install.mark_failed('demo', tmp_path, ValueError('boom'))
    progress = environment_install.read_progress('demo', tmp_path)
    assert progress['phase'] == 'failed'
    assert 'boom' in progress['error']

    environment_install._write_progress('done', tmp_path, {'name': 'done', 'phase': 'ready'})
    assert not environment_install.mark_failed('done', tmp_path, ValueError('late'))
    assert environment_install.read_progress('done', tmp_path)['phase'] == 'ready'


def test_a_promoted_environment_forgets_its_staging_prefix(tmp_path):
    from operonsi.environment_install import _relocate

    root = tmp_path / 'genomics'
    root.mkdir()
    stale = tmp_path / '.staging-genomics-abcd1234'
    wrapper = root / 'bin' / 'tRNAscan-SE'
    wrapper.parent.mkdir()
    wrapper.write_text('#!/bin/sh\nPERL5LIB="%s/lib/tRNAscan-SE" exec perl "$0" "$@"\n' % stale,
                       encoding='utf-8')
    binary = root / 'bin' / 'tool.bin'
    binary.write_bytes(b'\x00\x01' + str(stale).encode('utf-8'))

    changed = _relocate(root)

    assert changed == 1
    assert str(stale) not in wrapper.read_text(encoding='utf-8')
    assert root.as_posix() in wrapper.read_text(encoding='utf-8')
    assert str(stale).encode('utf-8') in binary.read_bytes()


def test_a_conda_build_tag_is_rewritten_to_the_packaged_version(tmp_path):
    site = tmp_path / 'lib' / 'python3.10' / 'site-packages'
    legacy = site / 'vina-aafe735_mod-py3.10.egg-info'
    legacy.mkdir(parents=True)
    (legacy / 'PKG-INFO').write_text(
        'Metadata-Version: 2.1\nName: vina\nVersion: aafe735-mod\nSummary: bindings\n',
        encoding='utf-8',
    )
    meta = tmp_path / 'conda-meta'
    meta.mkdir()
    (meta / 'vina-1.2.2-h1234_0.json').write_text(
        '{"name": "vina", "version": "1.2.2", "build": "h1234_0"}',
        encoding='utf-8',
    )

    repaired = environment_install.repair_metadata_versions(tmp_path)

    assert repaired == 1
    updated = site / 'vina-1.2.2.egg-info'
    assert updated.is_dir()
    assert 'Version: 1.2.2' in (updated / 'PKG-INFO').read_text(encoding='utf-8')


def test_a_valid_metadata_version_is_left_alone(tmp_path):
    site = tmp_path / 'lib' / 'python3.11' / 'site-packages'
    valid = site / 'numpy-1.26.4.dist-info'
    valid.mkdir(parents=True)
    (valid / 'METADATA').write_text('Metadata-Version: 2.1\nName: numpy\nVersion: 1.26.4\n', encoding='utf-8')

    assert environment_install.repair_metadata_versions(tmp_path) == 0
    assert valid.is_dir()
    assert 'Version: 1.26.4' in (valid / 'METADATA').read_text(encoding='utf-8')


def test_a_long_temp_root_is_replaced_for_worker_steps(tmp_path):
    from operonsi.environments import TEMP_LIMIT, short_temp_root

    long_root = str(tmp_path / ('deep/' * 20))
    assert short_temp_root({'TMPDIR': long_root}) in (None, '/tmp', '/var/tmp')
    values = {'TMPDIR': long_root}
    if short_temp_root(values):
        assert len(short_temp_root(values)) <= TEMP_LIMIT


def test_a_short_temp_root_is_left_alone():
    from operonsi.environments import short_temp_root

    assert short_temp_root({'TMPDIR': '/tmp'}) is None

def test_a_venv_is_rebound_to_the_running_interpreter(tmp_path):
    """A new server build replaces the interpreter a shared venv inherits from."""
    import os
    import pathlib
    import sys

    from operonsi import environment_install

    root = tmp_path / 'envs'
    environment = root / 'openmm81'
    (environment / 'bin').mkdir(parents=True)
    (environment / 'pyvenv.cfg').write_text(
        'home = /gone/bin\ninclude-system-site-packages = true\nexecutable = /gone/bin/python3.11\n',
        encoding='utf-8')
    (environment / 'bin' / 'python3.11').symlink_to('/gone/bin/python3.11')
    (environment / 'bin' / 'python3').symlink_to('python')
    (environment / 'bin' / 'python').symlink_to('python3')
    assert not (environment / 'bin' / 'python').exists()

    changed = environment_install.rebind_venv(str(environment))

    assert changed
    bound = str(os.readlink(environment / 'bin' / 'python3.11')).removeprefix('\\\\?\\')
    assert bound == sys.executable
    assert os.readlink(environment / 'bin' / 'python') == 'python3.11'
    config = (environment / 'pyvenv.cfg').read_text(encoding='utf-8')
    assert 'home = ' + str(pathlib.Path(sys.executable).parent) in config
    assert '/gone' not in config

def test_a_successful_preparation_forgets_the_previous_failure(tmp_path):
    """A ready environment must not keep showing an error from an older attempt."""
    from operonsi import environment_install

    root = tmp_path / 'envs'
    root.mkdir()
    environment_install._write_progress('demo', root, {'phase': 'failed', 'error': 'boom', 'detail': 'x'})
    assert environment_install.read_progress('demo', root)['error'] == 'boom'

    progress = environment_install.mark_ready('demo', root, environment_install.read_progress('demo', root))

    assert progress['phase'] == 'ready'
    stored = environment_install.read_progress('demo', root)
    assert stored['phase'] == 'ready'
    assert not stored.get('error')
    assert not stored.get('detail')


def test_transfers_are_bounded_by_progress_not_wall_clock():
    """A slow link is not a failure: only a stalled transfer should stop."""
    signature = __import__('inspect').signature(environment_install._download)
    assert signature.parameters['deadline'].default is None
    assert environment_install.TRANSFER_SECONDS == 0
    assert environment_install.PIP_TRANSFER_SECONDS == 0


def test_remote_rpc_has_no_wall_clock_ceiling_by_default():
    from operonsi.remote import client
    assert client.RPC_HARD_SECONDS == 0


def test_a_transfer_never_ends_on_a_clock():
    """Downloads and builds wait for bytes; only local probes keep a cap."""
    import inspect

    from operonsi import plugins
    from operonsi.engine.fs import FileLock

    import pathlib

    assert inspect.signature(plugins.run_process).parameters['timeout'].default is None
    assert inspect.signature(FileLock.__init__).parameters['timeout'].default is None

    acquisition = (pathlib.Path(__file__).resolve().parents[1]
                   / 'operonsi/environment_store/acquisition.py').read_text()
    for capped in ('timeout=900', 'timeout=1200', 'timeout=1800'):
        assert capped not in acquisition, capped
import operonsi.environment_install as install


def test_a_dead_torch_mirror_falls_back_to_the_interpreter_index(monkeypatch):
    seen = []

    def fake_run(command, **kwargs):
        seen.append(list(command))
        if "https://mirrors.example.invalid/pypi/simple" in command:
            raise RuntimeError("ERROR: Could not find a version that satisfies the requirement torch==2.3.1")
        return None

    monkeypatch.setattr(install, "_run", fake_run)
    entry = {
        "torch_cuda": False,
        "torch_version": "2.3.1",
        "torch_index_url": "https://mirrors.example.invalid/pypi/simple",
    }
    messages = []
    install._install_torch(entry, ["python", "-m", "pip", "install"], {}, messages.append, progress=None)

    assert len(seen) == 2
    assert "--index-url" in seen[0]
    assert "https://mirrors.example.invalid/pypi/simple" in seen[0]
    # The declared mirror failed, so the next attempt names a known public index
    # explicitly instead of relying on the interpreter's implicit default.
    assert "--index-url" in seen[1]
    assert "https://mirrors.example.invalid/pypi/simple" not in seen[1]
    assert seen[1][-1] == "torch==2.3.1"
    # The failure message is present; index 0 is the pip-index latency log.
    assert any("mirrors.example.invalid" in message for message in messages)


def test_the_torch_fallback_stops_at_the_first_success(monkeypatch):
    seen = []

    def fake_run(command, **kwargs):
        seen.append(list(command))
        return None

    monkeypatch.setattr(install, "_run", fake_run)
    entry = {"torch_cuda": True, "torch_version": "2.6.0", "torch_index_url": "https://mirrors.example/pypi"}
    install._install_torch(entry, ["python", "-m", "pip", "install"], {}, lambda message: None)

    assert len(seen) == 1
    assert seen[0][-1] == "torch==2.6.0"


def test_apply_patches_is_idempotent_and_scoped(tmp_path):
    from operonsi import environment_install

    site = tmp_path / 'lib' / 'python3.11' / 'site-packages' / 'simtk' / 'openmm' / 'app'
    site.mkdir(parents=True)
    target = site / '__init__.py'
    target.write_text('from openmm.app import *\n', encoding='utf-8')
    entry = {'patches': [{
        'path': 'simtk/openmm/app/__init__.py',
        'marker': '__path__ = list(_openmm_app.__path__)',
        'content': 'import openmm.app as _openmm_app\n__path__ = list(_openmm_app.__path__)\n',
    }]}
    applied = environment_install.apply_patches(tmp_path, entry)
    assert applied == ['lib/python3.11/site-packages/simtk/openmm/app/__init__.py']
    body = target.read_text(encoding='utf-8')
    assert body.startswith('from openmm.app import *')
    assert '__path__ = list(_openmm_app.__path__)' in body
    assert environment_install.apply_patches(tmp_path, entry) == []


def test_apply_patches_supports_write_mode(tmp_path):
    from operonsi import environment_install

    root = tmp_path / 'Lib' / 'site-packages' / 'pkg'
    root.mkdir(parents=True)
    entry = {'patches': [{'path': 'pkg/__init__.py', 'mode': 'write', 'content': 'VALUE = 1\n'}]}
    assert environment_install.apply_patches(tmp_path, entry) == ['Lib/site-packages/pkg/__init__.py']
    assert (root / '__init__.py').read_text(encoding='utf-8') == 'VALUE = 1\n'


def test_validate_rejects_patch_paths_outside_site_packages():
    import pytest

    from operonsi import environment_install

    with pytest.raises(ValueError):
        environment_install._validate({'python': '3.11', 'patches': [{'path': '../escape.py', 'content': 'x\n'}]})
    with pytest.raises(ValueError):
        environment_install._validate({'python': '3.11', 'patches': [{'path': 'ok.py', 'mode': 'merge', 'content': 'x\n'}]})

def _previous_tree(root: Path, name: str, source: Path) -> Path:
    """Lay out the hidden directory a crash between the two commit renames leaves."""
    entry = environments.load(source)[name]
    previous = root / f'.previous-{name}-deadbeef'
    python = previous / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\n', encoding='utf-8')
    python.chmod(0o755)
    (previous / 'receipt.json').write_text(
        json.dumps({'spec_sha256': environment_install.spec_sha256(entry)}), encoding='utf-8')
    return previous


def test_state_restores_the_tree_an_interrupted_commit_left(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': []}})
    root = tmp_path / 'external'
    previous = _previous_tree(root, 'demo', source)

    state = environment_install.state('demo', root, source)

    assert state['status'] == 'ready'
    assert state['interpreter'] == str(root / 'demo' / 'bin' / 'python')
    assert (root / 'demo' / 'bin' / 'python').is_file()
    assert not previous.exists()


def test_state_does_not_touch_a_commit_that_is_still_running(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': []}})
    root = tmp_path / 'external'
    previous = _previous_tree(root, 'demo', source)
    environment_install._write_progress(
        'demo', root, {'name': 'demo', 'phase': 'committing',
                       'updated_at': environment_install._now()})

    environment_install.state('demo', root, source)

    assert previous.is_dir()
    assert not (root / 'demo').exists()


def test_state_recovers_after_an_interrupted_preparation_went_stale(tmp_path):
    source = manifest(tmp_path / 'source', {'demo': {'python': '3.11', 'imports': []}})
    root = tmp_path / 'external'
    previous = _previous_tree(root, 'demo', source)
    environment_install._write_progress(
        'demo', root, {'name': 'demo', 'phase': 'committing',
                       'updated_at': '2020-01-01T00:00:00Z'})

    environment_install.state('demo', root, source)

    assert not previous.exists()
    assert (root / 'demo' / 'bin' / 'python').is_file()

class _FlakyRename:
    """A path whose rename fails a number of times, like a scanner holding it."""

    def __init__(self, real, failures):
        self.real = real
        self.failures = failures

    def rename(self, target):
        if self.failures:
            self.failures -= 1
            raise PermissionError(13, 'Access is denied')
        return self.real.rename(target)


def test_rename_retries_a_transient_windows_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install.time, 'sleep', lambda seconds: None)
    real = tmp_path / 'env'
    real.mkdir()
    flaky = _FlakyRename(real, 2)
    environment_install._rename_with_retry(flaky, tmp_path / '.previous-env', attempts=4)
    assert (tmp_path / '.previous-env').is_dir()
    assert not real.exists()


def test_rename_gives_up_after_its_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_install.time, 'sleep', lambda seconds: None)
    real = tmp_path / 'env'
    real.mkdir()
    flaky = _FlakyRename(real, 99)
    with pytest.raises(PermissionError):
        environment_install._rename_with_retry(flaky, tmp_path / '.previous-env', attempts=3)
    assert real.is_dir()


def test_a_stale_previous_tree_is_swept_once_the_target_committed(tmp_path):
    (tmp_path / 'esm3' / 'bin').mkdir(parents=True)
    stale = tmp_path / '.previous-esm3-abc12345'
    (stale / 'bin').mkdir(parents=True)
    environment_install._sweep_previous('esm3', tmp_path)
    assert (tmp_path / 'esm3').is_dir()
    assert not stale.exists()


def test_sweep_keeps_previous_tree_when_target_is_missing(tmp_path):
    stale = tmp_path / '.previous-esm3-abc12345'
    (stale / 'bin').mkdir(parents=True)
    environment_install._sweep_previous('esm3', tmp_path)
    assert stale.is_dir()


def test_commit_reports_a_directory_that_stays_locked(tmp_path, monkeypatch):
    final = tmp_path / 'env'
    (final / 'bin').mkdir(parents=True)
    staging = tmp_path / '.staging-env'
    staging.mkdir()

    def locked(source, target, *args, **kwargs):
        raise PermissionError(13, 'Access is denied')

    monkeypatch.setattr(environment_install, '_rename_with_retry', locked)
    with pytest.raises(RuntimeError) as error:
        environment_install._commit('env', staging, final)
    assert 'still in use' in str(error.value)
    assert final.is_dir()

