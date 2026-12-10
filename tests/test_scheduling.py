from operon.scheduling import Executor, choose_proxy, environment_score, rank


def _executor(tree_fp, *, headroom=(8,), platforms=("windows",), interpreters=("3.11",),
              dependencies=("numpy", "pandas"), resources=()):
    return Executor(tree_fp, capabilities={
        "platforms": list(platforms),
        "interpreters": list(interpreters),
        "dependencies": list(dependencies),
        "resources": list(resources),
    }, headroom=list(headroom))


REQUIREMENT = {
    "platforms": ["windows"],
    "interpreters": ["3.11"],
    "dependencies": ["numpy", "scipy"],
    "resources": [],
}


def test_environment_score_is_computed_from_the_requirement_at_query_time():
    ready = _executor("ready", dependencies=("numpy", "scipy"))
    partial = _executor("partial", dependencies=("numpy",))
    assert environment_score(ready, REQUIREMENT) == 1.0
    assert environment_score(partial, REQUIREMENT) == 0.8333
    assert environment_score(partial, None) == 1.0


def test_compute_score_is_headroom_not_a_static_node_count():
    assert _executor("a", headroom=(4, 32, 2)).compute_score == 2.0
    assert _executor("b").compute_score == 8.0
    assert _executor("c", headroom=(0,)).compute_score == 0.0


def test_rank_prefers_environment_match_then_headroom():
    ready = _executor("ready", headroom=(2,), dependencies=("numpy", "scipy"))
    strong = _executor("strong", headroom=(32,), dependencies=("numpy",))
    idle = _executor("idle", headroom=(0,), dependencies=("numpy", "scipy"))
    ordered = [item.tree_fp for item in rank([strong, ready, idle], REQUIREMENT)]
    assert ordered[0] == "ready" and ordered.index("strong") > ordered.index("ready")
    assert choose_proxy([strong, ready], REQUIREMENT).tree_fp == "ready"


def test_nodes_without_headroom_are_not_proxies_and_ties_are_stable():
    assert choose_proxy([_executor("idle", headroom=(0,))]) is None
    first = _executor("aa", headroom=(4,))
    second = _executor("bb", headroom=(4,))
    assert [item.tree_fp for item in rank([second, first])] == ["aa", "bb"]
