"""Exercise docs/protocol/operator-library.md in a fresh interpreter."""

import json
import os
from pathlib import Path
import subprocess
import sys
from textwrap import dedent

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _check(tmp_path, script, *, standalone=True):
    flags = ["-I", "-S"] if standalone else []
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERON_", "PYTHONPATH"))}
    code = "import sys\nsys.path.insert(0, sys.argv[1])\n" + dedent(script)
    if standalone:
        code += """
for name in ('operon.libraries.binding', 'operon.planning.graph_models', 'operon_sdk', 'pydantic'):
    assert name not in sys.modules, name
"""
    result = subprocess.run(
        [sys.executable, "-B", *flags, "-c", code, str(ROOT)],
        cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("empty_libraries", [False, True])
def test_discovery_with_an_empty_data_root(tmp_path, empty_libraries):
    if empty_libraries:
        (tmp_path / "libraries").mkdir()
    _check(tmp_path, """
        from pathlib import Path
        from operon import analysis

        found = analysis.discover(data=Path.cwd())
        assert {op['operator_id'] for op in found['operators']} == {
            'table.group', 'chart.bar', 'report.summary', 'table.m49_region',
        }
    """)


def test_installed_operator_can_be_discovered_and_frozen_without_site_packages(tmp_path):
    from operon.libraries import build_library_wheel, install_library
    from library_fixtures import table_companions

    operator = ROOT / "library/tables/table.group"
    metadata = json.loads((operator / "operator.json").read_bytes())
    metadata["id"] = metadata.pop("operator_id")
    release = {"name": metadata.pop("library_id"), "version": metadata.pop("library_version")}
    folder = tmp_path / "table"
    (folder / "operators").mkdir(parents=True)
    (folder / "operators/group.py").write_bytes((operator / "operator.py").read_bytes())
    manifest = {
        "library": release,
        "operators": [{**metadata, "title": "Group", "entry": "operators.group:run"}],
    }
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    table_companions(folder, "operators/group.py", "table.group")
    install_library(tmp_path / "data", build_library_wheel(folder))

    _check(tmp_path, r"""
        import json
        from pathlib import Path
        from operon import analysis

        analysis.TABLES = Path.cwd() / "absent"
        data = Path.cwd() / "data"
        found = analysis.discover(data=data)
        identity = {"library_id": "tables", "library_version": "1.3.0", "operator_id": "table.group"}
        op, = found["operators"]
        assert {k: op[k] for k in identity} == identity
        assert not found.get("unsupported_operators")
        ws = analysis.Workspace(data, {"username": "reader", "created_at": "fixture"})
        graph = {
            "graph_id": "groups",
            "inputs": {"csv": {"file": "data.csv", "type": "text"}},
            "nodes": [{"id": "grouped", "operator": identity, "inputs": {"csv": "input.csv"},
                       "params": {"group": "group", "value": "value"}}],
            "outputs": {},
        }
        saved = ws.save(json.dumps(graph))
        built = ws.build(saved["revision"], json.dumps({"csv": "group,value\nA,1\nA,3\n"}))
        assert ws.preview(built["capsule_id"])["operators"] == [identity]
        run = ws.run(built["capsule_id"])
        assert run["result"] == run["file_sha256"] == {} and run["status"] == "succeeded"
        step, = run["steps"]
        assert step["outputs"] == {"groups": [{"group": "A", "count": 2, "sum": 4, "mean": 2}]}
        assert step["port_sha256"].keys() == {"groups", "form"}
        assert "operators.group" not in sys.modules
    """)


def test_package_helpers_do_not_load_graph_bindings(tmp_path):
    _check(tmp_path, """
        from operon import libraries
        from operon.libraries import LibraryError, install_library, list_operators, read_library_wheel

        assert set(libraries.__all__) <= set(dir(libraries))
        assert not hasattr(libraries, "unknown_export")
    """)


def test_explicit_binding_imports_preserve_exported_objects(tmp_path):
    _check(tmp_path, """
        from operon import libraries

        assert 'operon.libraries.binding' not in sys.modules
        from operon.libraries import BindingError, OperatorBinding
        from operon.libraries import binding
        from operon.libraries import *

        assert libraries.binding is binding
        for name in ('BindingError', 'OperatorBinding', 'backfill_graph', 'ensure_bindings_present',
                     'ensure_bindings_valid', 'installed_versions', 'load_bindings',
                     'resolve_operator_binding', 'validate_graph_bindings'):
            assert name in libraries.__all__
            assert globals()[name] is getattr(libraries, name) is getattr(binding, name)
        assert not hasattr(libraries, "Graph")
    """, standalone=False)
