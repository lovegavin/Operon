"""Read-only validation of the separate table wheel (docs/protocol/operator-library.md)."""

from email.parser import BytesParser
import json
from pathlib import Path
import re
import stat
import zipfile
import zlib

from .analysis import _unique
from .capsules.interpreter import check_trusted


BASE = {"table.group", "chart.bar", "report.summary"}
ALL = BASE | {"table.m49_region"}


def layout(names: set[str]) -> set[str]:
    if not BASE <= names <= ALL:
        raise ValueError("unexpected table operators")
    return {f"{name}/operator.{ext}" for name in names for ext in ("json", "py")}


def verified(wheel: Path) -> dict[str, bytes]:
    if not present(wheel):
        raise ValueError(f"table library wheel not found: {wheel}")
    try:
        with zipfile.ZipFile(wheel) as archive:
            return _contents(archive)
    except (RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as error:
        raise ValueError("unreadable table wheel") from error


def _contents(archive: zipfile.ZipFile) -> dict[str, bytes]:
    prefix = "library/tables/"
    entries = archive.infolist()
    if any(stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG) for item in entries):
        raise ValueError("unexpected link or special file in table wheel")
    if sum(item.file_size for item in entries) > 1024 * 1024:
        raise ValueError("oversized table library member")
    members = set(archive.namelist())
    if len(entries) != len(members):
        raise ValueError("duplicate table wheel member")
    metadata = [name for name in members
                if re.fullmatch(r"operon_table_library-[a-zA-Z0-9_.+!]+\.dist-info/METADATA", name)]
    if len(metadata) != 1:
        raise ValueError("expected the separate table library wheel")
    info = metadata[0].split("/")[0]
    required = {f"{info}/{key}" for key in ("METADATA", "WHEEL", "RECORD")}
    if not required <= members:
        raise ValueError("incomplete table wheel metadata")
    if archive.testzip() is not None:
        raise ValueError("corrupt table wheel")
    version = info.removeprefix("operon_table_library-").removesuffix(".dist-info")
    headers = BytesParser().parsebytes(archive.read(metadata[0]), headersonly=True)
    if (headers.get_all("Name") != ["operon-table-library"]
            or headers.get_all("Version") != [version]):
        raise ValueError("unexpected table wheel identity")
    payload = members - required - {f"{info}/top_level.txt"}
    names = {path.removeprefix(prefix).split("/")[0] for path in payload}
    files = layout(names)
    if payload != {prefix + name for name in files}:
        raise ValueError("expected the separate table library wheel")
    content = {name: archive.read(prefix + name) for name in files}
    operators = {}
    for name in names:
        metadata = json.loads(content[name + "/operator.json"], object_pairs_hook=_unique)
        source = content[name + "/operator.py"].decode("utf-8")
        if not isinstance(metadata, dict) or not isinstance(metadata.get("version"), str):
            raise ValueError("invalid operator metadata")
        operators[(name, metadata["version"])] = (metadata, source)
    check_trusted(operators)
    return content


def present(path: Path, *, directory=False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    ordinary = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not ordinary or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"unexpected link or file type: {path}")
    return True
