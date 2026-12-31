# src/task/step/steps/cluster_axis.py
"""Cluster positions along one axis of a form.

Groups positions along ``dim`` into clusters, using the values
across the other axes as features. The output is a new 2D form:

    dims = [dim, "cluster"]
    data: one integer cluster id per position

Cluster ids are renumbered 0..n-1 in order of first appearance in
the original label order.

Methods
-------
    kmeans         KMeans (scikit-learn). Requires ``n_clusters``.
    hierarchical   Ward hierarchical clustering (scipy). Requires
                   ``n_clusters``.
    louvain        Louvain community detection on a KNN graph
                   (networkx + scikit-learn). Requires
                   ``n_neighbors``; ``resolution`` tunes cluster
                   granularity.

Missing values are filled with the feature mean before clustering.

Params:
    dim            : dimension to cluster along (required)
    method         : "kmeans" | "hierarchical" | "louvain" (required)
    n_clusters     : number of clusters (kmeans, hierarchical)
    n_neighbors    : KNN size for louvain (default 15)
    resolution     : Louvain resolution (default 1.0)
    random_state   : random seed for kmeans / louvain (default 0)
    output         : context key for the result (default: step name)
"""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._observed_values import observed_data
from ._axis_contracts import estimate_axis
from ._microbiome import metadata


_METHODS = ("kmeans", "hierarchical", "louvain")


class ClusterAxisStep(Step):
    """Cluster positions along one axis."""
    provider = 'operonsi-core'
    parameters_file = 'cluster_axis.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'cluster_axis',
     'version': '1.0.0',
     'kind': 'operator',
     'title': 'Clustering',
     'description': 'Cluster positions along one axis.',
     'category': '统计分析',
     'icon': 'TreeStructure',
     'contracts': {'version': 1,
                   'inputs': [{'version': 1,
                               'numeric': True,
                               'info': {},
                               'dims': [{'param': 'dim', 'default': None}],
                               'labels': [],
                               'parallel': []}],
                   'output': {'mode': 'project',
                              'derived': True,
                              'info': {'missing_code': {'type': ['number', 'null']},
                                       'representation': {'type': 'string', 'const': 'clusters'}},
                              'keep_dims': [{'param': 'dim', 'default': None}],
                              'append_dims': [{'name': 'cluster', 'labels': ['cluster']}]}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
     'dependencies': ['networkx>=3.2', 'scikit-learn>=1.5'],
     'dependency_imports': ['networkx', 'sklearn'],
     'inputs_arity': 1,
     'outputs': [],
     'output_parameter': 'output'}



    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return estimate_axis(cls.name, inputs, params, profiles)

    def run(self, ctx: Context, inputs) -> None:
        form = inputs[0]
        dim = ctx.step_params.get("dim")
        method = ctx.step_params.get("method")
        n_clusters = ctx.step_params.get("n_clusters")
        n_neighbors = ctx.step_params.get("n_neighbors", 15)
        resolution = ctx.step_params.get("resolution", 1.0)
        random_state = ctx.step_params.get("random_state", 0)
        if type(random_state) is not int or not 0 <= random_state < 2**32:
            raise StepError("cluster_axis: random_state must be a nonnegative 32-bit integer")
        if type(n_neighbors) is not int or n_neighbors < 1:
            raise StepError("cluster_axis: n_neighbors must be a positive integer")
        if type(resolution) not in (float, int) or not np.isfinite(resolution) or resolution <= 0:
            raise StepError("cluster_axis: resolution must be a positive finite number")
        out_name = ctx.step_params.get("output", self.name)

        if not dim:
            raise StepError("cluster_axis: 'dim' is required")
        if dim not in form.dims:
            raise StepError(
                f"cluster_axis: dim '{dim}' not present. "
                f"Available: {form.dims}"
            )
        if method not in _METHODS:
            raise StepError(
                f"cluster_axis: method must be one of {list(_METHODS)}, "
                f"got {method!r}"
            )
        if form.data.ndim < 2:
            raise StepError(
                f"cluster_axis: input must have at least 2 dims, "
                f"got ndim={form.data.ndim}"
            )
        if method in ("kmeans", "hierarchical"):
            if n_clusters is None:
                raise StepError(
                    f"cluster_axis/{method}: 'n_clusters' is required"
                )
            if type(n_clusters) is not int:
                raise StepError("cluster_axis: n_clusters must be an integer")
            if n_clusters < 2:
                raise StepError(
                    f"cluster_axis: n_clusters must be >= 2, "
                    f"got {n_clusters}"
                )
        if dim == "cluster":
            raise StepError("cluster_axis: dimension conflicts with output axis")
        axis = form.dims.index(dim)
        moved = np.moveaxis(observed_data(form), axis, 0)
        n_positions = moved.shape[0]
        if n_positions < 2 or not moved.size:
            raise StepError("cluster_axis: need at least two positions with features")
        flat = moved.reshape(n_positions, -1)
        missing = np.isnan(flat)
        if missing.all(axis=0).any():
            raise StepError("cluster_axis: cannot impute an entirely missing feature")
        filled = np.where(missing, np.nanmean(flat, axis=0), flat)
        if method in ("kmeans", "hierarchical") and n_clusters > len(np.unique(filled, axis=0)):
            raise StepError("cluster_axis: n_clusters exceeds distinct positions")

        if method == "kmeans":
            labels = _kmeans(filled, n_clusters, random_state)
        elif method == "hierarchical":
            labels = _hierarchical(filled, n_clusters)
        else:
            labels = _louvain(
                filled, n_neighbors, resolution, random_state
            )

        labels = _renumber(labels)
        n_found = int(labels.max()) + 1 if labels.size else 0

        pos_to_label = {v: k for k, v in form.labels[dim].items()}
        ordered_labels = [
            pos_to_label.get(i, f"#{i}") for i in range(n_positions)
        ]

        data = labels.astype(np.float32).reshape(-1, 1)
        info, axes = metadata(form, [dim], 'clusters')
        ctx[out_name] = Form(
            data=data,
            dims=[dim, "cluster"],
            labels={
                dim: dict(form.labels[dim]),
                "cluster": {"cluster": 0},
            },
            info=info, axis_info=axes,
        )

        sizes: dict[str, int] = {}
        for c in labels:
            sizes[str(int(c))] = sizes.get(str(int(c)), 0) + 1

        self._export_data = {
            "dim": dim,
            "method": method,
            "n_clusters": n_found,
            "n_positions": int(n_positions),
            "n_features": int(filled.shape[1]),
            "cluster_sizes": sizes,
            "labels": ordered_labels,
            "clusters": [int(c) for c in labels],
        }

        ctx.metadata.setdefault(self.name, {})[out_name] = {
            "dim": dim,
            "method": method,
            "n_clusters": n_found,
            "n_positions": int(n_positions),
        }

        print(
            f"[cluster_axis] method='{method}' dim='{dim}' "
            f"n_positions={n_positions} -> {n_found} clusters"
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data


def _kmeans(X: np.ndarray, k: int, random_state: int) -> np.ndarray:
    try:
        from sklearn.cluster import KMeans
    except ImportError as exc:
        raise StepError(
            "cluster_axis/kmeans: scikit-learn is required."
        ) from exc
    km = KMeans(n_clusters=k, random_state=random_state, n_init=10)
    return km.fit_predict(X)


def _hierarchical(X: np.ndarray, k: int) -> np.ndarray:
    try:
        from scipy.cluster.hierarchy import fcluster, linkage
    except ImportError as exc:
        raise StepError(
            "cluster_axis/hierarchical: scipy is required."
        ) from exc
    if X.shape[0] < 2:
        raise StepError(
            "cluster_axis/hierarchical: need at least 2 positions"
        )
    Z = linkage(X, method="ward")
    return fcluster(Z, t=k, criterion="maxclust")


def _louvain(X: np.ndarray, n_neighbors: int, resolution: float,
             random_state: int) -> np.ndarray:
    try:
        from sklearn.neighbors import NearestNeighbors
        import networkx as nx
    except ImportError as exc:
        raise StepError(
            "cluster_axis/louvain: scikit-learn and networkx are "
            "required."
        ) from exc

    n = X.shape[0]
    if n < 2:
        raise StepError(
            "cluster_axis/louvain: need at least 2 positions"
        )
    k = min(n_neighbors, n - 1)

    nn = NearestNeighbors(n_neighbors=k + 1).fit(X)
    distances, indices = nn.kneighbors(X)

    G = nx.Graph()
    for i in range(n):
        # A tied nearest point may precede self. Exclude by index.
        neighbors = [(int(j), float(d)) for j, d in zip(indices[i], distances[i]) if i != j]
        G.add_node(i)
        for j, d in neighbors[:k]:
            weight = 1.0 / (d + 1e-9)
            if G.has_edge(i, j):
                G[i][j]["weight"] = max(G[i][j]["weight"], weight)
            else:
                G.add_edge(i, j, weight=weight)

    communities = nx.algorithms.community.louvain_communities(
        G, weight="weight", resolution=resolution, seed=random_state,
    )
    labels = np.zeros(n, dtype=int)
    for cid, members in enumerate(communities):
        for m in members:
            labels[int(m)] = cid
    return labels


def _renumber(labels: np.ndarray) -> np.ndarray:
    """Renumber cluster ids to 0..n-1 in order of first appearance."""
    seen: dict[int, int] = {}
    out = np.empty_like(labels)
    for i, v in enumerate(labels):
        vi = int(v)
        if vi not in seen:
            seen[vi] = len(seen)
        out[i] = seen[vi]
    return out