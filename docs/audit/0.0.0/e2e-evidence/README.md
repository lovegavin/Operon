# Recorded E2E trials (evidence index)

Every round starts from a clean install on both sides and is recorded as
frames + GIF (see `screen/recording.json` for the hash manifest). The exact
driver code used for each round is archived under `code/` (m08210).

| round | scope | recording | transcript | driver code |
|---|---|---|---|---|
| `ui-round1/` | Studio v0 in a browser (Playwright, 17 steps) | `screen/` | `transcript/*.txt` | `code/` |
| `cli-round1/` | installed CLI on Windows + Linux over SSH | `screen/` | `transcript/cli-transcript.txt` + platform packages | `code/` (SHA256SUMS) |
| `mcp-round1/` | MCP stdio client on Windows + Linux | `screen/` | `transcript/mcp-transcript-*.jsonl` | `code/` (SHA256SUMS) |

## CLI round 1 driver (`cli-round1/code/`, 11 files)

```
fdc23466645df5f1af96b1ec3adf2a8f79325981d986a150e9be8b5da98a964d  build_desktop.ps1
d8121105ebca982999e5aa8a7d33a3cede96a13bb35c699ad42cfc5865e91e69  build_platform_packages.py
5ad4acda261f11bf45284ce414456c7b3a4fd2664f8b7882ffc8fb1a71e4e620  demo_cli.ps1
de7c6c9641ba6e9b0aa7dbe54d914d2a5ca47a615f6b308edd6299d200c38fb4  demo_mcp.ps1
b6c4ca32f803b85461adf9a47a49e6341b6b286facec5e0ae307d50127f03ca3  demo_trial.ps1
917850749034f8201d73527186c40f3c0e17cf1696c117a17061742185c8dd30  install.ps1
62355312ec18ea39ac82bc39612e7a0fcaf490f677aff27471edb35540db9444  install_server.py
f39d828761dfc3d92c426b0893da66098f61d8b0aa987e6e8034180a2118ecab  open_igv_handoff.ps1
5adda8d192a5d72ab3109d9b4a7a13ad9650f6439a53bd2c833a437c1fff2e70  record_screen.py
b360a1421dc1da4908776b223bead8c144de4e8a453f1b677cfa62108ceb8caa  run_cli_e2e.py
6e4ab17773dd400171bdd07b5c3ce2ed92e6a83860fc20d795e26569920be5eb  verify_microsoft_signature.ps1
```

Reproduce with `python scripts/run_cli_e2e.py` (writes the same layout).
