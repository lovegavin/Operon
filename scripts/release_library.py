"""Build the library with an installed, released application, never checkout code.

Run with ``python -I scripts/release_library.py --output build/library``.
The application and library have independent versions and Git tag namespaces.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import platform
import zipfile

from packaging.version import Version

LEGACY_APPLICATION = False


def _bind_released_application():
    """Studio 3.1.0 ships the implementation as biopipe.*; newer builds as operonsi.*."""
    global LEGACY_APPLICATION
    import importlib.util
    import sys
    if importlib.util.find_spec("operonsi.library_bundle") is not None:
        return
    import biopipe
    import pkgutil
    LEGACY_APPLICATION = True
    sys.modules.setdefault('operonsi', biopipe)
    for info in pkgutil.walk_packages(biopipe.__path__, biopipe.__name__ + '.'):
        name = info.name
        try:
            module = __import__(name, fromlist=['*'])
        except ImportError:
            continue
        sys.modules.setdefault('operonsi.' + name.split('.', 1)[1], module)


_bind_released_application()


def configuration(root, tag=None):
    value = json.loads((root / 'library/release.json').read_text(encoding='utf-8'))
    for key in ('version', 'minimum_application', 'build_application'):
        if str(Version(value[key])) != value[key]:
            raise ValueError(f'{key} must be a canonical version')
    if value['minimum_application'] != value['build_application']:
        forward = os.environ.get('OPERONSI_FORWARD_MINIMUM') == '1'
        if not forward or Version(value['minimum_application']) <= Version(value['build_application']):
            raise ValueError('Build and verify with the minimum supported application')
        # Transitional release: the declared minimum application is not
        # released yet. The bundle is built and compatibility-tested with the
        # newest available application; the target application's acceptance
        # remains a separate release gate.
    if tag is not None and tag != 'library-v' + value['version']:
        raise ValueError('Library tag differs from library/release.json')
    return value


def released_application(root, config):
    import operonsi
    if not sys.flags.isolated:
        raise ValueError('Use python -I to exclude checkout and user Python paths')
    if Path(operonsi.__file__).resolve().parent == (root / 'operonsi').resolve():
        raise ValueError('Install the released application; do not build with the source checkout')
    if operonsi.__version__ != config['build_application']:
        raise ValueError(f"Expected released OperonSI {config['build_application']}; got {operonsi.__version__}")


def quickstart(root, output, version):
    """Package only the bilingual Quick Start documents; examples are shipped separately."""
    documents = [root / 'QUICKSTART.md', root / 'QUICKSTART.zh.md']
    missing = [str(path) for path in documents if not path.is_file()]
    if missing:
        raise FileNotFoundError('Quickstart documents are missing: ' + ', '.join(missing))
    sources = documents
    archive = output / f'OperonSI-Quickstart-v{version}.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for source in sources:
            target.write(source, source.relative_to(root).as_posix())
    return archive


def audit_archive(root, output, version):
    """Package the audit scripts and evidence next to the library release."""
    evidence = root / 'verification' / f'operator-audit-{version}'
    scripts = root / 'scripts' / 'operator_audit'
    report = root / 'docs' / 'verification' / f'operator-audit-{version}.md'
    if not evidence.is_dir():
        raise FileNotFoundError(f'Audit evidence is missing: {evidence}')
    if not report.is_file():
        raise FileNotFoundError(f'Audit report is missing: {report}')
    archive = output / f'OperonSI-Operator-Audit-v{version}.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        target.write(report, f'docs/verification/{report.name}')
        for source in sorted(scripts.glob('*.py')) + sorted(scripts.glob('*.md')):
            target.write(source, f'scripts/operator_audit/{source.name}')
        for source in sorted(evidence.rglob('*')):
            if source.is_file():
                target.write(source, 'verification/' + source.relative_to(root / 'verification').as_posix())
    return archive


def build(root, output, tag=None):
    config = configuration(root, tag)
    released_application(root, config)
    from operonsi.library_bundle import build_bundle, sha256
    legacy_only = LEGACY_APPLICATION
    source = root / 'library/seed'
    result = build_bundle(source if source.is_dir() else root, output, config['version'])
    path = Path(result['bundle'])
    # This is a transport compatibility bound, not an operator protocol change.
    # Released builders may have an older default bound than this library needs.
    temporary = path.with_suffix('.pending')
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == 'library.json':
                document = json.loads(data)
                document['minimum_application'] = config['minimum_application']
                data = json.dumps(document, indent=2).encode()
            target.writestr(item, data)
    temporary.replace(path)
    # The released v2.0.4 installer compares rebuilt wheel ZIP bytes. Its ZIP
    # metadata is OS-specific, so publish a native envelope for each platform.
    system = platform.system()
    if system not in {'Windows', 'Linux'}:
        raise ValueError('Official library bundles currently target Windows and Linux')
    native = path.with_name(f'OperonSI-Library-v{config["version"]}-{system}.operon-library.zip')
    legacy_native = native.with_name(f'BioPipe-Library-v{config["version"]}-{system}.biopipe-library.zip')
    if legacy_only:
        # Studio 3.1.0's UI accepts only the legacy envelope name.
        import shutil
        path.replace(native)
        shutil.copyfile(native, legacy_native)
        result['legacy_bundle'] = str(legacy_native)
    else:
        path.replace(native)
    path = native
    result['bundle'] = str(path)
    result.update(sha256=sha256(path), minimum_application=config['minimum_application'],
                  build_application=config['build_application'], tag='library-v' + config['version'])
    # 4.0.x published a Quickstart asset next to the library; keep assembling it
    # from the bilingual documents only; examples ship separately.
    archive = quickstart(root, output, config['version'])
    archive_sha256 = sha256(archive)
    result['quickstart'] = {'archive': str(archive), 'sha256': archive_sha256,
                            'bytes': archive.stat().st_size}
    audit = audit_archive(root, output, config['version'])
    audit_sha256 = sha256(audit)
    result['audit'] = {'archive': str(audit), 'sha256': audit_sha256,
                       'bytes': audit.stat().st_size}
    audit_lines = f"{audit_sha256}  {audit.name}\n"
    (output / f'SHA256SUMS-{system}.txt').write_text(
        f"{result['sha256']}  {path.name}\n"
        + (f"{sha256(legacy_native)}  {legacy_native.name}\n" if legacy_only else '')
        + f"{archive_sha256}  {archive.name}\n" + audit_lines, encoding='utf-8')
    (output / 'library-build.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tag')
    args = parser.parse_args()
    print(json.dumps(build(args.source.resolve(), args.output.resolve(), args.tag), indent=2))
