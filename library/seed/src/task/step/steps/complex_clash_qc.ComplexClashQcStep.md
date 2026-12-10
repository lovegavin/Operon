# complex_clash_qc

## Purpose

Steric and interface QC for one binder–receptor complex.

## Inputs / output

* two structure forms: `binder` and `receptor` (title order matters).
* output `Form` `[design, statistic]`; `info["clashes"]`,
  `info["min_distance_angstrom"]`, `info["contacts"]`,
  `info["iface_binder_residues"]`, `info["iface_receptor_residues"]`, `pass`.

## Parameters

| name | default | meaning |
|---|---|---|
| `clash_cutoff` | 2.0 | heavy-atom distance for a clash |
| `contact_cutoff` | 5.0 | heavy-atom distance for a contact |
| `min_contacts` | 10 | interface contact threshold for `pass` |
| `exclude_resnames` | `HOH,WAT` | ignored residues |

## Pitfalls

1. `inputs_arity: 2` requires **two** `data_formats.inputs` entries — registry
   build fails with `Declare one format capability per input port` otherwise.
2. Operator definitions must be **literal data**. `dict(_INPUT, title=…)` fails
   registry build (`definition must be literal data`); inline the dict.
3. `pass` = `clashes == 0 and contacts >= min_contacts`. It never judges
   biological relevance.
4. Two structures must be in the **same coordinate frame** (a co-folded complex
   or a docked model). Comparing separately predicted binder and receptor gives
   a meaningless 50–70 Å "min distance".
