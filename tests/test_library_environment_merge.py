"""The installed library state decides which branches may declare environments.

A profile can keep ``libraries/`` directories from releases that were later
superseded -- or from a main installation that predates the current profile.
Those stale declarations used to veto installing the library that replaces
them ("Isolated environment 'colabfold' is already declared differently by
another library."), so the merge now trusts only the state and the branch
being installed.
"""

import json
from pathlib import Path

from operonsi.library_install import _compose_environments, _merged_environments


class _Manager:
    def __init__(self, directory: Path, libraries=None) -> None:
        self.directory = str(directory)
        self._libraries = libraries or {}

    def state(self):
        return {"libraries": self._libraries}


def _branch(directory: Path, label: str, environments: dict) -> None:
    target = directory / "libraries" / label
    target.mkdir(parents=True, exist_ok=True)
    (target / "environments.json").write_text(
        json.dumps({"schema_version": 1, "environments": environments}),
        encoding="utf-8",
    )


def _colabfold(platforms) -> dict:
    value = {"requirements": ["colabfold==1.5.5"], "pip_indexes": []}
    if platforms is not None:
        value["platforms"] = platforms
    return value


def test_a_legacy_branch_does_not_block_the_install(tmp_path):
    _branch(tmp_path, "main-v2.2.5", {"colabfold": _colabfold(None)})
    manager = _Manager(tmp_path)

    merged = _merged_environments(manager, "main-v2.6.18", {"colabfold": _colabfold(["linux"])})

    assert merged["colabfold"]["platforms"] == ["linux"]


def test_legacy_branches_stay_out_of_the_merged_product(tmp_path):
    _branch(tmp_path, "main-v2.2.5", {"colabfold": _colabfold(None)})
    _branch(tmp_path, "main-v2.6.18", {"colabfold": _colabfold(["linux"])})
    manager = _Manager(tmp_path)

    merged = _compose_environments(manager, keep=("main-v2.6.18",))

    assert merged["colabfold"]["platforms"] == ["linux"]
    document = json.loads((tmp_path / "environments.json").read_text(encoding="utf-8"))
    assert document["environments"]["colabfold"]["platforms"] == ["linux"]


def test_branches_recorded_in_the_state_are_still_merged(tmp_path):
    _branch(tmp_path, "main-v2.6.18", {"colabfold": _colabfold(["linux"])})
    _branch(tmp_path, "tools-v1.0.0", {"esmfold": {"requirements": ["openfold"]}})
    manager = _Manager(tmp_path, {"main-v2.6.18": {}, "tools-v1.0.0": {}})

    merged = _compose_environments(manager)

    assert set(merged) == {"colabfold", "esmfold"}
