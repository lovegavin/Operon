<!-- operon:generated -->
# prs_af_filter

## Purpose

> Filter harmonised PRS weights by genotype MAF and missingness.

## Inputs and outputs

Kind: `operator`. Operator ID: `prs_af_filter`.
Input count: `2`.
Read the structured `contracts` section before connecting nodes. It includes
the accepted data types, dimension constraints and output propagation rule.

## Parameter guidance

The adjacent parameter JSON owns defaults, valid choices, ranges and required
fields. Request the generated `parameters` section and `parameters_schema` for
the exact interface; do not infer parameter names from prose.
Saved routes keep their own parameter values independently of current defaults.

## Interpretation

Check output metadata and labels before downstream analysis. The declared output
contract describes the representation; it does not establish biological validity
or statistical assumptions for a particular dataset.

## Runtime environment

Runs in the shared Operon interpreter.

## Limitations

Declared memory modes: full. Operon retains the existing planner, disk-backed
inputs and emergency spill behavior; full-mode operators still require their
declared working set. This generated reference has not been independently
scientifically reviewed.

## Examples

Use the registry to discover compatible Readers and validate a complete workflow
before execution. This generated page does not claim an executable scientific
example. Add a tested example and replace this generated page with authored
guidance when extending this operator.

## Source

Implementation: `src/task/step/steps/prs_af_filter.py` (`PrsAfFilterStep`).

## Output columns

The output Form keeps all variants that pass both filters (MAF and missing rate), with one
row per retained variant and four statistic columns:

- `weight` - the harmonised PRS weight (column name from `weight_label`);
- `maf` - minor-allele frequency from the genotype dosages, `min(af, 1 - af)`;
- `missing_rate` - fraction of samples whose dosage is missing (`1 - n_called / n_samples`);
- `drop_reason` - numeric filter code, `0` = kept. The full per-input-variant audit
  (including dropped variants and its string reasons) is carried in
  `info['variants']`, and the code map is `info['drop_reason_codes']`.

The retained variant set is unchanged: only variants that pass both thresholds appear as
rows, so an independent MAF filter still reproduces the same set exactly.
