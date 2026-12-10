# r9-env-01 — torch wheel never downloads (index → download-r2 TLS)

- Round/step: r9 / S4 (environment preparation), 2026-12-08 10:45–12:55
- Owner: lead; reviewer: release-guard

## 1. Expected vs actual

Expected: `POST /api/environments/prepare {names:["core"]}` reaches `ready` in
minutes; torch is installed from the declared index and the environment probes
import successfully.
Actual: `progress.detail` stays at `Downloading torch-2.15.0%2Bcpu-...whl` /
`Downloading torch-2.3.1%2Bcu121-...whl (2423.5 MB)`; bytes grew 30–100 KB/s or
0 B for >30 min; parent `python -m pip` kept sockets ESTABLISHED, no error.

## 2. Minimal reproduction

1. `POST /api/environments/prepare {"names":["core"]}` on clean-r9.
2. `GET /api/environments` → `core.progress.detail` repeats the torch line for
   >10 min; `bytes` flat.
3. From the runtime: `python -m pip download torch --index-url
   https://download.pytorch.org/whl/cpu -d <tmp>` prints the same line and stays
   at 0 B; `curl -L` on the wheel URL succeeds at 2.6–9 MB/s.

## 3. Logic-chain localisation

- Chain 4.3 (`environment_install.prepare` → `_install_torch`).
- `torch_cpu: true` hard-codes `https://download.pytorch.org/whl/cpu`; the index
  page resolves wheels to `download-r2.pytorch.org`, whose TLS handshake times
  out from this host (`curl --resolve … 104.18.8.52` 36 KB/s, urllib TLS
  timeout). `download.pytorch.org` itself (CloudFront) is fast.
- `CUDA_INDEX_CATALOG` mirrors (aliyun/sjtu/bfsu) were reachable but throttled
  to ~90 KB/s; not a code bug.

## 4. Root-cause class

Environment (network/CDN), not a product defect. However the product makes it
undiagnosable: no per-download progress, no timeout/retry message, and
`torch_cpu` has no configurable index (unlike `torch_cuda`’s catalog).

## 5. Mitigation applied (environmental, not a code change)

- Pre-download wheels into `D:\OperonBuild\wheels` (torch 2.3.1+cu121 /
  2.6.0+cu124 / 2.15.0+cpu + sympy/networkx/filelock/jinja2/fsspec/
  typing-extensions/setuptools/mpmath/MarkupSafe) and set
  `OPERON_WHEELHOUSE` for the installed copy only (`_install_torch` first
  attempt `--no-index --find-links`). This is **not** part of the released
  package; it is recorded as local mitigation in rounds.md.
- The first attempt failed because only the torch wheel (not its dependencies)
  was in the wheelhouse → pip fell back to the index; fixed by adding the
  dependency wheels (12 files total).

## 6. Why it looked like the “same bug twice”

- r6/r7 episodes were two different causes: (a) WFP hijacking python traffic to
  the dead `127.0.0.1:12650`, (b) this CDN/TLS issue. Both surfaced as
  “Downloading torch … 0 B”, so a reader of the log sees one repeated bug.
- Process fix: every repeat now requires this document to be updated with the
  new minimal reproduction and the previous mitigation’s result; if the same
  reproduction is still present after a claimed fix, the previous fix is marked
  “did not hold” and escalated to release-guard.

## 7. Verdict

`environment` — mitigation holds locally; product improvement candidate
(configurable cpu index + explicit timeout) is out of scope for 2.6.24.
