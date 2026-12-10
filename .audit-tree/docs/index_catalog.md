# Package index catalog

Operon installs isolated environments from public package indexes. Regional PyPI
mirrors lag, drop pinned wheels and serve CPU builds where a CUDA wheel was
declared, so the installer does not trust the interpreter configuration
(`pip.ini`, `PIP_INDEX_URL`) and does not hard-code a single mirror either.
Instead it carries a catalog of every known index, probes each one from the host
that runs the install, and tries them by measured latency with the official
index always present as the last resort.

## Source of truth

The catalog lives with the installer because it is needed without a network
round trip:

| Constant | File | Content |
| --- | --- | --- |
| `PIP_INDEX_CATALOG` | `operon/environment_install.py` | 10 `(name, index_url)` rows: the official PyPI index and nine mirrors |
| `CUDA_INDEX_CATALOG` | `operon/environment_install.py` | 4 `(name, root_url)` CUDA wheel roots: official `download.pytorch.org/whl` and three mirrors |
| `CUDA_INDEX_TAGS` (`_cuda_tag_for`) | `operon/environment_install.py` | torch version to CUDA tag: 2.3 to `cu121`, 2.4-2.6 to `cu124`, 2.7 to `cu126`, 2.8-2.9 to `cu128` |
| `_probe_url` / `_probe_cuda` | `operon/environment_install.py` | probe endpoints: `<index>/pip/` and `<root>/<tag>/` |

`OPERON_PIP_INDEX` is the only supported override (air-gapped hosts); when it is
set, probes are skipped and that index plus the official one are used.

## Probe rules

* One `HEAD` request per path, 3 second timeout (`PIP_PROBE_SECONDS`).
* Reachable paths are ordered by measured time to first byte; the official index
  is appended when it did not answer, so it is never absent from the attempt
  list.
* Unreachable paths stay in the catalog with `reachable: false` and
  `latency_ms: null`; they are skipped at install time, not deleted.
* Results are cached for the life of the installer process: one environment
  resolves several times and must not re-probe each time.
* A declared `torch_index_url` that serves CUDA wheels is tried before the
  probed CUDA order; a declared mirror that does not serve CUDA wheels is
  skipped with a log line instead of being attempted, because a CPU wheel from
  that mirror is exactly the failure this catalog exists to prevent.

## Inspect the catalog

```bash
python scripts/export_index_catalog.py                       # table with this host's latency
python scripts/export_index_catalog.py --json catalog.json    # machine readable record
python scripts/export_index_catalog.py --no-probe             # paths only, no network
```

The JSON has three sections: `pypi` (name, index_url, probe_url, reachable,
latency_ms, rank), `cuda` (same plus `tag`), and `environments` (every
environment that declares `torch_version`, `torch_cuda` or `torch_index_url`).

## Measured example (2026-12-03, this workstation)

PyPI indexes, fastest first:

| rank | name | index_url | latency_ms |
| --- | --- | --- | --- |
| 0 | aliyun | https://mirrors.aliyun.com/pypi/simple | 93 |
| 1 | ustc | https://mirrors.ustc.edu.cn/pypi/simple | 94 |
| 2 | tencent | https://mirrors.cloud.tencent.com/pypi/simple | 313 |
| 3 | pypi | https://pypi.org/simple | 391 |
| 4 | netease | https://mirrors.163.com/pypi/simple | 484 |
| 5 | pythonhosted | https://pypi.python.org/simple | 500 |
| 6 | douban | https://pypi.doubanio.com/simple | 547 |
| - | tuna | https://pypi.tuna.tsinghua.edu.cn/simple | unreachable |
| - | huawei | https://repo.huaweicloud.com/repository/pypi/simple | unreachable |
| - | bfsu | https://mirrors.bfsu.edu.cn/pypi/web/simple | unreachable |

CUDA roots answered for `cu121`, `cu124`, `cu126` and `cu128`: `aliyun`,
`sjtu` and `pytorch` (aliyun 78-156 ms, sjtu 110-172 ms, pytorch 609-1891 ms);
`bfsu` did not answer. The CUDA attempt list still ends with the official index.

## Changing the catalog

Edit the constants in `operon/environment_install.py`, update the tables above by
re-running the export command, and record the change in the FIXLOG. The
regression tests `tests/test_fix_090_index_probe.py` assert the invariants: the
official index is first in the table and always last in an attempt list, every
row has a probe endpoint, unreachable rows are retained, and probes run once per
process.
