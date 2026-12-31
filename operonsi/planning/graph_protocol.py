"""Graph protocol ``operonsi.graph/1``: envelope, canonical form and digest.

The protocol is specified in ``docs/design/protocols/GRAPH-v1.md`` and
``docs/design/protocols/graph-v1.schema.json``.  Internally :class:`Graph`
keeps ``schema_version`` 2 or 3; both map onto the same protocol format.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from operonsi.libraries.binding import backfill_graph, ensure_bindings_present, ensure_bindings_valid
from operonsi.planning.graph_models import Graph

FORMAT = "operonsi.graph/1"
SUPPORTED_SCHEMA_VERSIONS = (2, 3)
_DIGEST_EXCLUDED = frozenset({"position", "title", "memory", "runtime"})
_ENVELOPE_KEYS = frozenset({"format", "graph", "graph_sha256"})


class GraphProtocolError(ValueError):
    """A graph document violates the protocol, bindings or digest contract."""

    status_code = 422

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.details = details


def _semantic(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _semantic(item)
            for key, item in value.items()
            if key not in _DIGEST_EXCLUDED and not str(key).startswith("x-")
        }
    if isinstance(value, list):
        return [_semantic(item) for item in value]
    return value


def strip_extensions(value: Any) -> Any:
    """Drop ``x-`` extension keys; they never take part in the digest."""
    if isinstance(value, Mapping):
        return {key: strip_extensions(item) for key, item in value.items() if not str(key).startswith("x-")}
    if isinstance(value, list):
        return [strip_extensions(item) for item in value]
    return value


def canonical_json(value: Any) -> str:
    """Canonical JSON: UTF-8 text, sorted keys, no whitespace, no NaN."""
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def semantic_graph(graph: Graph) -> dict[str, Any]:
    """Digest domain: every semantic field except presentation/runtime data.

    ``schema_version`` is normalised to 3 so a migrated v2 graph and an
    equivalent v3 graph share one digest.
    """
    payload = graph.model_dump(mode="json", exclude_none=True)
    payload["schema_version"] = 3
    return _semantic(payload)


def graph_sha256(graph: Graph) -> str:
    payload = {"format": FORMAT, "graph": semantic_graph(graph)}
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def protocol_document(graph: Graph, *, include_digest: bool = True) -> dict[str, Any]:
    """Wrap a graph in the portable ``.wg.json`` envelope."""
    document: dict[str, Any] = {
        "format": FORMAT,
        "graph": graph.model_dump(mode="json", exclude_none=True),
    }
    if include_digest:
        document["graph_sha256"] = graph_sha256(graph)
    return document


def protocol_document_json(graph: Graph, *, include_digest: bool = True) -> str:
    return canonical_json(protocol_document(graph, include_digest=include_digest))


def _schema_error(error: ValidationError) -> GraphProtocolError:
    details = [
        {"loc": list(item.get("loc", ())), "msg": item.get("msg", ""), "type": item.get("type", "")}
        for item in error.errors()[:20]
    ]
    return GraphProtocolError("graph_schema_invalid", "graph document does not match the schema", errors=details)


def validate_graph_document(
    document: Mapping[str, Any] | Graph | str | Path,
    *,
    installed: Any = None,
    allow_version_mismatch: bool = False,
    require_digest: bool = False,
    require_bindings: bool = False,
) -> Graph:
    """Parse and validate a protocol document, returning the internal graph.

    Accepts the envelope ``{format, graph, graph_sha256}`` or a bare graph
    object for backwards compatibility with older ``.wg.json`` files.
    """
    if isinstance(document, Graph):
        graph = document
        if require_bindings:
            ensure_bindings_present(graph)
        return graph
    if isinstance(document, (str, Path)):
        try:
            document = json.loads(Path(document).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise GraphProtocolError("graph_schema_invalid", f"cannot read graph document: {error}") from error
    if not isinstance(document, Mapping):
        raise GraphProtocolError("graph_schema_invalid", "graph document must be a JSON object")

    declared_format = document.get("format")
    if declared_format is not None and declared_format != FORMAT:
        raise GraphProtocolError(
            "graph_format_unsupported",
            f"unsupported graph format {declared_format!r}; expected {FORMAT}",
            format=declared_format,
            supported=[FORMAT],
        )
    has_envelope = "graph" in document
    if has_envelope:
        unknown = {str(key) for key in document if key not in _ENVELOPE_KEYS and not str(key).startswith("x-")}
        if unknown:
            raise GraphProtocolError(
                "graph_schema_invalid",
                "envelope carries unknown keys",
                keys=sorted(unknown),
            )
        payload = document.get("graph")
        if not isinstance(payload, Mapping):
            raise GraphProtocolError("graph_schema_invalid", "envelope field 'graph' must be an object")
    else:
        if declared_format == FORMAT:
            raise GraphProtocolError("graph_schema_invalid", "envelope field 'graph' is missing")
        payload = document

    payload = strip_extensions(payload)
    if not isinstance(payload, Mapping):
        raise GraphProtocolError("graph_schema_invalid", "graph must be an object")
    version = payload.get("schema_version", 2)
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise GraphProtocolError(
            "graph_format_unsupported",
            f"unsupported graph schema_version {version!r}; supported {list(SUPPORTED_SCHEMA_VERSIONS)}",
            schema_version=version,
            supported=list(SUPPORTED_SCHEMA_VERSIONS),
        )
    try:
        graph = Graph.model_validate(dict(payload))
    except ValidationError as error:
        raise _schema_error(error) from error

    # v3 is the binding-bearing revision: operator nodes written as v3 must be
    # fully bound.  v2 documents remain readable without bindings; callers that
    # need them use backfill_graph()/upgrade_document() first.
    if version >= 3:
        try:
            ensure_bindings_present(graph)
        except ValueError as error:
            raise GraphProtocolError(
                getattr(error, "code", "graph_binding_required"),
                str(error),
                **getattr(error, "details", {}),
            ) from error

    declared_digest = document.get("graph_sha256")
    if declared_digest is not None:
        actual = graph_sha256(graph)
        if declared_digest != actual:
            raise GraphProtocolError(
                "graph_digest_mismatch",
                "graph_sha256 does not match the canonical graph content",
                expected=actual,
                declared=declared_digest,
            )
    elif require_digest:
        raise GraphProtocolError("graph_digest_mismatch", "graph_sha256 is required for this document")

    if require_bindings:
        try:
            ensure_bindings_present(graph)
            ensure_bindings_valid(
                graph,
                installed=installed,
                allow_version_mismatch=allow_version_mismatch,
            )
        except ValueError as error:
            code = getattr(error, "code", "graph_binding_required")
            raise GraphProtocolError(code, str(error), **getattr(error, "details", {})) from error
    return graph


def upgrade_document(document: Mapping[str, Any] | Graph) -> dict[str, Any]:
    """Backfill bindings and return a v3 protocol envelope.

    Unresolvable or ambiguous operators are an error: a v3 document must not
    contain ``kind="operator"`` nodes without ``library``/``library_version``.
    """
    graph = validate_graph_document(document)
    if getattr(graph, "schema_version", 0) >= 3:
        return protocol_document(graph)
    graph, _backfilled, unresolved = backfill_graph(graph)
    if unresolved:
        raise GraphProtocolError(
            "graph_binding_required",
            "operator nodes need library and library_version before upgrade",
            nodes=list(unresolved),
        )
    ensure_bindings_present(graph)
    upgraded = graph.model_copy(update={"schema_version": 3})
    return protocol_document(upgraded)


def graph_digest(graph: Graph) -> str:
    """Alias kept for callers that prefer the shorter name."""
    return graph_sha256(graph)
