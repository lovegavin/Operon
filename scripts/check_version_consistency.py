"""Guards the one release version every artifact declares.

The release is only correct when the Python package, the frontend bundle, the
desktop host, the installer and the packaged payload all carry the same
version.   is the source of truth; every other declaration is
checked against it, including the manifest the packaging step writes.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_VERSION = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
_CSHARP_VERSION = re.compile(r'<Version>([^<]+)</Version>')


def read_pyproject_version(root: Path) -> str:
    match = _VERSION.search((root / 'pyproject.toml').read_text(encoding='utf-8'))
    if not match:
        raise SystemExit('pyproject.toml does not declare a version')
    return match.group(1)


def read_package_version(root: Path) -> str:
    return json.loads((root / 'frontend' / 'package.json').read_text(encoding='utf-8'))['version']


def read_csharp_version(path: Path) -> str:
    match = _CSHARP_VERSION.search(path.read_text(encoding='utf-8'))
    if not match:
        raise SystemExit(f'{path} does not declare a Version property')
    return match.group(1).strip()


def read_manifest_version(path: Path) -> str:
    payload = json.loads(path.read_text(encoding='utf-8'))
    version = payload.get('version')
    if not version:
        raise SystemExit(f'{path} does not declare a version')
    return str(version)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--manifest', type=Path,
                        help='package-manifest.json written by the packaging step')
    args = parser.parse_args(argv)
    root = Path(args.root)
    declared = read_pyproject_version(root)
    sources: list[tuple[str, str]] = [
        ('pyproject.toml', declared),
        ('frontend/package.json', read_package_version(root)),
        ('desktop/OperonStudio.csproj', read_csharp_version(root / 'desktop' / 'OperonStudio.csproj')),
        ('installer/OperonSetup.csproj', read_csharp_version(root / 'installer' / 'OperonSetup.csproj')),
    ]
    if args.manifest:
        sources.append((str(args.manifest), read_manifest_version(args.manifest)))
    mismatched = [f'{name}={version}' for name, version in sources if version != declared]
    if mismatched:
        print(f'version mismatch: pyproject.toml={declared} ' + ' '.join(mismatched))
        return 1
    print(f'version consistent: {declared} ({", ".join(name for name, _ in sources)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
