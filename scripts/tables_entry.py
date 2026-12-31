"""Local maintenance of the current release's tables (docs/protocol/operator-library.md)."""

import json
import os
from pathlib import Path
import runpy
import sys


def _unique(pairs):
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError("duplicate installation field")
    return document


def _file(path: Path) -> Path:
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError("expected an installed file")
    return path


def _record(path: Path) -> dict:
    record = json.loads(_file(path).read_bytes(), object_pairs_hook=_unique)
    if (not isinstance(record, dict) or record.get("schema") != "installation/1"
            or record.get("product") != "operonsi" or type(record.get("build")) is not int
            or record["build"] < 0):
        raise ValueError("invalid installation record")
    return record


def _current(installation: Path) -> Path:
    if os.path.lexists(installation / "update-state.json"):
        raise ValueError("update in progress")
    state = _record(installation / "installation.json")
    current = _record(installation / "current.json")
    build = current["build"]
    release = installation / "releases" / str(build)
    if (Path(state["install_root"]) != installation or release.resolve(strict=True) != release
            or state["version"] != current["version"]
            or _file(release / "operonsi/_version.txt").read_text(encoding="utf-8").strip() != current["version"]
            or _file(release / "operonsi/__build__.py").read_text(encoding="utf-8").strip() != f"BUILD = {build}"):
        raise ValueError("installation and active build disagree")
    return release


def main() -> int:
    try:
        launcher = _file(Path(__file__).absolute())
        root = launcher.parents[1]
        release = _current(root)
        manager = _file(release / "scripts/portable_tables.py")
        for required in ("__init__.py", "analysis.py", "table_wheel.py", "capsules/interpreter.py"):
            _file(release / "operonsi" / required)
        sys.path.insert(0, str(release))
        from operonsi.analysis import TABLES

        if TABLES != release / "library/tables" or _current(root) != release:
            raise ValueError("active release changed")
        runpy.run_path(str(manager), run_name="__main__")
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, ImportError, SyntaxError):
        print("tables: check the installation and finish any pending update or rollback.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
