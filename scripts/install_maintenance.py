"""Verify a Setup-owned runtime and resolve its new, isolated profile."""
import argparse
from contextlib import redirect_stdout
import faulthandler
import importlib
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from operonsi.installation import isolated_root

# 6.0 writes the locator at the application root while this script ships inside
# a version tree; resolve both layouts so the same check runs during an upgrade.
ROOT = isolated_root(PROJECT) or PROJECT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, help='Optional report copy for command-line diagnostics')
    parser.add_argument('--trace-stalls', action='store_true', help='Record Python stacks if inspection stalls')
    args = parser.parse_args()
    from src.web.profile import resolve_profile
    from src.web.storage import atomic_json
    report = {'schema_version': 1, 'status': 'ready', 'issues': []}
    if args.trace_stalls:
        faulthandler.dump_traceback_later(30, repeat=True)
    try:
        if not (ROOT / 'operonsi-install.json').is_file():
            raise ValueError('Setup installation identity is missing.')
        if sys.version_info < (3, 11):
            raise RuntimeError('OperonSI requires Python 3.11 or later.')
        runtime_python = Path(sys.executable).resolve()
        expected = {
            (PROJECT / 'runtime/python/python.exe').resolve(),
            (ROOT / 'runtime/python/python.exe').resolve(),
        }
        if runtime_python not in expected:
            raise RuntimeError('Setup must use the runtime inside the new installation.')
        from operonsi.runtime import CORE_MODULES
        for module in CORE_MODULES:
            print('[OperonSI setup] Checking ' + module, file=sys.stderr, flush=True)
            with redirect_stdout(sys.stderr):
                importlib.import_module(module)
        profile = resolve_profile(ROOT)
        # A retried install adopts the app-owned profile left behind by the failed
        # attempt; refusing here is what made every rerun fail with "profile exists".
        report['profile'] = profile.as_dict()
        report['profile_adopted'] = profile.profile_dir.exists()
    except Exception as error:
        report.update(status='blocked', issues=[{'type': type(error).__name__, 'message': str(error)}])
    finally:
        if args.trace_stalls:
            faulthandler.cancel_dump_traceback_later()
    report['runtime'] = {'python': sys.executable, 'version': sys.version.split()[0]}
    # The native installer owns its log directory. Return the small report over
    # stdout so a child-specific filesystem denial cannot stall installation.
    print(json.dumps(report, ensure_ascii=False), flush=True)
    if args.report:
        atomic_json(args.report.resolve(), report)
    return 2 if report['status'] == 'blocked' else 0


if __name__ == '__main__':
    raise SystemExit(main())
