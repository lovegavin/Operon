from operon.scheduling import (
    Executor,
    choose_proxy,
    env_score_query,
    environment_score,
    missing_bytes,
    total_score,
)


def _executor(tree_fp, *, headroom=(0.8,), platforms=("windows",), components=None):
    return Executor(tree_fp, capabilities={
        "platforms": list(platforms),
        "components": dict(components or {}),
    }, headroom=list(headroom))


REQUIREMENT = {
    "platforms": ["windows"],
    "components": [
        {"kind": "dependency", "id": "numpy", "bytes": 10},
        {"kind": "dependency", "id": "scipy", "bytes": 20},
        {"kind": "resource", "id": "openmm81", "bytes": 30},
    ],
}


def test_environment_score_is_the_installed_byte_fraction():
    ready = _executor("ready", components={"numpy": 10, "scipy": 20, "openmm81": 30})
    partial = _executor("partial", components={"numpy": 10})
    assert environment_score(ready, REQUIREMENT) == 1.0
    assert environment_score(partial, REQUIREMENT) == round(10 / 60, 4)
    assert environment_score(partial, None) == 1.0
    assert environment_score(partial, {"platforms": ["linux"], "components": []}) == 0.0


def test_total_score_is_only_the_compute_headroom():
    ready = _executor("ready", headroom=(0.8,), components={"numpy": 10, "scipy": 20, "openmm81": 30})
    partial = _executor("partial", headroom=(0.9,), components={"numpy": 10})
    assert total_score(ready, REQUIREMENT) == 0.8
    assert total_score(partial, REQUIREMENT) == 0.9
    assert total_score(ready, None) == 0.8


def test_compute_score_is_a_clamped_headroom_sample():
    assert _executor("a", headroom=(0.9, 0.2, 0.5)).compute_score == 0.2
    assert _executor("b", headroom=(3.0,)).compute_score == 1.0
    assert _executor("c", headroom=()).compute_score == 0.0
    assert _executor("d", headroom=(-1.0,)).compute_score == 0.0


def test_rank_orders_by_headroom_alone():
    ready = _executor("ready", headroom=(0.8,), components={"numpy": 10, "scipy": 20, "openmm81": 30})
    strong_but_missing = _executor("strong", headroom=(1.0,), components={"numpy": 10})
    assert [item.tree_fp for item in sorted([ready, strong_but_missing], key=lambda item: -total_score(item, REQUIREMENT))] == ["strong", "ready"]


def test_choose_proxy_uses_headroom_and_leaves_environment_to_the_pool():
    partial = _executor("partial", headroom=(1.0,), components={"numpy": 10})
    ready = _executor("ready", headroom=(0.4,), components={"numpy": 10, "scipy": 20, "openmm81": 30})
    assert choose_proxy([partial], REQUIREMENT).tree_fp == "partial"
    assert choose_proxy([ready, partial], REQUIREMENT).tree_fp == "partial"
    assert choose_proxy([_executor("idle", headroom=(0.0,), components={"numpy": 10, "scipy": 20, "openmm81": 30})], REQUIREMENT) is None


def test_missing_bytes_and_the_owner_query():
    partial = _executor("partial", components={"numpy": 10})
    assert missing_bytes(partial, REQUIREMENT) == {"scipy": 20, "openmm81": 30}
    scores = env_score_query([partial], REQUIREMENT)
    assert scores["partial"]["missing_bytes"] == {"scipy": 20, "openmm81": 30}
    assert scores["partial"]["environment_score"] == round(1 / 6, 4)
