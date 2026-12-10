# proteinmpnn_design

## Purpose

Run ProteinMPNN on one structure and return designed sequences.

## Input / output

* input: optional structure `Form` `[atom, field]` (or `[design, atom, field]`
  stack, then `design_index` is **1-based** and required).
* output: `Form` dims `[design, statistic]`, `info["sequences"]` = list of
  designed chains.

## Parameters

| name | default | meaning |
|---|---|---|
| `proteinmpnn_path` | hidden | **directory** containing `protein_mpnn_run.py` |
| `weights_path` | hidden | directory with `v_48_020.pt` etc. |
| `python_executable` | hidden | interpreter with torch (py3.10 env) |
| `chains` | "" → first chain | chain ids to design, e.g. `A` |
| `model_name` | `v_48_020` | MPNN model |
| `num_seq_per_target` | 8 | sequences per target |
| `sampling_temp` | `"0.1"` | string, passed verbatim |
| `seed` | 0 | RNG seed |
| `fixed_positions` | "" | jsonl path (`<pdb-basename>` key!) |
| `design_ranges` | "" | e.g. `A26-35,A50-65` |
| `design_index` | 0 | 1-based index when input is a design stack |
| `device` | auto | `cuda` needed for GPU admission |

## Pitfalls

1. `proteinmpnn_path` is the **repository directory**, not
   `.../protein_mpnn_run.py`. Passing the script raises
   `proteinmpnn_path '…/protein_mpnn_run.py' is not a directory`.
2. If `chains` is empty ProteinMPNN designs **every** chain and joins the result
   with `/` (`binder/target`). That string later reaches ColabFold and dies with
   `Invalid character in the sequence: /`. The operator now defaults to the
   first chain when `chains` is empty — keep that guard.
3. `fixed_positions` jsonl keys must be the **pdb file stem**, e.g.
   `{"VHH_6X18_N_1-126": {"N": [1,2,...]}}`; a custom key silently fixes nothing.
4. `design_index` 0 means "no design selected"; a design-stack input must use
   1..N.
5. MPNN writes a first record that is the input poly-Gly/glycine-rich sequence
   (`fixed_chains`, no `sample=`); parsers must skip records without `sample`.
