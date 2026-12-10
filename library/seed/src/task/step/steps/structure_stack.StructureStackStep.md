# structure_stack

## Purpose

Stack several single-complex structure forms along a new `design` axis.

## Parameters

| name | default | meaning |
|---|---|---|
| `atom_dim` / `field_dim` | from inputs | dimension labels |
| `design_dim` | `design` | new axis label |
| `output` | required | output name |

## Pitfalls

1. Only use this when every input has the **same atom count and field columns**;
   `np.stack` fails on heterogeneous complexes. Folded complexes of different
   designs are *not* stackable this way — prefer an operator with an N-fold
   branch (e.g. `minibinder_interface` with `inputs_arity: '*'`).
2. `concat` is not a substitute: it requires identical dims **including** the
   concat axis and rejects two structures merged along `atom`.
