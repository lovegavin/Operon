# Gate 41

Run after the MCP adapter fix (`_run_cli` no longer duplicates a verbless
family: `version.version` now invokes `version`, not `version version`).

Command (focused gate, three batches, from the repository checkout):

```
python -m pytest -q -p no:cacheprovider <batch files>   # batch1.log
python -m pytest -q -p no:cacheprovider <batch files>   # batch2.log
python -m pytest -q -p no:cacheprovider <batch files>   # batch3.log
```

| batch | result | log |
| --- | --- | --- |
| 1 | 97 passed (163.37s) | `batch1.log` |
| 2 | 88 passed, 1 warning (52.69s) | `batch2.log` |
| 3 | 83 passed, 2 skipped, 1 warning (373.57s) | `batch3.log` |

Totals: 268 passed, 2 skipped, rc 0.

Generated artifacts for this build:

```
e416592013bd7c9a88e3adf2f5ae38a959c0b17a661455629dde848d8873ce44  operon-0.0.0-41.zip
d0e2b7311bd8f9b8a6f4694151841b6163c5e9e7e27d1495dd83f19a389d5f6a  studio-0.0.0-41.zip
e4511a1ea72a0914e831e1f92abdaba372937ddf594f105e52196f222ba73738  operon_library-operon-seed-0.0.0-py3-none-any.whl
52ae41d85e3c10513b18bd17e6d15bdcb296a7eb129c4012d2206af2eff47ab4  operon-0.0.0-41-windows-x86_64.zip
90e9ac2931cd2bef9073c23c3dc5b0b5f0ec15db23740fe2f090e48c3ed4aed9  operon-0.0.0-41-linux-x86_64.tar.gz
```

## E2E

`python scripts/e2e_0_0_0.py` — 55 checks passed, rc 0 (log `e2e.log`).

## Installed smoke

Linux `install_server.py install --install-root /tmp/op-i41 --source
.release/operon-0.0.0-41.zip`; `/tmp/op-i41/bin/operon version --json` reports
`build 41`, product `0.0.0`, 18 protocols.
