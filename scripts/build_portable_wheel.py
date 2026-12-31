"""Build one stamped Studio wheel for every portable target, or check packaged builds."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from operonsi.version import release_stamp
from scripts.build_portable import _publish, build_stamp, verify_build


def build_wheel(out: Path, build: int = release_stamp()) -> dict:
    stamp = build_stamp(build)
    with tempfile.TemporaryDirectory(prefix="operonsi-wheel-") as temporary:
        stage = Path(temporary).resolve()
        for name in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
            shutil.copyfile(ROOT / name, stage / name)
        ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "*.egg-info", "build", "dist", "__build__.py")
        for name in ("operonsi", "operonsi_sdk", "operonsi_library_builder", "src", "THIRD_PARTY_NOTICES"):
            shutil.copytree(ROOT / name, stage / name, ignore=ignore)
        (stage / "operonsi/__build__.py").write_bytes(stamp)
        dist = stage / "dist"
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", dist],
                       cwd=stage, stdout=sys.stderr, check=True, timeout=120)
        wheel, = dist.glob("operonsi_studio-*-py3-none-any.whl")
        member = verify_build(wheel, build)
        out.mkdir(parents=True, exist_ok=True)
        row = _publish(out, {wheel.name: wheel.read_bytes()})[wheel.name]
        return {"wheel": str(out / wheel.name), "build": build, "build_member": member, **row}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=int, default=release_stamp(), help="override the version stamp for historical packages")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="output directory for the application wheel")
    action.add_argument("--check", type=Path, nargs="+", help="read build identity from each wheel, ZIP or tar.gz")
    args = parser.parse_args()
    if args.check:
        report = {"build": args.build, "verified": {str(p): verify_build(p, args.build) for p in args.check}}
    else:
        report = build_wheel(args.out, args.build)
    print(json.dumps(report))
