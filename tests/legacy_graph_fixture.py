"""Synthetic graph/1 records for read-only history tests."""

import hashlib
import json
from pathlib import Path

from operonsi.assets.canonical import canonical_bytes
from operonsi.graphs.store import validate_graph_document


def seed_graph(data, document, *, created_by="", created_at="2026-01-01T00:00:00Z", revision=None):
    record = validate_graph_document(document)
    directory = Path(data) / "graphs" / record["graph_id"]
    directory.mkdir(parents=True, exist_ok=True)
    if revision is None:
        revision = 1 + max((int(p.stem) for p in directory.glob("*.json")), default=0)
    record.update(revision=revision, created_by=created_by, created_at=created_at)
    record["graph_sha256"] = hashlib.sha256(canonical_bytes(record)).hexdigest()
    path = directory / f"{revision}.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2, sort_keys=True, ensure_ascii=False)
        stream.write("\n")
    return {"path": str(path), "document": record, "graph_id": record["graph_id"],
            "revision": revision, "graph_sha256": record["graph_sha256"]}
