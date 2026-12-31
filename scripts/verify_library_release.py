"""Install and exercise a library against the released application, in isolation.

No desktop, editable install, user profile or external scientific tool is used.
External tool adapters are exercised with synthetic outputs, not biological data.
"""
import argparse
import hashlib
import importlib
import json
import os
import shutil
import zipfile
from pathlib import Path

LEGACY_APPLICATION = False


def _bind_released_application():
    """Studio 3.1.0 ships the implementation as biopipe.*; newer builds as operonsi.*."""
    global LEGACY_APPLICATION
    import importlib.util
    import sys
    if importlib.util.find_spec("operonsi.library_bundle") is not None:
        return
    import biopipe
    import pkgutil
    LEGACY_APPLICATION = True
    sys.modules.setdefault('operonsi', biopipe)
    for info in pkgutil.walk_packages(biopipe.__path__, biopipe.__name__ + '.'):
        name = info.name
        try:
            module = __import__(name, fromlist=['*'])
        except ImportError:
            continue
        sys.modules.setdefault('operonsi.' + name.split('.', 1)[1], module)


_bind_released_application()
import subprocess
import sys


def application_digest():
    import operonsi
    root = Path(operonsi.__file__).resolve().parent.parent
    digest = hashlib.sha256()
    for folder in ('operonsi', 'operonsi_sdk', 'src'):
        for path in sorted((root / folder).rglob('*')):
            if path.is_file() and path.suffix in {'.py', '.json'}:
                digest.update(path.relative_to(root).as_posix().encode() + b'\0' + path.read_bytes())
    return digest.hexdigest()


def probe(lock, work):
    from operonsi.bytecode import filesystem_path
    from operonsi.targets import activate
    from operonsi.plugins import load_runtime
    state = json.loads(lock.read_text(encoding='utf-8'))
    activate(state)
    load_runtime(state)
    by_id = {d['id']: d for d in state['descriptors']}
    namespace = by_id['resource_preflight']['entry_point'].split('.steps.')[0] + '.steps'
    resources = importlib.import_module(namespace + '._resources_common')
    assert {'rfam', 'amrfinder', 'antismash'} <= set(resources.load_resources())
    profile = Path(filesystem_path(work / 'profile'))
    assert resources.manifest_path().is_relative_to(profile), str(resources.manifest_path())
    # Each wheel gets its own helpers/resources. None may fall back to app data.
    for item in state['packages']:
        if item.get('origin') != 'wheel':
            continue
        module = 'operonsi_library_' + item['name'].replace('-', '_').replace('.', '_')
        helper = importlib.import_module(module + '.steps._resources_common')
        assert helper.manifest_path().is_relative_to(profile), str(helper.manifest_path())
        assert {'rfam', 'amrfinder', 'antismash'} <= set(helper.load_resources())
    import pytest
    import sys
    sys.path.insert(0, str(work))
    fixtures = work / 'cases/fixtures'
    fixtures.mkdir(exist_ok=True)
    shutil.copyfile(Path(__file__).resolve().parents[1] / 'tests/fixtures/backbone_1bc8_c60_75.pdb',
                    fixtures / 'backbone_1bc8_c60_75.pdb')
    status = pytest.main([str(work / 'cases'), '-q', '-k', 'not real_', '--import-mode=importlib',
                          '--basetemp', str(work / 'test-temp')])
    if status:
        raise SystemExit(status)


def ensure_bundled_seed(source):
    """Give a slim application wheel the factory seed it has not installed yet."""
    from operonsi.library_location import source_root
    if source_root() is not None:
        return
    import operonsi
    import shutil
    host = Path(operonsi.__file__).resolve().parent.parent
    target = host / 'library' / 'seed'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source / 'library' / 'seed', target)


def _forward_minimum_bundle(bundle, work, application):
    """Return a verification copy whose minimum matches the installed app.

    The only changed byte is library.json minimum_application. Package and
    source hashes are untouched, so this exercises the exact shipped code.
    """
    from packaging.version import Version
    with zipfile.ZipFile(bundle) as archive:
        document = json.loads(archive.read('library.json'))
        if Version(document['minimum_application']) <= Version(application):
            return bundle
        target = work / 'forward-minimum.operon-library.zip'
        with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED) as output:
            for entry in archive.infolist():
                payload = archive.read(entry.filename)
                if entry.filename == 'library.json':
                    document['minimum_application'] = str(application)
                    payload = json.dumps(document, indent=2).encode()
                output.writestr(entry, payload)
    return target


def verify(source, bundle, work, forward_minimum=False):
    # Load this release helper without making the repository importable.
    import runpy
    helper = runpy.run_path(str(source / 'scripts/release_library.py'))
    config = helper['configuration'](source)
    helper['released_application'](source, config)
    ensure_bundled_seed(source)
    if work.exists():
        raise ValueError('Use a new empty verification directory')
    work.mkdir(parents=True)
    temporary = work / 'temp'
    temporary.mkdir()
    for key in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[key] = str(temporary)
    import tempfile
    tempfile.tempdir = str(temporary)
    os.environ['OPERONSI_RUNTIME_CONFIG'] = str(work / 'runtime.json')
    os.environ['OPERONSI_ADMISSION_DIR'] = str(work / 'admission')
    from operonsi.plugins import PluginManager
    from operonsi.library_bundle import sha256
    from src.web.models import Graph
    before_files = application_digest()
    manager = PluginManager(work / 'profile')
    _install = manager.install
    def _install_any(path, **kwargs):
        if str(path).lower().endswith('.operon-library.zip'):
            from operonsi.library_bundle import install_bundle
            return install_bundle(manager, path)
        return _install(path, **kwargs)
    manager.install = _install_any
    old = manager.state()
    old_graph = manager.pin(Graph.model_validate({'nodes': [{'id': 'pca', 'kind': 'operator', 'operator': 'pca',
        'position': {'x': 0, 'y': 0}, 'params': {'n_components': 2}}], 'edges': []}))
    manager.manage('operonsi-microbiome', 'disable')
    install_bundle_path = _forward_minimum_bundle(bundle, work, config['build_application']) if forward_minimum else bundle
    state = manager.install(install_bundle_path)
    assert state['library_release']['version'] == config['version']
    assert manager.source_root.is_relative_to(work / 'profile')
    assert next(p for p in state['packages'] if p['name'] == 'operonsi-microbiome')['enabled'] is False
    assert manager.install(install_bundle_path)['generation'] == state['generation']
    historical = manager.snapshot(old_graph)
    pinned_pca = next(d for d in historical['descriptors'] if d['id'] == 'pca')
    assert pinned_pca['implementation'] == old_graph.plugin_lock['pca']
    assert old_graph.nodes[0].params == {'n_components': 2}
    before = {d['id'] for d in old['descriptors']}
    after = {d['id'] for d in state['descriptors']}
    assert before <= after
    assert {'amrfinder_plus', 'antismash_bgc', 'assembly_stats', 'crispr_array_detect',
            'flye_assemble', 'rfam_scan', 'trnascan_se'} <= after
    cases = work / 'cases'
    cases.mkdir()
    namespace = next(d['entry_point'].split('.steps.')[0] + '.steps' for d in state['descriptors']
                     if d['id'] == 'resource_preflight')
    # Reuse the author's parser/adapter tests, but import the INSTALLED wheel.
    # The source checkout and its conftest are deliberately absent from sys.path.
    test_files = [f'test_extension{number}.py' for number in
                  (110, 155, 199, 200, 203, 207, 246, 254, 279, *range(350, 357))]
    for filename in [*test_files, 'test_export_results.py']:
        original = source / 'tests' / filename
        content = original.read_text(encoding='utf-8').replace('src.task.step.steps', namespace)
        (cases / original.name).write_text(content, encoding='utf-8')
    helper = source / 'tests' / 'port_helpers.py'
    if helper.is_file():
        shutil.copyfile(helper, work / 'port_helpers.py')
    lock = work / 'lock.json'
    lock.write_text(json.dumps(state), encoding='utf-8')
    subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()), '--probe', str(lock),
                    '--work', str(work)], cwd=work, check=True)
    # Real worker + Reader + streaming planner, with the new library lock.
    import yaml
    job = work / 'job'
    job.mkdir()
    data = work / 'input.csv'
    data.write_text('a,b\n1,2\n3,4\n', encoding='utf-8')
    manifest = {'sources': {'X': {'path': str(data), 'dims': ['sample', 'feature'],
                                 'labels': {'feature': 'builtin'}}},
                'steps': [{'name': 'describe', 'inputs': ['X']}],
                'runtime': {'memory': {'enabled': True, 'budget_mb': 4, 'chunk_mb': .01}}}
    (job / 'task.yaml').write_text(yaml.safe_dump(manifest), encoding='utf-8')
    (job / 'plugins.lock.json').write_text(json.dumps(state), encoding='utf-8')
    subprocess.run([sys.executable, '-I', '-m', 'operonsi.worker', str(job)], cwd=work, check=True)
    summary = json.loads((job / 'output/run_summary.json').read_text(encoding='utf-8'))
    memory = json.loads(Path(summary['memory_report']).read_text(encoding='utf-8'))
    assert summary['steps'] and memory['plans'][0]['mode'] == 'stream'
    assert application_digest() == before_files
    report = {'application': config['build_application'], 'library': config['version'],
              'bundle_sha256': sha256(bundle),
              'minimum_application': config['minimum_application'],
              'forward_minimum_compatibility': bool(forward_minimum),
              'operators': sum(d['kind'] == 'operator' for d in state['descriptors']),
              'readers': sum(d['kind'] == 'reader' for d in state['descriptors']),
              'added': sorted(after - before), 'application_unchanged': True,
              'old_pin_and_parameters_preserved': True, 'idempotent_install': True,
              'disabled_provider_preserved': True, 'worker_streaming': True,
              'external_tools': 'Synthetic adapters only; real tool/database execution not tested',
              'passed': True}
    (work / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--allow-forward-minimum', action='store_true')
    parser.add_argument('--probe', type=Path)
    args = parser.parse_args()
    if args.probe:
        probe(args.probe.resolve(), args.work.resolve())
    else:
        verify(args.source.resolve(), args.bundle.resolve(), args.work.resolve(), args.allow_forward_minimum)
