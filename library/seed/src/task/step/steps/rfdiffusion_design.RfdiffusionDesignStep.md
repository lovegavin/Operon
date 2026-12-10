# rfdiffusion_design

## Purpose

Diffusion-based binder or loop generation with RFdiffusion.

## Input / output

* input: optional structure `Form` (`structure_path` also accepted).
* output: designs `Form` `[design, atom, field]`, `info["designs"]`, `info["sequences"]`.

## Parameters

| name | default | meaning |
|---|---|---|
| `rfdiffusion_path` | hidden | repo dir with `scripts/run_inference.py` |
| `python_executable` | hidden | the RFdiffusion conda env python |
| `contigs` | required | e.g. `A1-100`, `50-80 A1-100,0`, `N1-96/8/N108-126 R29-139` |
| `num_designs` | 1 | per call |
| `design_index` | 0 | 1-based when input carries several designs |
| `hotspots` | "" | comma list, e.g. `B31,B33,B80` (chain+auth number) |
| `checkpoint` | "" | `…/models/Complex_beta_ckpt.pt` |
| `device` | auto | `cuda` needed for GPU admission |
| `timeout_seconds` | 3600 | subprocess timeout |

## Pitfalls

1. **Hotspots need the complex checkpoint.** `model_runners.py` selects
   `Complex_base_ckpt.pt` when `ppi.hotspot_res` is non-empty and that file does
   not exist in the release weights. The operator now refuses to run and tells
   you to pass `checkpoint=…/Complex_beta_ckpt.pt`.
2. The subprocess needs `PYTHONPATH=<rfdiffusion dir>` and
   `LD_LIBRARY_PATH=<dir>/env/lib` — otherwise
   `ModuleNotFoundError: No module named 'rfdiffusion'` or
   `ImportError: version 'CXXABI_1.3.9' not found`.
3. Hotspot residue numbers are **auth** numbering; verify against the staged PDB
   (mmCIF label numbering differs).
4. Designs are written to a per-job temp dir (`/tmp/...`). A following
   `PdbReader` must not read `/tmp`: stage the PDBs into the SSH workspace first,
   otherwise the engine resolves them as a local Windows temp path.
5. One card: run a single RFdiffusion process at a time; each extra process
   roughly doubles per-design wall time.
