from operonsi_sdk.format_inference import infer_legacy_formats as _infer
from scripts.migrate_format_declarations import migrate
import pytest


def infer_legacy_formats(declaration, source, name):
    return _infer(declaration, 'from operonsi_sdk import Form, FileArtifact\n' + source, name)


def test_annotation_and_ambiguity():
    declaration = {'kind': 'reader', 'contracts': {'inputs': [], 'output': {'kind': ['form', 'file']}}}
    result = infer_legacy_formats(declaration, 'class R:\n def read(self) -> Form: return Form()', 'R')
    assert result['data_formats']['outputs'][0]['representations'] == ['form']
    result = infer_legacy_formats(declaration, 'class R:\n def read(self): return helper()', 'R')
    assert result['data_formats'] is None and result['diagnostics']
    result = infer_legacy_formats(declaration, 'class R:\n def read(self):\n  temporary = Form()\n  return helper()', 'R')
    assert result['data_formats'] is None


def test_dry_run_apply_backup_without_imports(tmp_path):
    source = "from operonsi_sdk import Form\nraise RuntimeError('never import')\nclass R:\n definition = {'id':'R','kind':'reader','protocol_version':1,'contracts':{'inputs':[],'output':{}}}\n def read(self) -> Form: return Form()\n"
    path = tmp_path / 'reader.py'
    path.write_text(source, encoding='utf-8')
    (tmp_path / 'reader.parameters.json').write_text('{"type":"object"}')
    result = migrate(tmp_path)
    assert len(result['proposals']) == 1 and path.read_text() == source
    migrate(tmp_path, True)
    text = path.read_text()
    assert "'protocol_version':1" in text and "'protocol_revision': '1.0'" in text
    assert path.with_name('reader.py.pre-protocol1').read_text() == source
    assert not migrate(tmp_path)['changed_files']


@pytest.mark.parametrize('body, expected', [
    ('temporary = Form()\n  return FileArtifact()', 'file_artifact'),
    ('value = Form()\n  alias = value\n  return alias', 'form'),
    ('if flag:\n   return FileArtifact()\n  return Form()', None),
    ('if flag:\n   return helper()\n  return Form()', None),
    ('return external_loader()', None),
    ('return make_form()', 'form'),
])
def test_read_output_flow(body, expected):
    source = 'def make_form():\n return Form()\nclass R:\n def read(self):\n  ' + body
    value = infer_legacy_formats({'kind': 'reader', 'contracts': {'inputs': [], 'output': {'kind': ['form', 'file']}}}, source, 'R')
    if expected is None:
        assert value['data_formats'] is None
    else:
        assert value['data_formats']['outputs'][0]['representations'] == [expected]


def test_context_output_alias_and_report_export():
    declaration = {'kind': 'operator', 'output_parameter': 'output', 'contracts': {'inputs': [{'numeric': True}], 'output': {}}}
    source = 'from operonsi_sdk import Form as F\nclass S:\n def run(self, ctx, inputs):\n  result = F()\n  ctx["out"] = result\n'
    assert infer_legacy_formats(declaration, source, 'S')['data_formats']['outputs'][0]['representations'] == ['form']
    early = source.replace('  result = F()', '  if flag:\n   return\n  result = F()')
    assert infer_legacy_formats(declaration, early, 'S')['data_formats'] is None
    declaration['contracts']['output'] = {'mode': 'report'}
    assert infer_legacy_formats(declaration, source + ' def export(self, ctx):\n  return Form()', 'S')['data_formats']['outputs'] == []


def test_existing_backup_is_never_overwritten(tmp_path):
    path = tmp_path / 'r.py'
    source = "from operonsi_sdk import Form\nclass R:\n definition={'id':'R','kind':'reader','protocol_version':1,'contracts':{'inputs':[],'output':{}}}\n def read(self): return Form()\n"
    path.write_text(source)
    (tmp_path / 'r.parameters.json').write_text('{"type":"object"}')
    backup = tmp_path / 'r.py.pre-protocol1'
    backup.write_bytes(b'previous')
    with pytest.raises(ValueError, match='Backup already exists'):
        migrate(tmp_path, True)
    assert path.read_text() == source and backup.read_bytes() == b'previous'


def test_polymorphic_inputs_and_untrusted_names_require_review():
    declaration = {'kind': 'operator', 'output_parameter': 'output', 'contracts': {'inputs': [{'kind': ['form', 'file']}], 'output': {}}}
    assert infer_legacy_formats(declaration, 'class S:\n def run(self,ctx,inputs): ctx["out"]=Form()', 'S')['data_formats'] is None
    reader = {'kind': 'reader', 'contracts': {'inputs': [], 'output': {'kind': ['form', 'file']}}}
    for prefix in ('from unrelated import Form\n', 'class Form: pass\n', '',
                   'from operonsi_sdk import Form\nfrom unrelated import Form\n'):
        assert _infer(reader, prefix + 'class R:\n def read(self): return Form()', 'R')['data_formats'] is None


def test_file_contract_remains_file_and_conflicting_flow_is_reviewed():
    declaration = {'kind': 'reader', 'contracts': {'inputs': [], 'output': {'kind': 'file', 'numeric': False}}}
    result = infer_legacy_formats(declaration, 'class R:\n def read(self): return read_file_source()', 'R')
    assert result['data_formats']['outputs'][0]['representations'] == ['file_artifact']
    assert infer_legacy_formats(declaration, 'class R:\n def read(self): return Form()', 'R')['data_formats'] is None


def test_publication_failure_rolls_back_previous_sources(tmp_path, monkeypatch):
    import operonsi.format_migration as migration
    original = {}
    for name in ('a', 'b'):
        path = tmp_path / (name + '.py')
        source = "from operonsi_sdk import Form\nclass R:\n definition={'id':'R','kind':'reader','protocol_version':1,'contracts':{'inputs':[],'output':{}}}\n def read(self): return Form()\n"
        path.write_text(source)
        original[path] = path.read_bytes()
        path.with_suffix('.parameters.json').write_text('{"type":"object"}')
    replace = migration.os.replace
    def fail_second(source, destination):
        if destination.name == 'b.py' and '.protocol1-restore-' not in source.name:
            raise PermissionError('simulated publication denial')
        return replace(source, destination)
    monkeypatch.setattr(migration.os, 'replace', fail_second)
    with pytest.raises(PermissionError):
        migrate(tmp_path, True)
    for path, data in original.items():
        assert path.read_bytes() == data
        assert path.with_name(path.name + '.pre-protocol1').read_bytes() == data
    assert not list(tmp_path.glob('*.protocol1-*'))


def test_scaffolds_keep_required_formats_with_localization(tmp_path):
    from operonsi.developer import scaffold, check_source
    for template in ('operator', 'reader'):
        project = tmp_path / template
        scaffold(project, template)
        descriptor = check_source(project)['descriptors'][0]
        assert descriptor['protocol_revision'] == '1.0'
        assert descriptor['data_formats']['outputs'][0]['representations'] == ['form']
        assert len(descriptor['data_formats']['inputs']) == (0 if template == 'reader' else 1)


def test_cli_dry_run_and_review_exit_code(tmp_path):
    import json
    import subprocess
    import sys
    root = tmp_path / 'library'
    root.mkdir()
    (root / 'demo.py').write_text("raise RuntimeError('never import')\nclass S:\n definition={'protocol_version':1,'id':'lab.s','kind':'operator','inputs_arity':1,'output_parameter':'output','contracts':{'inputs':[{'kind':['form','file']}],'output':{}}}\n def run(self,ctx,inputs): ctx['out']=helper()\n")
    (root / 'demo.parameters.json').write_text('{"type":"object"}')
    result = subprocess.run([sys.executable, '-m', 'operonsi.format_migration', str(root)],
                            capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert result.returncode == 2, result.stderr
    report = json.loads(result.stdout)
    assert report['applied'] is False and len(report['review_required']) == 1
    assert not list(root.glob('*.pre-protocol1'))


def test_reader_scaffold_wheel_install_and_read(tmp_path):
    import json
    import subprocess
    import sys
    from operonsi.developer import scaffold, build
    from operonsi.plugins import PluginManager
    project = tmp_path / 'reader_example'
    scaffold(project, 'reader')
    wheel = build(project)['wheels'][0]
    manager = PluginManager(tmp_path / 'profile', source_root=None)
    manager.install(wheel)
    descriptor = next(d for d in manager.state()['descriptors'] if d['id'] == 'example.reader_example')
    assert descriptor['protocol_revision'] == '1.0'
    code = '''import json,sys,numpy as np
from pathlib import Path
from operonsi.targets import activate
from operonsi.plugins import load_runtime
state=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
state['_runtime_root']=str(Path(sys.argv[1]).parent)
activate(state); load_runtime(state)
from src.reader import read_source
path=Path(sys.argv[2]); np.save(path,np.array([[1.,2.]]))
out=read_source(path,['sample','feature'],{},reader_id='example.reader_example')
print(json.dumps(out.data.tolist()))
'''
    result = subprocess.run([sys.executable, '-c', code, str(manager.registry), str(tmp_path / 'input.npy')],
                            capture_output=True, text=True, encoding='utf-8', timeout=45)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == [[1., 2.]]


def test_legacy_protocol3_declaration_migrates_with_backup_and_is_idempotent(tmp_path):
    import ast
    source = (
        "from operonsi_sdk import Form\n"
        "class R:\n"
        "    definition = {'id': 'R', 'kind': 'reader', 'protocol_version': 3, "
        "'protocol_revision': '3.7', 'contracts': {'inputs': [], 'output': {'kind': ['form', 'file']}}}\n"
        "    def read(self) -> Form: return Form()\n"
    )
    path = tmp_path / 'legacy_reader.py'
    path.write_text(source, encoding='utf-8')
    (tmp_path / 'legacy_reader.parameters.json').write_text('{"type":"object"}')
    preview = migrate(tmp_path)
    assert preview['changed_files'] == ['legacy_reader.py']
    assert preview['review_required'] == []
    assert path.read_text(encoding='utf-8') == source
    migrated = migrate(tmp_path, True)
    assert migrated['changed_files'] == ['legacy_reader.py']
    text = path.read_text(encoding='utf-8')
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'R')
    assign = next(n for n in cls.body if isinstance(n, ast.Assign))
    fields = ast.literal_eval(assign.value)
    assert fields['protocol_version'] == 1
    assert fields['protocol_revision'] == '1.0'
    assert fields['data_formats'] == {
        'inputs': [],
        'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
    }
    backup = tmp_path / 'legacy_reader.py.pre-protocol1'
    assert backup.read_bytes() == source.encode('utf-8')
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    assert migrate(tmp_path)['changed_files'] == []
    assert migrate(tmp_path, True)['changed_files'] == []
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == before
