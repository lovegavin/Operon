from operonsi.scheduling import Executor, choose_proxy, env_score_query, rank

NEED = {"components": [{"id": "numpy", "bytes": 100, "kind": "python"}]}


def _tree(fp, have, headroom, last_success=""):
    return Executor(fp, capabilities={"components": {"numpy": have},
                                      "platforms": ["windows-x86_64"]},
                    headroom=[headroom], last_success=last_success)


def test_environment_readiness_outranks_headroom():
    ready = _tree("ready", 100, 0.2)
    partial = _tree("partial", 0, 1.0)
    assert [item.tree_fp for item in rank([partial, ready], NEED)] == ["ready", "partial"]


def test_headroom_breaks_readiness_ties():
    busy = _tree("busy", 100, 0.2)
    idle = _tree("idle", 100, 0.9)
    assert [item.tree_fp for item in rank([busy, idle], NEED)] == ["idle", "busy"]


def test_most_recent_success_breaks_remaining_tie():
    older = _tree("older", 100, 0.8, "2026-12-01T00:00:00Z")
    newer = _tree("newer", 100, 0.8, "2026-12-09T00:00:00Z")
    assert [item.tree_fp for item in rank([older, newer], NEED)] == ["newer", "older"]


def test_choose_proxy_returns_highest_readiness():
    ready = _tree("ready", 100, 0.2)
    partial = _tree("partial", 0, 0.9)
    assert choose_proxy([partial, ready], NEED).tree_fp == "ready"


def test_missing_bytes_is_reported_not_gating():
    partial = _tree("partial", 40, 0.5)
    reply = env_score_query([partial], NEED)
    assert reply["partial"]["env_score"] == 40.0
    assert reply["partial"]["missing_bytes"] == {"numpy": 60}
    assert choose_proxy([partial], NEED).tree_fp == "partial"
