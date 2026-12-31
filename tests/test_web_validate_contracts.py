"""Regression: `Service.validate_graph` must resolve the contracts analyzer.

The contracts section used to rely on a function-local import; when that line
was dropped during a refactor `POST /api/jobs` failed with
`NameError: name 'analyze_graph' is not defined`.  A real S1 install reproduced
it, so keep the wiring covered here without building a catalog.
"""

from types import SimpleNamespace

import operonsi.planning.graph_contracts as graph_contracts

from src.web import service as web_service


def test_validate_graph_returns_contracts(monkeypatch, tmp_path):
    service = object.__new__(web_service.JobService)
    service.remotes = None
    service.root = tmp_path
    service.settings = SimpleNamespace(input_roots=[tmp_path])
    service.graph_catalog = lambda graph: {"nodes": {}}

    monkeypatch.setattr(
        web_service, "compile_graph", lambda *args, **kwargs: ({"compiled": True}, ["n1"])
    )
    seen = {}

    def fake_analyze(graph, catalog, root, **kwargs):
        seen.update(graph=graph, catalog=catalog, root=root, kwargs=kwargs)
        return {"contracts": True}

    monkeypatch.setattr(graph_contracts, "analyze_graph", fake_analyze)

    graph = object()
    result = service.validate_graph(graph)

    assert result["valid"] is True
    assert result["contracts"] == {"contracts": True}
    assert result["order"] == ["n1"]
    assert seen["root"] == tmp_path
    assert seen["kwargs"]["input_roots"] == [tmp_path]
