# Protocol freeze status (M1-0 gate)

Freeze version: **2.5** (owner sign-off 2026-12-10, decision D6). The design document
`docs/design/sandbox-capsule.md` and the five specifications below are signed together; any
edit to one of them requires a new freeze version and a new signature.

| Version | Design | CAPSULE | RECEIPT | SLOT-ABI | REMOTE | ASSET |
| --- | --- | --- | --- | --- | --- | --- |
| 2.5 | sandbox-capsule.md | CAPSULE-MANIFEST-v1.md | RECEIPT-STATE-v1.md | SLOT-ABI-v1.md | REMOTE-CAPSULE-v1.md | ASSET-MANIFEST-v1.md |

> Erratum (documented 2026-12-10, no design change): the design D6 wording still says revision
> "2.4" in two sentences; those sentences refer to the signed revision **2.5**. The design bytes
> are unchanged and remain covered by `APPROVAL-2.5.json` and `freeze.json`; this note is not a
> hash input and does not alter the freeze.

## Gate

`python scripts/check_protocol_status.py` must print `PASS protocol status 2.5` before M1 code
starts. It checks:

1. the design header states revision 2.5;
2. every protocol's status line says `frozen at 2.5`;
3. this file pins the 2.5 row;
4. every sha256 equals `docs/design/protocols/freeze.json`.

`--write` only recomputes `freeze.json` hashes. Signatures are a human step: a refresh without a
new owner sign-off recorded here is drift, and the gate cannot detect it (audit-code r2 P1-4).

## Change log

| Version | Change |
| --- | --- |
| 2.2 | Identity outside the capsule (plan hash, content digest observed); receipt events.log with prev chain, anchor epoch CAS and longest consistent prefix; effect begin/committed; segmented transfer. |
| 2.3 | SDK belongs to the slot (D11); capsule declares `protocol.required_sdk_sha256`; plan tree has no `sdk/`. |
| 2.5 | POOL→ASSET-MANIFEST rename; `executed_by` and run-level states in the receipt; transfer segment formula pinned; D14 embed-sdk deleted; M1-0 gate added. |
| 2.5 (re-approval) | Re-approved 2.5 over the 6.0 running-design revision (fixed root, admission order, boolean admission with compute-only ordering, commit b74fcf99f); protocol bytes unchanged. |
