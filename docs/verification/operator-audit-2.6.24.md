# Operator audit 2.6.24

Scope of this release audit: library 2.6.24 built against Operon Studio 5.12.78.

## What changed in 2.6.24

Resource-manifest correctness, no operator or Reader entry-point code change.

* `proteinmpnn` published a mixed unit layout in 2.6.23: the download entry
  wrote `ProteinMPNN/vanilla_model_weights/v_48_020.pt` while the unit declared
  `vanilla_model_weights/v_48_020.pt`, and the operator's `proteinmpnn_layout`
  helper requires the weight file next to `protein_mpnn_run.py` under one
  checkout root. The manifest now uses the single layout
  `<root>/protein_mpnn_run.py` + `<root>/vanilla_model_weights/`.
* `alphafold2_code` declares `link_only: true`: the resource has no downloadable
  files by design (the operator links a checkout), so `POST /download` answers
  `409` with `has no downloadable files` instead of behaving like a partial
  download.
* `Resource.from_entry` carries the new `link_only` declaration, and
  `GET /api/resources` publishes `link_only` / `download_supported` next to
  `downloads` so a client can tell the two cases apart without trial and error.

Operator inventory, declaration metadata and Reader count are unchanged
(1190 descriptors: 1079 operators, 111 readers).

## What was re-run

| layer | script | result |
| --- | --- | --- |
| L0 static | `scripts/operator_audit/l0_static.py` | executed on 2026-12-08; 1190/1190 PASS, `failures: []`, `manifest_errors: []` (see `verification/operator-audit-2.6.24/l0_summary.json`) |

## What was not re-run

L1 contract execution, L2 oracle and L3 route replay were not re-executed for
2.6.24: the operator bodies and schemas are byte-identical to 2.6.23. The
focused regression gate for this release is `tests/test_resource_api.py` and
`tests/test_resource_link.py` (presence/reconciliation cases).
