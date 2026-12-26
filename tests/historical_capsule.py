"""Test fixtures representing plans delivered before scientific evidence was packaged."""

from operon.capsules import documentation, frozen, validation


def historical_plan(graph, inputs, operators, *, sources=None):
    graph, files, selected = frozen._graph_files(graph, operators)
    assert not any(key[:2] in validation.RELEASES for key in selected)
    files.update(frozen._descriptions(selected, documentation.build(graph, selected)))
    files.update(frozen._input_files(graph, inputs))
    files[frozen.ASSET_PLAN] = frozen._asset_file(selected, sources)
    manifest = frozen._manifest(files)
    plan = {"files": files, "manifest": manifest, "capsule_id": frozen._identity(manifest)}
    frozen.verify(plan)
    return plan
