# construct_sequence_qc

## Purpose

Hard gate for designed protein constructs: length, alphabet, cysteines,
tags, signal-peptide-like N-termini, CDR windows and framework identity.

## Input / output

* input: sequence `Form` (`info["sequences"]`), FASTA artifact or sequence codes.
* output: `Form` `[design, statistic]`; `info["qc"]` per design; `report` text.

## Parameters

| name | default | meaning |
|---|---|---|
| `construct` | `minibinder` | `minibinder` (40–100 aa) or `vhh` (100–150 aa) |
| `min_length` / `max_length` | null | override the construct default |
| `allow_cysteine` | false | free Cys rejected by default |
| `template_sequence` | "" | when set, framework identity must be ≥ threshold |
| `min_framework_identity` | 0.98 | anchor/framework identity |
| `forbidden_motifs` | `HHHHHH,DYKDDDDK` | His6 / FLAG |
| `signal_peptide_window` | 25 | heuristic N-terminal window |

## Pitfalls

1. Camelid FR4 ends `RGQGTQVTV` (no `WGQG`); an anchor regex of `WGQG` alone
   reports `framework_anchors_missing` for real VHHs. Accept
   `(?:W|R)GQG|GQGTQ|GQGTV`.
2. A VHH is 100–150 aa. `minibinder` mode must reject >100 aa, otherwise a
   126 aa VHH passes as a minibinder (this exact bug shipped once).
3. Only the 20 standard letters are allowed; `X`, `U`, `O`, `B`, `Z` fail.
4. This is a *sequence* gate — a pass says nothing about binding.
