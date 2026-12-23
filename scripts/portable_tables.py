"""Offline installer for the standalone table wheel (docs/protocol/operator-library.md)."""

import argparse
import json
from pathlib import Path
import re
import tempfile
import zipfile

from operon.analysis import TABLES, _unique
from operon.capsules.interpreter import check_trusted


def layout(names: set[str]) -> set[str]:
    base = {"table.group", "chart.bar", "report.summary"}
    if not base <= names <= base | {"table.m49_region"}:
        raise ValueError("unexpected table operators")
    return {f"{name}/operator.{ext}" for name in names for ext in ("json", "py")}


def install(wheel: Path, target: Path) -> None:
    if target.exists() or target.is_symlink() or target.parent.is_symlink():
        raise ValueError("table library already exists")
    prefix = "library/tables/"
    with zipfile.ZipFile(wheel) as archive:
        entries = archive.infolist()
        payload = [item.filename for item in entries
                   if not re.fullmatch(r"operon_table_library-[^/]+\.dist-info/[^/]+", item.filename)]
        names = {path.removeprefix(prefix).split("/")[0] for path in payload}
        files = layout(names)
        if len(payload) != len(files) or set(payload) != {prefix + name for name in files}:
            raise ValueError("expected the separate table library wheel")
        if sum(item.file_size for item in entries) > 1024 * 1024:
            raise ValueError("oversized table library member")
        content = {name: archive.read(prefix + name) for name in files}
        operators = {}
        for name in names:
            metadata = json.loads(content[name + "/operator.json"], object_pairs_hook=_unique)
            source = content[name + "/operator.py"].decode("utf-8")
            if not isinstance(metadata, dict) or not isinstance(metadata.get("version"), str):
                raise ValueError("invalid operator metadata")
            operators[(name, metadata["version"])] = (metadata, source)
    check_trusted(operators)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staging = Path(temp) / "tables"
        for name, data in content.items():
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        staging.rename(target)


def remove(target: Path) -> None:
    if target.is_symlink() or target.parent.is_symlink() or not target.is_dir():
        raise ValueError("table library not installed")
    paths = list(target.rglob("*"))
    files = {path.relative_to(target).as_posix() for path in paths if path.is_file()}
    folders = {path.relative_to(target).as_posix() for path in paths if path.is_dir()}
    if (files != layout(folders) or len(paths) != len(files) + len(folders)
            or any(path.is_symlink() for path in paths)):
        raise ValueError("unexpected files in the table library")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        target.rename(Path(temp) / "tables")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="tables", description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("install").add_argument("wheel", type=Path)
    actions.add_parser("remove")
    args = parser.parse_args()
    try:
        if args.action == "install":
            install(args.wheel, TABLES)
            print("Installed table library")
        else:
            remove(TABLES)
            print("Removed table library")
    except (ValueError, TypeError, KeyError, OSError, RecursionError, zipfile.BadZipFile) as error:
        parser.error(str(error))
