# Embedding graph projection (spectral)

## Purpose

Spectral graph embedding of an ESM embedding Form: build a binary symmetric
k-nearest-neighbour graph over the sequences and take the eigenvectors of the
normalised graph Laplacian. The result is a deterministic two- or
three-dimensional layout of the embedding rows.

## This is not UMAP

Despite the registered operator ID `esm_embedding_umap_projection` — kept so
saved routes keep working — this operator does **not** implement UMAP:

- no fuzzy-set / membership-strength graph construction,
- no UMAP optimisation (no negative sampling, no stochastic gradient descent),
- no `min_dist`, `spread` or `random_state` layout objective.

It computes a **spectral graph embedding** (`algorithm =
"spectral-graph-embedding"`, `method = "normalised-laplacian-spectral"`), which
is a legitimate deterministic graph layout but is *not* the same geometry as
UMAP and must not be reported as UMAP. The truthful alias is
`esm_embedding_graph_embedding`; both names select this same implementation.
The output Form records `is_umap: false`, the algorithm name, the alias and the
legacy operator ID.

A true UMAP would require `umap-learn`, which is not a declared dependency of
this operator and is not installed in the runtime; implementing it is out of
scope for this version.

## Inputs and outputs

Kind: `operator`. Operator ID: `esm_embedding_umap_projection` (alias
`esm_embedding_graph_embedding`). Input count: `1`.

The input is a numeric 2-D Form with dims `[sequence_dim, embedding_dim]`. The
output is a numeric 2-D Form with dims `[sequence_dim, component_dim]`, one row
per input sequence in the same order, and one column per requested component.

## Parameter guidance

| Parameter | Default | Meaning |
| --- | --- | --- |
| `sequence_dim` | `sequence` | Dimension labelling the sequences. |
| `embedding_dim` | `embedding` | Dimension labelling the embedding coordinates. |
| `component_dim` | `component` | Dimension labelling the output components. |
| `n_neighbors` | `8` | Neighbours per node in the kNN graph (1–50). |
| `n_components` | `2` | Output dimension (2 or 3). |
| `output` | `projection` | Output port name. |

The adjacent parameter JSON owns defaults, ranges and required fields.

## Interpretation

The axes are the leading non-trivial eigenvectors of the normalised Laplacian;
their scale and sign carry no absolute meaning (signs are fixed
deterministically at the largest-magnitude entry of each component). Neighbour
count changes the graph and therefore the layout, so report the `n_neighbors`
actually used whenever the projection is discussed. Separation in the layout is
a graph-structural observation, not a biological claim.

## Runtime environment

Declared Python requirements: `numpy>=1.24`, `scipy>=1.10`. Runs in the shared
Operon interpreter.

## Limitations

Declared memory modes: full. The kNN graph is dense (`n_sequences^2` distance
matrix and adjacency), so very large embedding tables are limited by host
memory. The method is deterministic; it has no random seed and produces no
fuzzy-set membership strengths. It is not UMAP and must not be compared
numerically against UMAP runs.

## Examples

Connect an ESM embedding operator's Form output and validate the workflow before
execution. Check `is_umap`, `algorithm` and `n_neighbors` in the output metadata
before interpreting the layout.

## Source

Implementation: `src/task/step/steps/esm_embedding_umap_projection.py`
(`EsmEmbeddingUmapProjectionStep`).
