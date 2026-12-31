"""Print the pip / CUDA wheel index catalog with this host's measured latency.

The catalog lives in ``operonsi/environment_install.py`` (``PIP_INDEX_CATALOG`` and
``CUDA_INDEX_CATALOG``) because the installer needs it without a network round
trip.  This script renders the same data as a table or JSON so the record can be
inspected, diffed and archived: every official and mirror path, the probe
endpoint used for it, whether it answered, its latency and its rank.

Usage::

    python scripts/export_index_catalog.py                 # table
    python scripts/export_index_catalog.py --json out.json # machine readable
    python scripts/export_index_catalog.py --no-probe      # paths only
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from operonsi import environment_install as install  # noqa: E402

# One representative torch version per CUDA tag the installer knows about.
_VERSIONS = ('2.3.1', '2.4.1', '2.6.0', '2.7.1', '2.8.0')


def _skip_probes() -> None:
    install._probe_index = lambda url, timeout=install.PIP_PROBE_SECONDS: None  # type: ignore[assignment]
    install._probe_cuda = lambda url: None  # type: ignore[assignment]


def pip_rows() -> list[dict]:
    return install.pip_index_catalog()


def cuda_rows() -> list[dict]:
    rows = []
    seen: set[str] = set()
    for version in _VERSIONS:
        tag = install._cuda_tag_for(version)
        if tag is None or tag in seen:
            continue
        seen.add(tag)
        order = install._cuda_index_order(version, None)
        position = {url: rank for rank, url in enumerate(order)}
        for name, root in install.CUDA_INDEX_CATALOG:
            url = f"{root.rstrip('/')}/{tag}"
            latency = install._CUDA_PROBES.get(url)
            rows.append({
                'tag': tag,
                'name': name,
                'index_url': url,
                'probe_url': f"{url.rstrip('/')}/",
                'reachable': latency is not None,
                'latency_ms': None if latency is None else round(latency * 1000),
                'rank': position.get(url),
            })
        rows.sort(key=lambda row: (row['tag'], row['rank'] is None,
                                   row['rank'] if row['rank'] is not None else 0))
    return rows


def declared_envs() -> list[dict]:
    import json as _json
    seed = ROOT / 'library' / 'seed' / 'operonsi' / 'environments.json'
    data = _json.loads(seed.read_text(encoding='utf-8'))
    entries = data.get('environments', data)
    rows = []
    for name, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        index = str(entry.get('torch_index_url') or '')
        if not index and not entry.get('torch_cuda') and not entry.get('torch_cpu'):
            continue
        rows.append({'environment': name, 'torch_version': entry.get('torch_version'),
                     'torch_cuda': bool(entry.get('torch_cuda')),
                     'torch_index_url': index or None})
    rows.sort(key=lambda row: row['environment'])
    return rows


def _table(rows: list[dict], columns: tuple[str, ...]) -> str:
    widths = {column: max([len(column)] + [len(str(row.get(column) or '')) for row in rows])
              for column in columns}
    lines = ['  '.join(column.ljust(widths[column]) for column in columns).rstrip()]
    lines.append('  '.join('-' * widths[column] for column in columns))
    for row in rows:
        lines.append('  '.join(str(row.get(column) or '').ljust(widths[column])
                               for column in columns).rstrip())
    return '\n'.join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', type=Path, default=None,
                        help='write the whole catalog to this file')
    parser.add_argument('--no-probe', action='store_true',
                        help='do not make network requests; ranks stay unresolved')
    args = parser.parse_args()
    if args.no_probe:
        _skip_probes()
    report = {
        'source_of_truth': 'operonsi/environment_install.py:PIP_INDEX_CATALOG, CUDA_INDEX_CATALOG',
        'pypi': pip_rows(),
        'cuda': cuda_rows(),
        'environments': declared_envs(),
    }
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'catalog written to {args.json} ({len(report["pypi"])} pip, '
              f'{len(report["cuda"])} cuda rows)')
    print()
    print('PyPI indexes (official first, mirrors probed per host):')
    print(_table(report['pypi'], ('rank', 'name', 'index_url', 'probe_url',
                                  'reachable', 'latency_ms')))
    print()
    print('CUDA wheel roots (per version tag):')
    print(_table(report['cuda'], ('tag', 'name', 'index_url', 'probe_url',
                                  'reachable', 'latency_ms')))
    print()
    print('Environments that declare a torch source:')
    print(_table(report['environments'], ('environment', 'torch_version', 'torch_cuda',
                                          'torch_index_url')))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
