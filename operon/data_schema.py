"""Data-directory schema marker (model 1.1 rule 5).

A root refuses to open a ``<data>`` directory whose marker names a schema it
does not know.  Absent markers are created on first use.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .version import DATA_SCHEMA, build_int

SCHEMA_ID = DATA_SCHEMA


class DataSchemaError(Exception):
    code = "data_schema_unsupported"

    def __init__(self, found):
        self.found = found
        super().__init__(
            "data directory schema %r is not supported (expected %r)"
            % (found, SCHEMA_ID)
        )


def marker_path(data) -> Path:
    return Path(data) / "root" / "root.json"


def read_marker(data):
    path = marker_path(data)
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DataSchemaError("unreadable") from error
    if not isinstance(document, dict):
        raise DataSchemaError("unreadable")
    return document


def ensure_data_schema(data, *, build=None) -> dict:
    """Return the marker, creating or upgrading it; refuse unknown schemas."""
    path = marker_path(data)
    document = read_marker(data)
    if document is not None:
        schema = document.get("schema")
        if schema != SCHEMA_ID:
            raise DataSchemaError(schema)
        number = int(build if build is not None else build_int())
        if document.get("build") != number:
            document["build"] = number
            path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return document
    number = int(build if build is not None else build_int())
    document = {
        "schema": SCHEMA_ID,
        "build": number,
        "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return document
