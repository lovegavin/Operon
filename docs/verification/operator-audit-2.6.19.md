# Operator audit for library 2.6.19

Scope: L0 static audit only. This bundle exists solely to verify the
`checkm_quality_parse` column-alias fix on real GTDB metadata; it is not a
published release. L1-L3 runtime audits remain the public release gate.

- `l0_static.py`: 1190 descriptors (1079 operators, 111 readers), 0 failures.
- Change under test: `numeric_any` alias lookup in `_b59_common.py` and
  `checkm_quality_parse` accepting `checkm_completeness` / `checkm2_completeness`
  (GTDB ar53 r232 column names); descriptor version 1.0.0 -> 1.0.1.
