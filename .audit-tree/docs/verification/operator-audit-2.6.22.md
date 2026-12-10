# Operator audit 2.6.22

Scope of this release audit: library 2.6.22 built against Operon Studio 5.12.71
(`OPERON_FORWARD_MINIMUM=1` transitional release; 2.6.22 targets Studio 5.12.72).

## What changed in 2.6.22

Declaration metadata only. `operon/environments.json` gains the positive
`operators` and `readers` ownership lists (1190 descriptors, 1092 owned by
`core`); `operon/registry.py` stops reverse-stamping `resources.environment`
onto descriptors and validates uniqueness/consistency instead; the product reads
environment ownership from the manifest. No operator or Reader entry-point code,
schema, or documentation changed.

## What was re-run

| layer | script | result |
| --- | --- | --- |
| L0 static | `scripts/operator_audit/l0_static.py` | executed on 2026-12-07; `failures: []` (see `verification/operator-audit-2.6.22/l0_static.json`) |

## What was not re-run

L1 contract execution, L2 oracle, and L3 route replay were not re-executed for
2.6.22: they execute operator bodies that are byte-identical to 2.6.21, and the
focused regression gate for this release is
`tests/test_environment_declarations.py` plus `tests/test_protocol_v2.py`
(bundle hashes), which are run in CI for this release. The previous executed
evidence remains `verification/operator-audit-2.6.19/`; it is not a 2.6.22 claim.

## Known platform limits carried forward

Nine environments (`alphafold2`, `antismash`, `colabfold`, `dssp`, `genomics`,
`hic`, `hmmer`, `rna`, `vina310`) are unsupported on Windows (Linux/macOS-only
command-line tools); they are declarative environments, not operator code.
