"""Declarative module pages (``ui/1``): discovery, validation and filtering.

A module page is a document shipped next to a module manifest.  The renderer is
part of the root UI; this module is the only place that decides whether a
document is valid, which commands it references and whether an actor may see
the page.  Invalid documents never disable the module's commands (model
§9.3 rule 4); they are reported with the first error and the page is hidden.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from .authorization import role_allows
from .command_catalog import Catalog, load_catalog

UI_SCHEMA = "ui/1"
PAGES_SCHEMA = "ui-pages/1"

#: Panel kinds the generic renderer implements (model §9.3).
PANEL_KINDS = frozenset(
    {
        "table",
        "form",
        "key-value",
        "timeline",
        "log",
        "code",
        "image",
        "status",
        "actions",
    }
)

#: Panels whose ``source`` must be a catalog command and that may poll.
_SOURCE_KINDS = frozenset(
    {"table", "form", "key-value", "timeline", "log", "code", "status", "actions"}
)

_PAGE_ID = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
_TEMPLATE = re.compile(r"\{\{(?P<scope>row|page)\.(?P<field>[A-Za-z_][A-Za-z0-9_]*)\}\}")


class PageError(ValueError):
    """A ``ui/1`` document or a module manifest page reference is invalid."""

    def __init__(self, code: str, message: str, field: str = "", detail: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.detail = detail

    def as_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        if self.detail is not None:
            body["detail"] = self.detail
        return body


def _require(
    condition: bool,
    code: str,
    message: str,
    field: str = "",
    detail: Any = None,
) -> None:
    if not condition:
        raise PageError(code, message, field, detail)


def _string(value: object, where: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        "ui_page_invalid",
        f"{where} must be a non-empty string",
        where,
    )
    return value.strip()


def _command(catalog: Catalog, command_id: object, where: str) -> Any:
    _require(
        isinstance(command_id, str) and bool(command_id),
        "ui_panel_invalid",
        f"{where}.command must be a command id",
        where,
    )
    spec = catalog.by_id(command_id)
    _require(
        spec is not None,
        "ui_command_unknown",
        f"{where}: unknown command {command_id!r}",
        where,
        {"command": command_id},
    )
    return spec


def _check_templates(value: object, where: str) -> None:
    if isinstance(value, str):
        if "{{" not in value:
            return
        stripped = _TEMPLATE.sub("", value)
        _require(
            "{{" not in stripped and "}}" not in stripped,
            "ui_panel_invalid",
            f"{where}: template must use {{{{row.field}}}} or {{{{page.field}}}}",
            where,
        )
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _check_templates(item, f"{where}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _check_templates(item, f"{where}.{key}")


def _panel(catalog: Catalog, kind: str, panel: Mapping[str, Any], where: str) -> dict[str, Any]:
    _require(
        kind in PANEL_KINDS,
        "ui_panel_invalid",
        f"{where}: unsupported panel kind {kind!r}",
        f"{where}.kind",
        {"allowed": sorted(PANEL_KINDS)},
    )
    _require(isinstance(panel, Mapping), "ui_panel_invalid", f"{where} must be an object", where)

    canonical: dict[str, Any] = {"kind": kind}
    source = panel.get("source")
    if kind in _SOURCE_KINDS or source is not None:
        _require(
            isinstance(source, Mapping),
            "ui_panel_invalid",
            f"{where}.source must be an object",
            f"{where}.source",
        )
        command_id = source.get("command")
        spec = _command(catalog, command_id, f"{where}.source")
        canonical["source"] = {"command": spec.id}
        refresh = source.get("refresh_seconds")
        if refresh is not None:
            _require(
                isinstance(refresh, int) and not isinstance(refresh, bool) and 1 <= refresh <= 3600,
                "ui_panel_invalid",
                f"{where}.source.refresh_seconds must be an integer in 1..3600",
                f"{where}.source.refresh_seconds",
            )
            _require(
                spec.kind == "query",
                "ui_refresh_not_query",
                f"{where}: only query commands may poll ({spec.id} is {spec.kind})",
                f"{where}.source.refresh_seconds",
                {"command": spec.id, "kind": spec.kind},
            )
            canonical["source"]["refresh_seconds"] = refresh

    if kind == "table":
        columns = panel.get("columns", [])
        _require(isinstance(columns, list), "ui_panel_invalid", f"{where}.columns must be a list", f"{where}.columns")
        canonical["columns"] = []
        for index, raw in enumerate(columns):
            _require(
                isinstance(raw, Mapping) and isinstance(raw.get("field"), str) and bool(raw.get("field")),
                "ui_panel_invalid",
                f"{where}.columns[{index}] needs a field",
                f"{where}.columns[{index}]",
            )
            canonical["columns"].append(
                {
                    "field": raw["field"],
                    "label": str(raw.get("label") or raw["field"]),
                }
            )

    actions = panel.get("actions", [])
    _require(isinstance(actions, list), "ui_panel_invalid", f"{where}.actions must be a list", f"{where}.actions")
    canonical["actions"] = []
    for index, raw in enumerate(actions):
        action_where = f"{where}.actions[{index}]"
        _require(
            isinstance(raw, Mapping) and isinstance(raw.get("label"), str) and bool(raw.get("label")),
            "ui_panel_invalid",
            f"{action_where} needs a label",
            action_where,
        )
        spec = _command(catalog, raw.get("command"), action_where)
        args = raw.get("args", {})
        _require(
            isinstance(args, Mapping),
            "ui_panel_invalid",
            f"{action_where}.args must be an object",
            f"{action_where}.args",
        )
        _check_templates(args, f"{action_where}.args")
        confirm = raw.get("confirm")
        if confirm is not None:
            _require(
                isinstance(confirm, str) and bool(confirm.strip()),
                "ui_panel_invalid",
                f"{action_where}.confirm must be a non-empty string",
                f"{action_where}.confirm",
            )
        canonical["actions"].append(
            {
                "command": spec.id,
                "label": raw["label"].strip(),
                "args": dict(args),
                "confirm": confirm.strip() if isinstance(confirm, str) else None,
                "ticket": spec.ticket,
            }
        )

    for key in ("text", "path", "url", "value", "label", "detail", "height", "width"):
        if key in panel:
            canonical[key] = panel[key]
    return canonical


def validate_page(document: object, catalog: Catalog) -> dict[str, Any]:
    """Validate one ``ui/1`` document and return its canonical form."""
    _require(isinstance(document, Mapping), "ui_schema_invalid", "ui document must be an object")
    document = dict(document)
    _require(
        document.get("schema") == UI_SCHEMA,
        "ui_schema_invalid",
        f"schema must be {UI_SCHEMA!r}",
        "schema",
    )
    raw_page = document.get("page")
    _require(isinstance(raw_page, Mapping), "ui_page_invalid", "page must be an object", "page")
    page = dict(raw_page)
    page_id = page.get("id")
    _require(
        isinstance(page_id, str) and bool(_PAGE_ID.fullmatch(page_id)),
        "ui_page_invalid",
        "page.id must match [a-z][a-z0-9-]{0,31}",
        "page.id",
    )
    title = _string(page.get("title"), "page.title")
    order = page.get("order", 0)
    _require(
        isinstance(order, int) and not isinstance(order, bool),
        "ui_page_invalid",
        "page.order must be an integer",
        "page.order",
    )
    layout = page.get("layout", [])
    _require(isinstance(layout, list), "ui_page_invalid", "page.layout must be a list", "page.layout")
    panels = page.get("panels")
    _require(isinstance(panels, Mapping) and panels, "ui_page_invalid", "page.panels must be a non-empty object", "page.panels")

    canonical_panels: dict[str, Any] = {}
    for panel_id, panel in panels.items():
        _require(
            isinstance(panel_id, str) and bool(panel_id),
            "ui_panel_invalid",
            "panel id must be a non-empty string",
            "page.panels",
        )
        _require(
            isinstance(panel, Mapping) and isinstance(panel.get("kind"), str),
            "ui_panel_invalid",
            f"page.panels.{panel_id}.kind is required",
            f"page.panels.{panel_id}",
        )
        canonical_panels[panel_id] = _panel(
            catalog, panel["kind"], panel, f"page.panels.{panel_id}"
        )

    canonical_layout: list[dict[str, Any]] = []
    for index, raw in enumerate(layout):
        _require(
            isinstance(raw, Mapping) and isinstance(raw.get("panel"), str),
            "ui_page_invalid",
            f"page.layout[{index}] needs a panel id",
            f"page.layout[{index}]",
        )
        _require(
            raw["panel"] in canonical_panels,
            "ui_page_invalid",
            f"page.layout[{index}] references unknown panel {raw['panel']!r}",
            f"page.layout[{index}]",
        )
        span = raw.get("span", 12)
        _require(
            isinstance(span, int) and not isinstance(span, bool) and 1 <= span <= 12,
            "ui_page_invalid",
            f"page.layout[{index}].span must be 1..12",
            f"page.layout[{index}]",
        )
        canonical_layout.append({"panel": raw["panel"], "span": span})
    if not canonical_layout:
        canonical_layout = [{"panel": panel_id, "span": 12} for panel_id in canonical_panels]

    return {
        "schema": UI_SCHEMA,
        "page": {
            "id": page_id,
            "title": title,
            "order": order,
            "layout": canonical_layout,
            "panels": canonical_panels,
        },
    }


def _manifest_files(bases: Iterable[Path]) -> Iterable[tuple[str, str, Path]]:
    from .module_cli import _iter_manifest_files

    for base in bases:
        yield from _iter_manifest_files(base)


def load_module_pages(data_root: str | Path, *, actor_role: str | None = None) -> dict[str, Any]:
    """Return validated module pages, hiding pages the actor cannot invoke."""
    from .module_cli import _manifest_bases

    catalog = load_catalog()
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for module, version, manifest_path in _manifest_files(_manifest_bases(data_root)):
        if (module, version) in seen:
            continue
        seen.add((module, version))
        row: dict[str, Any] = {
            "module": module,
            "version": version,
            "manifest": str(manifest_path),
            "page": None,
        }
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            row["error"] = PageError(
                "ui_manifest_unreadable", f"cannot read manifest: {error}"
            ).as_dict()
            rows.append(row)
            continue
        ui_ref = manifest.get("ui") if isinstance(manifest, Mapping) else None
        if ui_ref is None:
            rows.append(row)
            continue
        if not isinstance(ui_ref, str) or not ui_ref.strip():
            row["error"] = PageError(
                "ui_manifest_invalid", "manifest ui must be a relative file name", "ui"
            ).as_dict()
            rows.append(row)
            continue
        version_dir = manifest_path.parent.resolve()
        target = (version_dir / ui_ref).resolve()
        try:
            target.relative_to(version_dir)
        except ValueError:
            row["error"] = PageError(
                "ui_manifest_invalid", "module ui must stay inside the module directory", "ui"
            ).as_dict()
            rows.append(row)
            continue
        if not target.is_file():
            row["error"] = PageError(
                "ui_page_missing", f"ui document not found: {ui_ref}", "ui"
            ).as_dict()
            rows.append(row)
            continue
        try:
            document = json.loads(target.read_text(encoding="utf-8"))
            page = validate_page(document, catalog)
        except PageError as error:
            row["error"] = error.as_dict()
            rows.append(row)
            continue
        except (OSError, ValueError) as error:
            row["error"] = PageError("ui_page_unreadable", f"cannot read ui document: {error}").as_dict()
            rows.append(row)
            continue
        referenced = _referenced_commands(page)
        roles: set[str] = set()
        for command_id in referenced:
            spec = catalog.by_id(command_id)
            if spec is not None:
                roles.update(spec.roles)
        if actor_role is not None and not role_allows({"role": actor_role}, roles):
            continue
        row["page"] = page
        row["commands"] = sorted(referenced)
        rows.append(row)

    rows.sort(
        key=lambda item: (
            (item.get("page") or {}).get("page", {}).get("order", 1000),
            item["module"],
        )
    )
    return {"schema": PAGES_SCHEMA, "pages": rows, "count": len(rows)}


def _referenced_commands(page: Mapping[str, Any]) -> set[str]:
    found: set[str] = set()
    for panel in page.get("page", {}).get("panels", {}).values():
        source = panel.get("source")
        if isinstance(source, Mapping) and isinstance(source.get("command"), str):
            found.add(source["command"])
        for action in panel.get("actions", ()):
            if isinstance(action, Mapping) and isinstance(action.get("command"), str):
                found.add(action["command"])
    return found
