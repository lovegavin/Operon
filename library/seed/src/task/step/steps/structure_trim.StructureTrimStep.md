# structure_trim

## Purpose

Cut chains and residue ranges out of a structure and write a native PDB.

## Parameters

| name | default | meaning |
|---|---|---|
| `regions` | `""` | `B:21-213` or `B:21-213,D:1-126`; empty = keep all |
| `structure_path` | `""` | used when no structure input is wired |
| `keep_hetatm` | false | keep HETATM records |
| `filename` | `trimmed.pdb` | output file name |
| `output` | required | output name |

## Output

* structure `Form` `[atom, field]`, `info["path"]` = staged PDB path,
  `info["chains"]`, `info["residue_count"]`, `info["atom_count"]`.

## Pitfalls

1. `decoded_columns(...)` returns numpy arrays: use explicit `None` checks, never
   `x or default` (raises "truth value of an array … is ambiguous").
2. Building PDB lines: `_fmt_atom` takes **14 positional arguments** including
   `hetatm`; omit it and you get a `TypeError` on every atom.
3. `concat` cannot merge two structures along `atom` — labels collide
   (`duplicate label 'atom:1'`). Use a two-input operator such as
   `complex_clash_qc` instead of stacking trimmed chains with `concat`.
4. Output names must be unique inside one graph; several trim nodes must set
   distinct `output` values.
