"""Imports required in later steps are checked under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import sys

import pytest

from operonsi import analysis
from operonsi.capsules import interpreter
from operonsi.graphs.bindings import operator_ref
from runtime_assets import archive, declare
from test_frozen_wheel_contents import _package, _validate
from test_frozen_wheel_environments import _ACCOUNT, _declarations, _environment_failure, _provision, _rate_capsule


@pytest.mark.parametrize("code", [
    "def calculate():\n    import missing_provider",
    "async def calculate():\n    from missing_provider import process",
    "class Wrapper:\n    def calculate(self):\n        import missing_provider",
    "def calculate():\n    import importlib as loader\n    return loader.import_module('missing_provider')",
    "def calculate():\n    from importlib import import_module as load\n    return load('missing_provider')",
    "def calculate():\n    return __import__('missing_provider')",
    "def calculate():\n    try:\n        import missing_provider\n    except ValueError:\n        pass",
    "def calculate():\n    if True:\n        import missing_provider",
    "def calculate():\n    from .absent import value",
    "def calculate():\n    from . import missing_provider",
    "def calculate():\n    from . import provided, missing_provider\nprovided = 1",
    "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    pass\nelse:\n    import missing_provider",
    "try:\n    import missing_provider\nexcept ImportError:\n    raise",
    "try:\n    def calculate():\n        import missing_provider\nexcept ImportError:\n    pass",
    "def calculate():\n    try:\n        pass\n    except ImportError:\n        import missing_provider",
    "def calculate():\n    try:\n        pass\n    finally:\n        import missing_provider",
])
def test_wheel_must_supply_required_function_imports(tmp_path, code):
    asset = _package(tmp_path, modules={"ledger_rates/__init__.py": code.encode()})
    with pytest.raises(ValueError, match="missing import"):
        _validate(tmp_path, [asset])


@pytest.mark.parametrize("code", [
    "def run(inputs, params):\n    import {missing}",
    "from importlib import import_module as load\ndef run(inputs, params):\n    load('{missing}')",
    "def run(inputs, params):\n    __import__('{missing}')",
])
def test_operator_must_have_required_platform_module_at_preflight(tmp_path, code):
    missing = "fcntl" if sys.platform == "win32" else "winreg"
    with pytest.raises(ValueError, match=missing):
        _validate(tmp_path, [], code.format(missing=missing))


def test_local_module_and_optional_platform_imports_stay_in_the_wheel(tmp_path):
    missing = "fcntl" if sys.platform == "win32" else "winreg"
    code = ("if False:\n    import inactive_dependency\n"
            "def calculate():\n    from .local import value\n"
            f"    try:\n        import {missing}\n    except (ImportError, OSError):\n        return value")
    asset = _package(tmp_path, modules={"ledger_rates/__init__.py": code.encode(),
                                        "ledger_rates/local.py": b"value=1"})
    _validate(tmp_path, [asset])


@pytest.mark.parametrize("guard", [
    "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import for_type_hints",
    "import typing as t\nif t.TYPE_CHECKING:\n    import for_type_hints",
    "import sys\nif sys.platform == 'win32':\n    import winreg\nelse:\n    import fcntl",
    "import os\nif os.name != 'nt':\n    import fcntl\nelse:\n    import winreg",
])
def test_platform_and_type_only_imports_use_the_active_branch(tmp_path, guard):
    asset = _package(tmp_path, modules={"ledger_rates/__init__.py": guard.encode()})
    _validate(tmp_path, [asset])


def test_relative_package_member_may_be_a_defined_name_or_a_child_module(tmp_path):
    asset = _package(tmp_path, modules={
        "ledger_rates/__init__.py": b"FACTOR = 3\n",
        "ledger_rates/rate.py": b"def cost(x):\n    from . import FACTOR, price\n    return FACTOR*price.rate*x",
        "ledger_rates/price.py": b"rate = 1"})
    _validate(tmp_path, [asset])


def test_named_wheel_imports_resolve_aliases_and_children_without_running_initializers(tmp_path):
    asset = _package(tmp_path, modules={
        "ledger_rates/__init__.py": (b"from .rates import factor as multiplier\n"
                                     b"raise RuntimeError('preflight must not run wheel source')\n"),
        "ledger_rates/rates.py": b"factor, label = 3, 'USD'\n",
        "ledger_rates/client.py": b"from .rates import label\nfrom ledger_rates import multiplier\n",
    })
    _validate(tmp_path, [asset], "from ledger_rates import multiplier as f, client")
    with pytest.raises(ValueError, match=r"ledger_rates\.factor"):
        _validate(tmp_path, [asset], "from ledger_rates import factor")


@pytest.mark.parametrize("mode", ["missing", "indirect", "supplied", "operator_submodule", "wheel_submodule",
                                  "operator_member", "wheel_member", "loader_submodule", "supplied_submodule",
                                  "operator_dependency_member", "indirect_member", "relative_member"])
def test_second_environment_imports_before_first_execution(tmp_path, monkeypatch, record_property, mode):
    base = tmp_path / "wheels"
    base.mkdir()
    catalog, files = _declarations("adjust")
    wheel = _package(base, project="rate_math", short=True, modules={
        "rate_math.py": (b"__version__ = '1.0.0'\n"
                         b"def apply(x):\n    from price_scale import multiply\n    return multiply(x)\n")})
    first, second = catalog
    meta, _ = catalog[second]
    if mode.startswith("operator_") or mode == "loader_submodule":
        statement = {"operator_submodule": "import xml.etree.absent",
                     "operator_member": "from math import absent",
                     "operator_dependency_member": "from rate_math import absent as function",
                     "loader_submodule": "from importlib import import_module as load\nload('xml.etree.absent')"}[mode]
        catalog[second] = meta, statement + "\n" + catalog[second][1]
    meta["assets"] = [wheel]
    meta["environment"] = [wheel["id"]]
    del files["rate_v2"]
    if mode != "missing":
        statement = {"indirect": "import missing_scale", "wheel_submodule": "import xml.etree.absent",
                     "wheel_member": "from xml.etree import absent",
                     "indirect_member": "from rate_math import absent",
                     "relative_member": "from .scale import absent",
                     "supplied_submodule": "from xml.etree import ElementTree as ET"}.get(mode, "pass")
        code = f"def multiply(x):\n    {statement}\n    return 3*x".encode()
        modules = ({"price_scale/__init__.py": code, "price_scale/scale.py": b"factor = 3"}
                   if mode == "relative_member" else {"price_scale.py": code})
        addon = _package(base, project="price_scale", modules=modules)
        meta["assets"].append(addon)
        meta["environment"].append(addon["id"])
    for item in meta["assets"]:
        files[item["id"]] = (item["mount"], (base / item["mount"]).read_bytes())
    runtime = archive("3.12")
    files["cpython"] = ("cpython.zip", runtime)
    for key, (spec, source) in catalog.items():
        declare(spec, "cpython", "3.12", runtime)
        assert key not in interpreter._APPROVED
        monkeypatch.setitem(interpreter._APPROVED, key, (interpreter._digest(spec), sha256(source.encode()).hexdigest()))
    g = dict(graph_id="prices", inputs={"value": {"type": "text"}},
             nodes=[dict(id="read", operator=operator_ref(first), params={}, inputs={"raw": "input.value"}),
                    dict(id="adjust", operator=operator_ref(second), params={}, inputs={"form": "read.form"})],
             outputs={})
    ws = analysis.Workspace(tmp_path / "workspace", _ACCOUNT)
    valid = mode in ("supplied", "supplied_submodule")
    cap = _rate_capsule(ws, g, catalog, files, monkeypatch, invalid=not valid)
    _provision(ws, catalog, files)
    before = (ws.capsules / cap / "plan.json").read_bytes()
    calls = []
    run = interpreter._run

    def count(env, pair, inputs, params):
        calls.append(pair[0]["operator_id"])
        return run(env, pair, inputs, params)

    monkeypatch.setattr(interpreter, "_run", count)
    if valid:
        record = ws.run(cap, retain_forms=True)
    else:
        with pytest.raises(analysis.AnalysisError) as exc:
            ws.run(cap)
        assert exc.value.code == "invalid_plan" and not (exc.value.details or {}).get("run_id")
        record = _environment_failure(ws, cap, monkeypatch)
    record_property("wheel_imports", json.dumps(dict(mode=mode, calls=calls, record=record, acceptance=False,
                    plan_sha256=sha256(before).hexdigest(), assets={k: sha256(v).hexdigest() for k, (_, v) in files.items()})))
    if valid:
        assert record["status"] == "succeeded" and calls == ["acquire", "adjust"]
        assert record["steps"][1]["outputs"]["form"]["data"] == [[18]]
    else:
        expected = "missing import" if mode in ("missing", "indirect") else "absent"
        assert record["error"]["code"] == "environment_failed" and expected in record["error"]["message"]
        assert not calls and record["steps"] == [] and "result" not in record
    assert not list((ws.base / "cache").iterdir()) and not list(ws.base.parent.glob(".rt-*"))
    assert (ws.capsules / cap / "plan.json").read_bytes() == before
