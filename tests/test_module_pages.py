"""Declarative module pages: ``ui/1`` validation, discovery and role filtering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operon.command_catalog import load_catalog
from src.web.v0.commands import argv_for
from operon.module_pages import (
    PAGES_SCHEMA,
    PageError,
    load_module_pages,
    validate_page,
)

MANIFESTS = Path(__file__).resolve().parents[1] / "operon" / "module_manifests"


def _graph_page():
    return json.loads((MANIFESTS / "graph" / "1" / "ui.json").read_text(encoding="utf-8"))


def test_shipped_pages_validate():
    catalog = load_catalog()
    for name in ("graph", "capsule", "slot-installer", "library-installer"):
        raw = json.loads((MANIFESTS / name / "1" / "ui.json").read_text(encoding="utf-8"))
        page = validate_page(raw, catalog)
        assert page["schema"] == "ui/1"
        assert page["page"]["id"]
        assert page["page"]["layout"]


def test_unknown_command_is_rejected():
    catalog = load_catalog()
    document = _graph_page()
    document["page"]["panels"]["list"]["source"]["command"] = "graph.nope"
    with pytest.raises(PageError) as error:
        validate_page(document, catalog)
    assert error.value.code == "ui_command_unknown"
    assert error.value.detail == {"command": "graph.nope"}


def test_refresh_only_on_query_commands():
    catalog = load_catalog()
    document = _graph_page()
    document["page"]["panels"]["list"] = {
        "kind": "table",
        "source": {"command": "graph.save", "refresh_seconds": 5},
        "columns": [{"field": "graph_id"}],
    }
    with pytest.raises(PageError) as error:
        validate_page(document, catalog)
    assert error.value.code == "ui_refresh_not_query"


def test_unknown_panel_kind_and_bad_layout():
    catalog = load_catalog()
    document = _graph_page()
    document["page"]["panels"]["list"]["kind"] = "chart"
    with pytest.raises(PageError) as error:
        validate_page(document, catalog)
    assert error.value.code == "ui_panel_invalid"

    document = _graph_page()
    document["page"]["layout"] = [{"panel": "missing", "span": 12}]
    with pytest.raises(PageError) as error:
        validate_page(document, catalog)
    assert error.value.code == "ui_page_invalid"


def test_action_template_and_schema():
    catalog = load_catalog()
    document = _graph_page()
    document["page"]["panels"]["list"]["actions"][0]["args"]["graph_id"] = "{{row.id"
    with pytest.raises(PageError) as error:
        validate_page(document, catalog)
    assert error.value.code == "ui_panel_invalid"

    document = _graph_page()
    document["page"]["panels"]["list"]["actions"][0]["args"]["graph_id"] = "{{page.id}}"
    page = validate_page(document, catalog)
    action = page["page"]["panels"]["list"]["actions"][0]
    assert action["command"] == "graph.delete"
    assert action["ticket"] == load_catalog().by_id("graph.delete").ticket


def _write_runtime_module(data_root: Path, *, command: str, roles_page=True):
    directory = data_root / "modules" / "clock" / "1"
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "operon.module/1",
        "id": "clock",
        "version": "1",
        "protocol": 1,
        "summary": "Clock module.",
        "commands": [
            {
                "name": "now",
                "summary": "Show the time.",
                "kind": "clock-now",
                "args": [],
                "file_flag": None,
                "file_required": False,
            }
        ],
        "ui": "ui.json",
    }
    (directory / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    page = {
        "schema": "ui/1",
        "page": {
            "id": "clock",
            "title": "Clock",
            "layout": [{"panel": "main", "span": 12}],
            "panels": {
                "main": {
                    "kind": "key-value",
                    "source": {"command": command, "refresh_seconds": 5},
                }
            },
        },
    }
    if not roles_page:
        page["page"]["panels"]["main"]["actions"] = [
            {
                "command": "account.create",
                "label": "Create",
                "args": {"name": "x"},
            }
        ]
    (directory / "ui.json").write_text(json.dumps(page), encoding="utf-8")


def test_discovery_and_role_filtering(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    _write_runtime_module(data, command="account.list")
    document = load_module_pages(data, actor_role="owner")
    assert document["schema"] == PAGES_SCHEMA
    clock = next(item for item in document["pages"] if item["module"] == "clock")
    assert clock["page"]["page"]["title"] == "Clock"
    assert clock["commands"] == ["account.list"]

    hidden = load_module_pages(data, actor_role="viewer")
    assert all(item["module"] != "clock" for item in hidden["pages"])

    # Every shipped core page is discovered and valid alongside the runtime one.
    shipped = [item for item in document["pages"] if item["page"] and not item.get("error")]
    titles = {(item["page"]["page"]["title"]) for item in shipped}
    assert {"Graphs", "Capsules", "Slots", "Libraries"} <= titles


def test_invalid_runtime_page_reports_first_error_without_hiding_module(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    _write_runtime_module(data, command="account.list")
    page_path = data / "modules" / "clock" / "1" / "ui.json"
    page_path.write_text('{"schema":"ui/1","page":{"id":"clock","title":"Clock",'
                         '"panels":{"main":{"kind":"table","source":{"command":"nope"}}}}}',
                         encoding="utf-8")
    document = load_module_pages(data, actor_role="owner")
    clock = next(item for item in document["pages"] if item["module"] == "clock")
    assert clock["page"] is None
    assert clock["error"]["code"] == "ui_command_unknown"

def _sample_action_arg(spec_arg, field):
    """Return a type-valid sample for one action-template value."""
    kind = getattr(spec_arg, "type", "string") or "string"
    if kind == "boolean":
        return True
    if kind == "integer":
        return 1
    if kind == "number":
        return 1
    choices = getattr(spec_arg, "enum", None) or []
    if choices:
        return choices[0]
    return "sample"


def _fill_action_template(value, spec_arg):
    import re
    return re.sub(r"\{\{row\.[A-Za-z0-9_]+\}\}", lambda _match: _sample_action_arg(spec_arg, _match.group(0)), value)


def test_builtin_ui_action_args_pass_command_argument_validator(tmp_path):
    """Every shipped ui/1 action must address its command with valid argument names.

    ``validate_page`` checks commands and template syntax; this test also runs
    each action through the same argument bridge used by /api/execute so a
    rename in a manifest (for example capsule_id -> id) cannot slip through.
    """
    catalog = load_catalog()
    document = load_module_pages(tmp_path)
    checked = []
    for item in document["pages"]:
        page = (item.get("page") or {}).get("page")
        if not page:
            continue
        for panel in page["panels"].values():
            for action in panel.get("actions", []):
                spec = catalog.by_id(action["command"])
                assert spec is not None, action
                args = {}
                for name, template in action["args"].items():
                    spec_arg = next((candidate for candidate in spec.args if candidate.name == name), None)
                    if spec_arg is None:
                        # Keep the invalid name so argv_for reports it as unknown.
                        args[name] = template
                        continue
                    value = template
                    if isinstance(value, str):
                        value = _fill_action_template(value, spec_arg)
                    args[name] = value
                argv = argv_for(spec, args)
                assert argv, action
                checked.append(action["command"])
    assert {"graph.delete", "capsule.verify", "slot-installer.uninstall", "library-installer.uninstall"} <= set(checked)
    capsule = next(action for action in _iter_actions(document) if action["command"] == "capsule.verify")
    assert set(capsule["args"]) == {"id"}, capsule["args"]


def _iter_actions(document):
    for item in document["pages"]:
        page = (item.get("page") or {}).get("page")
        if not page:
            continue
        for panel in page["panels"].values():
            yield from panel.get("actions", [])
