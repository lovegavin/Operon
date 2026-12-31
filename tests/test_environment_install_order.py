"""The pip groups must install pinned requirements before unpinned extras."""

from __future__ import annotations

from operonsi.environment_install import _pip_install_plan


ESMFOLD = {
    "requirements": ["numpy==1.26.4", "biopython==1.83"],
    "pip_pypi": ["fair-esm==2.0.0", "transformers==4.46.3"],
}


def test_requirements_install_before_pypi_extras():
    order = [kind for kind, specs, _ in _pip_install_plan(ESMFOLD, []) if specs]
    assert order == ["requirements", "pip_pypi"]


def test_requirement_pins_are_present_in_the_first_non_empty_group():
    groups = [(kind, specs) for kind, specs, _ in _pip_install_plan(ESMFOLD, []) if specs]
    kind, specs = groups[0]
    assert kind == "requirements"
    assert "numpy==1.26.4" in specs
    assert "fair-esm==2.0.0" in dict(groups)["pip_pypi"]


def test_no_group_demands_wheels_only():
    # ``--only-binary=:all:`` rejects sdists that only exist as sources, such
    # as ``antlr4-python3-runtime==4.9.*`` required by omegaconf: the old
    # strict wheels group failed boltz on a mirror that carries 4.11+ only.
    for kind, specs, flags in _pip_install_plan(ESMFOLD, ["/tmp/a.whl"]):
        if not specs:
            continue
        assert "--only-binary=:all:" not in flags, kind
        assert "--prefer-binary" in flags, kind


def test_wheels_follow_requirements_and_empty_groups_are_skipped():
    plan = _pip_install_plan({"pip_pypi": ["ihm"]}, ["/tmp/a.whl"])
    assert [kind for kind, specs, _ in plan if specs] == ["wheels", "pip_pypi"]


def test_extras_alone_still_install():
    plan = _pip_install_plan({"pip_pypi": ["ihm"]}, [])
    assert [kind for kind, specs, _ in plan if specs] == ["pip_pypi"]


def test_requirements_and_wheels_and_extras_order():
    plan = _pip_install_plan({"requirements": ["numpy==1.26.4"], "pip_pypi": ["ihm"]}, ["/tmp/a.whl"])
    assert [kind for kind, specs, _ in plan if specs] == ["requirements", "wheels", "pip_pypi"]
