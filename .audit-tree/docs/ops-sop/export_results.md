---
id: export_results
kind: operator
title: Export results
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.export_results:ExportResultsStep
category: data
env: core
verified_verdict: careful
sop_version: 1
verified_jobs:
  - exec-27980eb31c28448f809b024a9a86971b
  - exec-e4cd9f6ab15947deaae0d80895f86e89
  - exec-a84c5ce4362d4f6b96493da065291fe3
  - exec-f51eef9c4c684da9b9f350b28e3938f3
  - exec-09531cb6eb1444088bd8721bac3aa9ba
  - exec-c9724da4f1274ce9b78a0064c63be8e5
  - exec-aeb2bb198a884d7bbc0bf0d87d3edebb
  - exec-4a0f04861418439b932519bb6381333a
  - exec-02e7a2675aa04866a7a4b40c2f6ca36c
  - exec-fe1e3c147cb94dd79f6b607e765d1947
  - exec-02ec0e8470724335ab54fa824b960964
verified_tasks:
  - T01-IL7Ra
  - T02-GLP1R-ACTIVATE-VHH
updated: 2026-11-29
---

# export_results - the terminal sink of a workflow

## 0. Contract

`export_results` is the sink node: it accepts any number of inputs (`inputs_arity: "*"`), and for each
one it either re-emits the producer's native file unchanged (a "native passthrough") or converts the
in-memory Form to a file. It emits a 0-D file Form whose `info.representation` is `"exported_files"` and
whose files live under `exports/<hex>/`. It has no numeric output, so it must be the last node of a
branch; a figure-only operator such as `kaplan_meier` cannot feed it at all.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `export_results` |
| kind | `operator` |
| title | `Export results` |
| version | `1.0.0` (library implementation version `1.0.4`) |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.export_results:ExportResultsStep` |
| canonical source | `library/seed/src/task/step/steps/export_results.py` |
| provider | `operon-core` |
| category | `data` |
| environment | `core` |
| declared dependencies | `numpy>=1.24`, `h5py>=3.8`, `biopython>=1.81` |
| optional dependency | `hictkpy>=1.4,<2` for `hic`/`cool` only |

The operator's own description states the design intent: it accepts any number of inputs and exports
every one of them, so one sink can terminate several branches at once
(`library/seed/src/task/step/steps/export_results.py:127-139`).

## 2. Ports, forms and metadata

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | contract `{"kind": ["form", "file"]}`; axes are whatever the producer emits (`ndim` 0..n) | inherited from the producer | `form` or native `file` | yes - arity `"*"` but at least one | `Step 'export_results' accepts any number of inputs but got none` (`src/task/runner.py:215-225`) |
| out | 0-D (`ndim: 0`), `kind: file` | none | `form`, numeric `false`, `info.representation = "exported_files"`, `info_open: true` | produced automatically | none - a sink's report is the step export JSON |

Because `inputs_arity` is `"*"`, a single node can absorb several producers: the reference run exports
seven files from a three-input node in one pass, with per-input roles namespaced `in1_`, `in2_`, `in3_`
(`library/seed/src/task/step/steps/export_results.py:192-195,227-229`). The graph cap on ports still
applies (20), so at most twenty producers can reach one sink.

Info written on the output Form:

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `representation` | contract | yes | constant `"exported_files"` |
| `formats` | operator | yes | `{role: canonical format}` for every exported file |
| `source` | operator | yes | producer name(s) whose native files were reused |
| `requested_format` | operator | yes | the value of `format` after canonicalisation |
| `reused_roles` | operator | no | roles that were linked in place rather than copied |
| `conversion` | operator | no | conversion provenance carried from the producer |

The exported file paths are recorded in the FileArtifact roles (`data`, optional `metadata`) and the
step report also carries `bytes` (`library/seed/src/task/step/steps/export_results.py:202-210`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `format` | string | `auto` | `auto`, `native`, `csv`, `tsv`, `npy`, `fasta`, `pdb`, `cif`, `hic`, `cool`, `genbank`, `bed`, `bedgraph`, `graphml`, `newick` | no | target format; `auto` picks `csv` for 2-D data and `npy` otherwise; `native` and `pdb`/`cif` force passthrough | `export_results: unsupported format <x>` for a format that has no writer |
| `filename` | string | `""` | plain portable basename, no separators, no `.`/`..`, no trailing dot, no Windows device names | no | output stem; a full name is `<stem>.<ext>`, with no stem the name is `result` | `export_results: filename must be a plain portable basename` |
| `include_labels` | boolean | `true` | - | no | CSV/TSV: writes a header of axis labels and prefixes each row with its row label | none - ignored by every non-tabular format |
| `buffer_mb` | number | `1` | `> 0` | no | NPY streaming chunk size (`buffer_mb * 1024**2` bytes per block) | schema `exclusiveMinimum` |
| `resolution` | integer | none | `>= 1` | no | contact-map bin size in bp for `hic`/`cool` | `Contact export needs a positive integer resolution` |
| `chrom_sizes` | object | none | `{chromosome: integer >= 1}` | no | full chromosome lengths for contact export | `Contact export needs full chrom_sizes; window endpoints are not chromosome lengths` |
| `assembly` | string | `""` | free text | no | genome-build label written into GenBank/bed metadata | none |
| `topology` | string | `linear` | `linear` or `circular` | no | GenBank topology annotation | schema enum |
| `value_column` | integer | `0` | `>= 0` | no | which matrix column becomes the bedGraph value | `bedGraph value_column is outside the matrix` |
| `directed` | boolean | `false` | - | no | GraphML edge direction | none |
| `output` | string | node id | any unique graph name | no | registration name for the file Form | `输出名称 'X' 重复或为空，请为它设置独立名称。` (`operon/planning/graph_compiler.py:147-148`) |

`additionalProperties: false`, and `output` is not in the schema: the graph compiler removes
`output_parameter` before validating parameters and re-adds the name afterwards
(`operon/planning/graph_compiler.py:135-143`). That is why `output` is accepted even though a strict
validator would reject it.

### format

Canonicalisation is case-insensitive and tolerates a leading dot; aliases are folded
(`library/seed/src/task/step/steps/export_results.py:19-23`):

| alias | canonical |
| --- | --- |
| `fa`, `faa`, `fna` | `fasta` |
| `mmcif` | `cif` |
| `gb`, `gbk`, `gbff` | `genbank` |
| `nwk`, `new` | `newick` |

There is **no `json` format**. JSON appears only as the `<stem>.metadata.json` conversion sidecar, and
`pdb`/`cif` are passthrough-only: they are never converted from a Form, so they need the producer's
native file.

### filename

The guard rejects path separators (both POSIX and Windows), `.`, `..`, a trailing dot, Windows reserved
device names and the characters `<>:"/\|?*` plus control codes
(`library/seed/src/task/step/steps/export_results.py:177-180`). With several inputs the stem is suffixed
per input (`_in1`, `_in2`, ...) or by the sanitised producer name
(`:189`, `_suffix` at `:217-224`).

### include_labels

Only `write_table` reads it: CSV/TSV get a header row `[axis0, *labels(axis1)]` and, when true, a first
column holding the axis-0 label of each row (`library/seed/src/task/step/steps/export_results.py:88-97`).
For NPY, FASTA and the domain formats the parameter has no effect.

## 4. Code logic

1. `run()` reads `ctx.step_params`, canonicalises `format` and sanitises `filename`
   (`library/seed/src/task/step/steps/export_results.py:173-180`).
2. The engine-injected `_input_names` list is read (`:182`); it is written by the runner and must never
   be authored in a graph (`AGENTS.md`).
3. A fresh directory `exports/<uuid4 hex>` is created and `multiple = len(inputs) > 1` decides role
   namespacing (`:183-195`).
4. For each input, `_export_value` (`:231-311`) is the core: a native `FileArtifact` is validated and its
   roles are turned into result files (`:234-238`); otherwise the producer's native file is looked up
   through `native_results` (`:34-67`), which walks `ctx.artifacts["exports"]` backwards and attributes
   files by producer name and by role overlap (`:63-66`).
5. Native handling: a matching file is reused in place when it already lives inside the task output and
   no filename or multi-input naming forces a copy; otherwise it is copied through a `.part` file and
   atomically renamed (`:254-266`). Missing files are skipped with a step error naming them (`:250`).
6. Conversion: with no native match and a non-passthrough format, the target extension comes from a
   fixed map (`:273-275`) and the writer is dispatched by format (`:281-299`).
7. Each input contributes roles `data` plus an optional `metadata` JSON when a conversion record exists
   (`:303-307`), and the FileArtifact plus report are assembled (`:202-214`).

Writers in the same package: `write_table` (`:88-97`), `write_array` (`:75-85`), `write_fasta`
(`:100-121`), contact writers in `library/seed/src/task/step/steps/_export_contacts.py` and domain
writers in `library/seed/src/task/step/steps/_export_domain.py` (GenBank, BED/bedGraph, GraphML,
Newick).

## 5. Mathematics: format and dimension coercion

This operator has no statistical content; its "mathematics" is a deterministic coercion algebra. State
it explicitly, because the failure modes are all about the chosen rule.

### 5.1 Format resolution

```
requested = canonical(format)                       # strip '.', lower-case, fold aliases
native    = files attributed to the producer by native_results()
matched   = native                       if requested in {auto, native}
          = {f in native : canonical(f.format) == requested}   otherwise
convertible = requested not in {auto, native, pdb, cif}   or  input is a Form with a writer
target    = matched[0]                    if matched
          = requested                     otherwise
```

Rules that follow from this and are worth memorising:

1. `auto` prefers the native file when one exists, so "export what the producer produced" is the
   default, not "export a converted copy".
2. `pdb`, `cif` and `native` are **passthrough-only**: if no native file can be attributed, the node
   raises instead of fabricating one (`library/seed/src/task/step/steps/export_results.py:270-271`).
3. `csv`/`tsv` request a conversion, which drops any native file even if one exists.
4. `hic`/`cool` prefer the native `.hic`/`.cool` file and fall back to converting a Form.

### 5.2 Dimensional coercion

```
actual = ('csv' if data.ndim == 2 else 'npy')   when requested == 'auto'
extension = {fasta: 'fasta', csv: 'csv', tsv: 'tsv', npy: 'npy', hic: 'hic',
             cool: 'cool', genbank: 'gbk', bed: 'bed', bedgraph: 'bedgraph',
             graphml: 'graphml', newick: 'nwk'}[actual]
```

The tabular rule is absolute: `write_table` raises unless `form.data.ndim == 2`
(`library/seed/src/task/step/steps/export_results.py:89-90`), so a 1-D statistics vector must be
reshaped or exported as NPY. NPY keeps the dtype and shape verbatim: the header is written with
`write_array_header_2_0`, `fortran_order` is `False`, and the body is streamed with
`np.nditer(external_loop)` chunks of `buffer_mb * 1024**2` bytes (`:75-85`). Object arrays are refused
outright as unsafe.

### 5.3 Naming algebra

```
stem(input_i) = filename                      if single input
              = filename + suffix(input_i)    if multiple inputs and filename != ""
              = ""                            otherwise, in which case the native name is kept
target        = exports/<hex>/ (stem or "result") + "." + extension
roles         = {data} ∪ {metadata if conversion}
```

For a single native match the original file name (including compound suffixes such as `.pdb.gz`) is
kept; with several matches per input each file becomes `<stem>-<original name>`
(`library/seed/src/task/step/steps/export_results.py:259`, `native_suffix` at `:26-31`). Collisions
between two inputs are avoided by the `in1_`/`in2_` role namespacing, not by a numeric suffix on the
path.

### 5.4 Information-preservation rules

| conversion | what is preserved | what is lost |
| --- | --- | --- |
| Form to CSV/TSV | values, axis labels (via `include_labels`), dtype downcast to text | NaN is written as `nan`; float formatting is lossy |
| Form to NPY | dtype, shape, byte order, exact values | labels are not stored in the array |
| Form to FASTA | `info.sequences` character strings, 80-column wrapping, chain split as `|chain=<i>` | all numeric data and axis labels |
| Form to GenBank | sequence, coordinates from `axis_info`, topology/assembly annotations | non-sequence columns |
| Form to BED/bedGraph | intervals and one value column | every other column |
| Form to GraphML/Newick | adjacency or tree topology from `info` | node attributes beyond labels |
| native passthrough | the producer's bytes, byte for byte | nothing - which is why it is preferred |

### 5.5 Assumptions

| assumption | consequence of violation |
| --- | --- |
| the producer ran in the same task | native attribution fails; `no matching original ... file` |
| 2-D data for CSV/TSV | step error |
| `info.sequences` aligned with axis 0 for FASTA | step error, or sequence/first-axis mismatch error |
| `axis_info` aligned with axis 0 for metadata exports | `Export metadata must be explicitly aligned with the first axis in axis_info` |
| raw counts for contact maps | contact writers refuse balanced/log values |
| a positive `resolution` and full `chrom_sizes` | contact export errors |

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| at least one input | `accepts any number of inputs but got none` |
| producer executed in the same task | native files cannot be attributed |
| 2-D data for `csv`/`tsv` | hard error |
| plain basename for `filename` | hard error |
| format has a writer or a native file | hard error |
| single input per sink when relying on the native name | per-input suffixes appear |
| `format: auto` with a native file available | SILENT: the native file wins and no conversion happens |
| `format: auto` with 2-D data and no native file | SILENT: `csv` is chosen, the extension follows the dimension |
| `include_labels` on a non-tabular format | SILENT: ignored by NPY, FASTA and the domain writers |
| several inputs sharing one `filename` | SILENT: stems are suffixed `_in1`, `_in2`... or by the sanitised producer name |
| native file already inside the task output, single input, no `filename` | SILENT: reused in place, recorded in `reused_roles` instead of copied |
| a branch with no sink | the branch still runs, but nothing is written to `exports/`; the step report is the only trace |
| a figure-only producer wired into the sink | graph error `报告和图片节点没有可传递的 Form 输出。` |
| `output` unique in the graph | duplicate-name graph error |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `Step 'export_results' accepts any number of inputs but got none` | sink with no incoming edge | wire at least one producer |
| `export_results: filename must be a plain portable basename` | separators, `..`, device name or illegal characters | pass a bare stem |
| `export_results: CSV/TSV requires two dimensions; use NPY or reshape explicitly` | 1-D statistics to `csv` | use `npy` or reshape upstream |
| `export_results: object arrays cannot be exported as safe NPY` | an object-dtype Form | convert to a numeric array first |
| `export_results: unsupported format <x>` | a format with no writer | pick a listed format |
| `export_results: no matching original pdb file; keep the producer and export in one task or supply a FileArtifact` | `pdb`/`cif`/`native` with no native file | run the producer in the same task, or export a Form format |
| `export_results: native file no longer exists: <name>` | producer file deleted between steps | rerun the producer |
| `export_results: producer report escapes the task output` | corrupted producer record | rerun the task |
| `export_results: FASTA needs info.sequences aligned with the first axis` | FASTA export from a matrix without sequences | export `csv`/`npy` instead, or attach sequences upstream |
| `export_results: sequence contains unsupported FASTA characters` | characters outside `[A-Za-z*.-]` | clean the sequences |
| `export_results: format 'hic'/'cool' requires the optional hictkpy package (hictkpy>=1.4,<2); CSV, FASTA and PDB exports do not` | contact export without hictkpy | export CSV or install hictkpy |
| `Export metadata must be explicitly aligned with the first axis in axis_info: ...` | missing `axis_info` | align metadata with axis 0 |
| `BED/bedGraph export needs coordinate_system=0-based-half-open` | wrong coordinate convention | declare half-open 0-based coordinates |
| `GraphML export requires a square matrix with representation=adjacency` | non-adjacency input | export the adjacency matrix |
| `Newick export requires a complete tree in info.newick; a distance matrix is not a tree` | distance matrix to `newick` | supply a tree |
| `Contact export needs finite nonnegative integer raw counts (at most 2^24 per pixel); balanced/log/OE values cannot be converted to counts` | normalised contact matrix | export raw counts |
| `输出名称 'X' 重复或为空，请为它设置独立名称。` | two nodes share `output` | rename one |
| `报告和图片节点没有可传递的 Form 输出。` | figure node wired onward | keep figure nodes terminal |

## 7. Complexity and resources

Let `B` be the total bytes to write, `n` the number of exported files and `k` the number of inputs
(`k <= 20`).

| phase | cost |
| --- | --- |
| native attribution | `O(#producer records * #roles)` per input, negligible |
| native copy | `O(B)` streamed through a `.part` file, constant memory |
| NPY write | `O(B)` with an explicit buffer of `buffer_mb` MiB |
| CSV/TSV write | `O(cells)` formatting, one row at a time |
| FASTA/GenBank/BED/GraphML/Newick | `O(model size)` string assembly |
| contact export | `O(bins^2)` with a 32 MiB working buffer |

Memory estimate (`estimate_memory`): `buffer + sum(len(labels) * 128) + max(last_dim) * 128`, plus
32 MiB for contact formats, with a floor of 64 KiB (`library/seed/src/task/step/steps/export_results.py:141-171`).
The copy path is streaming, so peak RSS does not grow with file size; conversion paths materialise the
whole string, which is the practical limit for multi-hundred-megabyte FASTA or GenBank output.

## 8. Environment and dependencies

| item | value |
| --- | --- |
| environment | `core` |
| declared dependencies | `numpy>=1.24`, `h5py>=3.8`, `biopython>=1.81` |
| optional dependency | `hictkpy>=1.4,<2` (contact formats only; absent is a clean step error) |
| other imports | standard library only |
| preparation | none |

`h5py` is what lets a `.cool`/`.mcool` source be read without loading the matrix; `biopython` is used
by the GenBank/FASTA writers. Neither is needed for CSV/TSV/NPY.

## 9. Recommended usage

The sink terminates a branch; its input is whichever node produces the artifact you want to keep. The
reference task exports a fold result as PDB and, in the same node, four designed PDBs and a FASTA
(`T01-IL7Ra`, step `s8`), and the three-input variant produced seven files in one `exports/<hex>/`.

```json
{
  "schema_version": 2,
  "name": "export-demo",
  "base_dir": ".",
  "nodes": [
    {"id": "clinical", "kind": "source", "operator": null, "title": "clinical",
     "position": {"x": 70.0, "y": 100.0}, "params": {}, "context_params": {},
     "source": {"reader": "TsvReader", "path": "input/clinical.tsv",
                "dims": ["sample", "feature"], "labels": {"feature": "builtin"},
                "args": {"header": true, "reader": "csv", "sep": "\t"}},
     "input_count": 1, "route": null},
    {"id": "cox_1", "kind": "operator", "operator": "cox_regression", "title": "Cox",
     "position": {"x": 360.0, "y": 100.0}, "params": {
        "time_label": "OS_Time_nature2012",
        "event_label": "OS_event_nature2012",
        "covariates": ["Age_at_Initial_Pathologic_Diagnosis_nature2012"],
        "output": "cox_result"},
     "context_params": {}, "source": null, "input_count": 1, "route": null},
    {"id": "export_2", "kind": "operator", "operator": "export_results", "title": "export",
     "position": {"x": 650.0, "y": 100.0}, "params": {
        "format": "csv", "filename": "cox_estimates", "include_labels": true,
        "output": "cox_table"},
     "context_params": {}, "source": null, "input_count": 1, "route": null}
  ],
  "edges": [
    {"id": "clinical-cox_1-0", "source": "clinical", "target": "cox_1",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null},
    {"id": "cox_1-export_2-0", "source": "cox_1", "target": "export_2",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null}
  ],
  "memory": {"enabled": false}, "params": {}, "runtime": {}
}
```

Proving jobs: `exec-27980eb31c28448f809b024a9a86971b` and ten more listed in the front matter, across
`T01-IL7Ra` and `T02-GLP1R-ACTIVATE-VHH`.

| do | don't |
| --- | --- |
| put the sink in the same task as its producer | export a file produced by an earlier task |
| use `format: auto` when in doubt | force `csv` on a 1-D statistics vector |
| give a bare `filename` stem | pass `../out/x` or an absolute drive path |
| wire all branch outputs into one sink when they belong together | leave an important branch unsunk |
| use `native` for byte-exact pass-through | expect `json` as a format |
| terminate figure nodes at themselves | wire `kaplan_meier` into the sink |

## 10. Pitfalls

1. **No CSV appeared for a Kaplan-Meier node.** Symptom: waiting forever for a table. Root cause:
   `kaplan_meier` is figure-only (`output.mode: none`) and cannot feed the sink; the figures land under
   `figures/`. Fix: read the PNG/PDF/SVG, and export data from an operator that emits a Form.
2. **`CSV/TSV requires two dimensions`.** Symptom: 1-D statistics fail. Root cause: `write_table`
   demands `ndim == 2` (`library/seed/src/task/step/steps/export_results.py:89-90`). Fix: `npy` or a
   reshape upstream.
3. **`no matching original pdb file`.** Symptom: PDB export of a predicted structure fails. Root cause:
   `pdb` is passthrough-only and the producer is not in this task (`:270-271`). Fix: keep the producer
   and the sink in one task.
4. **Duplicate output name.** Symptom: graph compile error in Chinese. Root cause: the sink's `output`
   collides with another node's. Fix: unique names.
5. **Seven files where one was expected.** Symptom: `exports/<hex>/` holds one file per input plus
   metadata JSONs. Root cause: arity `*` exports every input, and role names are namespaced `in1_`...
   (`:192-195`). Fix: one sink per group, or accept the namespacing.
6. **Byte size differs after "copy".** Symptom: a re-encoded file. Root cause: the node fell back to a
   conversion because the native file was not attributable. Fix: check `info.reused_roles` /
   `info.formats`; the reused files are byte-identical.
7. **Nothing under `exports/`.** Symptom: run succeeds but no files. Root cause: the branch has no sink,
   or the sink is in a different stage that did not run. Fix: add the sink to the producing branch.

## 11. Pre-submit checklist

- [ ] every branch that matters ends in an `export_results` node.
- [ ] the sink is in the same task as its producers.
- [ ] `format` is compatible with the data dimensions (`csv`/`tsv` only for 2-D).
- [ ] `filename` is a bare stem, unique per sink if several sinks write into one directory.
- [ ] `include_labels` chosen deliberately for tabular output.
- [ ] for contact formats: `resolution` and full `chrom_sizes` supplied, and hictkpy available.
- [ ] `output` unique in the graph.
- [ ] figure-only nodes are terminal, not wired into the sink.

## 12. Evidence

| evidence | value |
| --- | --- |
| descriptor | `docs/ops-sop/_generated/descriptors/export_results.json` |
| registered source | `docs/ops-sop/_generated/sources/export_results.py`; canonical `library/seed/src/task/step/steps/export_results.py` |
| format aliases | `library/seed/src/task/step/steps/export_results.py:19-23` |
| native attribution | `library/seed/src/task/step/steps/export_results.py:34-67` |
| table dimensionality guard | `library/seed/src/task/step/steps/export_results.py:88-97` |
| filename guard | `library/seed/src/task/step/steps/export_results.py:177-180` |
| extension map | `library/seed/src/task/step/steps/export_results.py:273-275` |
| duplicate name guard | `operon/planning/graph_compiler.py:147-148` |
| verifying jobs | 11 ids listed in the front matter, tasks `T01-IL7Ra` (step `s5`, `s8`) and `T02-GLP1R-ACTIVATE-VHH` (step `s8`) |
| observed output | `T01` step `s8`: one sink with 3 inputs wrote 7 files under `exports/<hex>/`; fold PDB `t01_complex_fold_s5.pdb` = 332343 bytes |

Not verifiable from this checkout: the exported file contents of those jobs (no run directories are
present) and the exact `hictkpy` build, since contact formats were not exercised by the verified runs.
