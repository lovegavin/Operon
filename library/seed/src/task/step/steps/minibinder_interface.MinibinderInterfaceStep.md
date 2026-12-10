# minibinder_interface

## Purpose

Interface metrics for binder–receptor complexes.

## Accepted input shapes (`inputs_arity: '*'`)

* **1 input** — one complex form → one metric row.
* **2 inputs** — `(reference, design stack)` pair.
* **N inputs (N > 2)** — one complex form per fold; the operator computes each
  pair independently and returns `[design, statistic]`.

## Output

`[design, statistic]` with 3 columns: interface residues, atom contacts,
minimum distance (Å). `info` carries `complex_interfaces`, `n_designs`,
`complex_interface_min_distance_angstrom`, `complex_interface_residues`.

## Parameters

| name | default | meaning |
|---|---|---|
| `binder_chain` / `binder_chains` | `A` | binder chain id(s) |
| `target_chain` / `target_chains` | auto | receptor chain id(s) |
| `cutoff` | 5.0 | contact cutoff (Å) |
| `min_contacts` | 1 | minimum contacts for `pass` |
| `exclude_resnames` | `HOH,WAT` | ignored residues |

## Pitfalls

1. Before the N-fold branch existed, wiring 8 folds failed with
   `expected one structure form or a (reference, design stack) pair, got 8 inputs`.
2. The N-fold branch must set `self._export_data`, otherwise the job dies at
   export with `'MinibinderInterfaceStep' object has no attribute '_export_data'`.
   Unit-test the export path, not only the arithmetic.
3. Chain ids here are the chain labels of the **complex** (AF2 gives `A` for the
   binder when two sequences are folded together), not the design's source chain.
4. A minimum distance below ~2 Å means atom interpenetration: report it as a
   geometry failure even when ipTM is high.
