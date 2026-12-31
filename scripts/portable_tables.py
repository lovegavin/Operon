"""Offline installer for the standalone table wheel (docs/protocol/operator-library.md)."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import shutil
import tempfile
import zipfile

from operonsi.analysis import TABLES, _worker_lease
from operonsi.table_wheel import ALL, BASE, OPERATOR_FILES, layout, present as _present, verified as _verified


@contextmanager
def _exclusive(target: Path):
    # The lock must survive replacement or removal of the operator directory.
    locks = target.parent / ".tables-maintenance"
    for folder in (target.parent, locks):
        if not _present(folder, directory=True):
            folder.mkdir(exist_ok=True, parents=True)
            _present(folder, directory=True)
    _present(locks / "worker.lock")
    with _worker_lease(locks) as held:
        if not held:
            raise ValueError("table library maintenance in progress. Retry when it finishes")
        yield


def _inspect(target: Path, *, partial=False) -> set[str]:
    folders, files = set(), set()
    for folder in target.iterdir():
        if folder.name not in ALL or not _present(folder, directory=True):
            raise ValueError(f"unexpected entry in the table library: {folder}")
        folders.add(folder.name)
        for path in folder.iterdir():
            if path.name not in OPERATOR_FILES or not _present(path):
                raise ValueError(f"unexpected entry in the table library: {path}")
            files.add(f"{folder.name}/{path.name}")
    if not partial and files != layout(folders):
        raise ValueError("incomplete table library. Run tables repair with the full wheel first")
    return folders


def _restore(staged: Path, target: Path, content: dict[str, bytes]) -> None:
    # Replace only damaged members. Each rename is local and atomic on both
    # supported platforms. Readers never lose an intact operator during repair.
    backup = Path(tempfile.mkdtemp(prefix=".tables-originals-", dir=target.parent))
    replaced = []
    created = []
    rollback_error = None
    try:
        for name in sorted(content):
            path = target / name
            if not _present(path.parent, directory=True):
                path.parent.mkdir()
                created.append(path.parent)
            previous = None
            if _present(path):
                with path.open("rb") as stream:
                    if stream.read(len(content[name]) + 1) == content[name]:
                        continue
                previous = backup / name
                previous.parent.mkdir(exist_ok=True)
                shutil.copy2(path, previous)
            (staged / name).replace(path)
            replaced.append((path, previous))
    except BaseException:
        for path, previous in reversed(replaced):
            try:
                if previous is None:
                    path.unlink()
                else:
                    previous.replace(path)
            except OSError as error:
                rollback_error = error
        for folder in reversed(created):
            try:
                folder.rmdir()
            except OSError as error:
                rollback_error = error
        if rollback_error:
            raise OSError(f"repair rollback incomplete. Originals retained in {backup}") from rollback_error
        raise
    finally:
        if not rollback_error:
            shutil.rmtree(backup)


def _apply(wheel: Path, target: Path, *, repairing: bool) -> None:
    content = _verified(wheel)
    with _exclusive(target):
        exists = _present(target, directory=True)
        if exists:
            if not repairing:
                raise ValueError("table library already exists. Use tables repair to restore damaged files")
            installed = _inspect(target, partial=True)
            if not installed <= {name.split("/")[0] for name in content}:
                raise ValueError("repair requires a wheel covering every installed operator")
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            staging = Path(temp) / "tables"
            for name, data in content.items():
                path = staging / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            if exists:
                _restore(staging, target, content)
            else:
                staging.rename(target)


def install(wheel: Path, target: Path) -> None:
    _apply(wheel, target, repairing=False)


def repair(wheel: Path, target: Path) -> None:
    _apply(wheel, target, repairing=True)


def remove(target: Path) -> None:
    with _exclusive(target):
        if not _present(target, directory=True):
            raise ValueError("table library not installed")
        _inspect(target)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            target.rename(Path(temp) / "tables")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="tables", description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("install").add_argument("wheel", type=Path)
    actions.add_parser("repair", help="restore missing or damaged files from a complete wheel").add_argument(
        "wheel", type=Path)
    actions.add_parser("remove")
    args = parser.parse_args()
    try:
        if args.action == "install":
            install(args.wheel, TABLES)
            print("Installed table library")
        elif args.action == "repair":
            repair(args.wheel, TABLES)
            print("Repaired table library")
        else:
            remove(TABLES)
            print("Removed table library")
        if args.action != "remove":
            from operonsi.operator_runtime_asset import FILENAME, SHA256

            print(f"All table operators require the separate runtime {FILENAME} (SHA-256 {SHA256}). "
                  "Ask an administrator to deploy it through the asset plan on each execution host.")
        if args.action != "remove" and (TABLES / "table.m49_region").is_dir():
            from operonsi.table_data import REGION_DIGEST, REGION_FILE

            print(f"For table.m49_region, verify {REGION_FILE} separately (SHA-256 {REGION_DIGEST}). "
                  "An administrator must deploy it through an asset plan on the execution host.")
    except (ValueError, TypeError, KeyError, OSError, RecursionError, zipfile.BadZipFile) as error:
        parser.error(str(error))
