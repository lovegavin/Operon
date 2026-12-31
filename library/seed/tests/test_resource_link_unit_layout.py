"""Unit-layout resolution for linking an external resource copy.

A resource unit is one upstream folder (``uniref30_2302/uniref30_2302_db``)
while the link has to be created at ``<root>/uniref30_2302``.  Pointing the
link at the parent folder puts the files one level too deep, so every status
scan reports them missing while the probe still succeeds.  These tests pin the
resolution helpers that keep the two in agreement.
"""

from __future__ import annotations

from pathlib import Path

from src.task.step.steps import _resources_common as common
from src.task.step.steps import resource_link

UNIT = "uniref30_2302"
EXPECTED = (
    f"{UNIT}/uniref30_2302_db",
    f"{UNIT}/uniref30_2302_db.dbtype",
    f"{UNIT}/uniref30_2302_db.index",
)


def _resource(expected: tuple[str, ...] = EXPECTED) -> common.Resource:
    return common.Resource(
        id="colabfold_msa",
        title="ColabFold MSA databases",
        kind="databases",
        url="",
        install="",
        env="OPERONSI_COLABFOLD_MSA_PATH",
        roots=("",),
        files=expected,
        expected_files=expected,
    )


def _tree(root: Path, *, nested: bool) -> Path:
    """Create the unit files either in ``root/<unit>/`` or ``root/``."""

    folder = root / UNIT if nested else root
    folder.mkdir(parents=True, exist_ok=True)
    for name in EXPECTED:
        (folder / Path(name).name).write_bytes(b"db")
    return root


def test_unit_files_are_relative_to_the_unit_folder() -> None:
    names = resource_link._unit_files(list(EXPECTED), UNIT)
    assert names == ["uniref30_2302_db", "uniref30_2302_db.dbtype", "uniref30_2302_db.index"]
    assert resource_link._unit_files(list(EXPECTED), "tree") == list(EXPECTED)


def test_resolve_unit_points_at_the_folder_holding_the_files(tmp_path: Path) -> None:
    source = _tree(tmp_path / "nested", nested=True)
    names = resource_link._unit_files(list(EXPECTED), UNIT)
    base, located = resource_link._resolve_unit(source, names)
    assert base == source / UNIT
    assert set(located) == set(names)
    for name, path in located.items():
        assert path.parent == base
        assert path.relative_to(base).as_posix() == name


def test_resolve_unit_accepts_a_parent_that_contains_the_unit(tmp_path: Path) -> None:
    parent = _tree(tmp_path / "outer", nested=True)
    unit = parent / UNIT
    names = resource_link._unit_files(list(EXPECTED), UNIT)
    base, located = resource_link._resolve_unit(unit, names)
    assert base == unit
    assert set(located) == set(names)


def test_resolve_unit_reports_nothing_for_a_source_without_the_files(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    names = resource_link._unit_files(list(EXPECTED), UNIT)
    base, located = resource_link._resolve_unit(empty, names)
    assert base == empty
    assert located == {}


def test_present_files_reads_the_resolved_unit(tmp_path: Path) -> None:
    resource = _resource()
    source = _tree(tmp_path / "nested", nested=True)
    names = resource_link._unit_files(list(EXPECTED), UNIT)
    base, _ = resource_link._resolve_unit(source, names)
    present = resource_link._present_files(resource, base, names)
    assert set(present) == set(names)
