# Operator audit 2.6.23

Scope of this release audit: library 2.6.23 built against Operon Studio 5.12.78.

## What changed in 2.6.23

Resource-presence correctness, no operator or Reader entry-point code change.
`src/task/step/steps/_resources_common.py` now treats an existing **directory**
whose name appears in a resource's `expected_files` as present
(`_declared_entry`), in both `check_resource` and `resource_components`. A
declared directory (`pdb_mmcif/mmcif_files` for AlphaFold params, the OpenFold
checkout directory) previously measured as absent because the probe used
`Path.is_file()`, which kept those resources permanently `partial` even when the
server-side unit layout was complete. Operator inventory, declaration metadata
and Reader count are unchanged (1190 descriptors: 1079 operators, 111 readers).

## What was re-run

| layer | script | result |
| --- | --- | --- |
| L0 static | `scripts/operator_audit/l0_static.py` | executed on 2026-12-07; 1190/1190 PASS, `failures: []`, `manifest_errors: []` (see `verification/operator-audit-2.6.23/l0_static.json`) |

## What was not re-run

L1 contract execution, L2 oracle and L3 route replay were not re-executed for
2.6.23: the operator bodies and schemas are byte-identical to 2.6.22. The
focused regression gate for this release is `tests/test_resource_link.py`
(directory-presence case), `tests/test_resource_api.py` and
`tests/test_environment_declarations.py`.

## Known platform limits carried forward

- Windows cannot execute bioconda-only environments (`platforms: ['linux']`):
  alphafold2, antismash, colabfold, dssp, hic, rna, vina310 stay `unsupported`
  locally and are verified on the Linux server instead.
- Resources above 5 GB (AlphaFold AFDB parameters, ColabFold uniref30/envdb)
  are exercised on the server through declared unit links and light downloads.
