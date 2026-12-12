# 0.0.0 trial E2E evidence (three interfaces, clean deployments)

Rule: each interface runs on its own clean Windows root and clean Linux root; every
round archives the exact driver code under `code/`; the
UI round is screen-recorded, the CLI round keeps a transcript with exit codes, the
MCP round keeps the JSON-RPC transcript plus token receipts. Large recordings stay
in the workspace (not committed); this index records paths, sizes and SHA-256.

## ui-round1 (2026-12-13, build 40) — complete

| item | value |
|---|---|
| evidence dir | `docs/audit/0.0.0/e2e-evidence/ui-round1/` |
| recording | `screen/recording.gif`, 87 frames, 93 s, sha256 `fb5b94b839b5b645011294b199e76ec2b33324a15cd7890d7e5a2a7c37b134ff` |
| recording manifest | `screen/recording.json` (frame hashes, cadence) |
| captures | `captures/01-downloads-repo.png` … `captures/15-receipts-after-command.png` |
| Windows root | `C:\OperonTrial\root-40` (created by `install_server.py install`, data/1 marker) |
| Linux root | `~/operon-40` on `ssh -p 2222 gavin@localhost`, installed from `operon-0.0.0-40-linux-x86_64.tar.gz` |
| packages | `downloads/operon-0.0.0-40-windows-x86_64.zip` sha256 `f61df976…677e`; `downloads/operon-0.0.0-40-linux-x86_64.tar.gz` sha256 `ffbababc…f787` |
| steps | `README.md` (step log with timings, result excerpts and capture hashes) |

## cli-round1 (2026-12-13, build 40) — complete

| item | value |
|---|---|
| evidence dir | `docs/audit/0.0.0/e2e-evidence/cli-round1/` |
| recording | `screen/recording.gif`, 486 frames, 271 s, sha256 `4baa5c8146d1e33f4a28eee5f7ac7d9eb199e4f59c9b69e180041409854b9b70` |
| recording manifest | `screen/recording.json` (frame hashes, cadence) |
| transcript | `transcript/cli-transcript.txt`, sha256 `f2de59d95bb73419d3db379be96a51e128f93c76e24a432bf7d133612ed406bb` (all exit codes 0) |
| packages | `transcript/operon-0.0.0-40-windows-x86_64.zip` sha256 `f61df976…677e`; `operon-0.0.0-40-linux-x86_64.tar.gz` sha256 `ffbababc…f787` |
| driver code | `code/` — `demo_cli.ps1`, `run_cli_e2e.py`, `record_screen.py`, `build_platform_packages.py`, `install_server.py` + `SHA256SUMS` (m08210) |
| Windows root | `C:\OperonTrial\root-40-cli` (clean install, data/1 marker) |
| Linux root | `~/operon-40-cli` on `ssh -p 2222 gavin@localhost` (clean install) |
| steps | 17 (install → bootstrap → login → version/host/audit/operator/graph/mailbox/receipt) |

## mcp-round1 (2026-12-13, builds 40–41) — complete

| item | value |
|---|---|
| evidence dir | `docs/audit/0.0.0/e2e-evidence/mcp-round1/` |
| recording | `screen/recording.gif`, 522 frames, 288.4 s, sha256 `7a1044f6801a1f60ca6497b3e95efaec9a5903544d5152fbe7dd01ff947e656d` (build 41 rerun) |
| recording manifest | `screen/recording.json` |
| transcripts | `transcript/mcp-transcript.jsonl` sha256 `b386812697355997b046730a4dd7215c230697314178c5fa67f64e42496109e6`; `mcp-transcript-linux.jsonl` sha256 `4cc102e6c19e43692bb95ae12930a6a21016aeee439ec8b6581c2bdf8a4d0949`; console `db989342e6515136bb9d0b44196736a3e0b8764c062f1ee859cf6b9d03df627d` |
| driver code | `code/` — `demo_mcp.ps1`, `mcp_walkthrough.py`, `run_mcp_e2e.py`, recorder/installer + `SHA256SUMS` (m08210) |
| agent dialogue | `agent-dialogue/dialogue.md` + `dialogue.jsonl` (build 40 finding) and `dialogue-after-fix.*` (build 41 replay) — subagent-driven MCP session (m08210) |
| Windows root | `C:\OperonTrial\root-41-mcp` (clean install) |
| Linux root | `~/operon-41-mcp` on `ssh -p 2222 gavin@localhost` (clean install) |
| steps | initialize/tools.list + 8 tool calls per side (stdio JSON-RPC), 0 error events, `MCP-OK` on both sides |

Build 40 produced the `version__version` anomaly (argv duplicated a verbless
family); build 41 fixes `operon/mcp_server.py::_run_cli` and reruns this round,
where the version tool returns build 41. The pre-fix subagent dialogue stays as
the finding; the post-fix dialogue is the replay on build 41.
