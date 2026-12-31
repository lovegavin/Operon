"""Reproduce Linux source-only evidence with local inputs. See docs/protocol/operator.md."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "tests/fixtures/source_linux_assets.json"
PIN = "f284adfb0e292e0af75e84f1043cf2b2b9c40a5348887ffc802c0eca09af36f2"
BOOTSTRAP = """
import sys
from pathlib import Path
assert sys.flags.isolated and sys.flags.no_site
assert sys.version.split()[0] == sys.argv.pop(1)
external = Path(sys.argv[1])
sys.path[:0] = sys.argv[1:4]
del sys.argv[1:4]
import pytest, scipy.stats, statsmodels.stats.power, pandas, numpy
for m in (pytest, scipy, statsmodels, pandas, numpy):
    assert Path(m.__file__).resolve().is_relative_to(external)
raise SystemExit(pytest.main())
"""


def _digest(file):
    return sha256(file.read_bytes()).hexdigest()


def _verified(path, pin):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f"Unexpected asset digest for {path.name}")
    return raw


def _extract(raw, target, prefix=""):
    count = 0
    with ZipFile(BytesIO(raw)) as archive:
        for member in archive.infolist():
            name = member.filename
            if member.is_dir() or not name.startswith(prefix):
                continue
            path = target / name
            if not path.resolve().is_relative_to(target) or "\\" in name or ".." in Path(name).parts:
                raise ValueError("Invalid member path")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(archive.read(member))
            count += 1
    if not count:
        raise ValueError("Empty archive selection")
    return count


def run(runtime, wheels, output):
    lock = json.loads(_verified(ASSETS, PIN))
    if platform.system().lower() + "-" + platform.machine() != lock["platform"]:
        raise ValueError("This pinned source environment needs Linux x86_64")
    tests = {file.relative_to(ROOT).as_posix(): _digest(file) for file in sorted((ROOT / "tests").glob("test_source_*.py"))
             if file.name == "test_source_regression_diagnostics.py" or
             "import isolated_runtime" in file.read_text(encoding="utf-8")}
    output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(prefix="source-replay-") as temp:
        directory = Path(temp).resolve()
        _extract(_verified(runtime, lock["runtime_sha256"]), directory, "linux/")
        binary = directory / "linux/bin/python3"
        _verified(binary, lock["executable_sha256"])
        binary.chmod(0o500)
        external = directory / "external"
        count = 0
        for name, pin in lock["wheels"].items():
            candidates = [path / name for path in wheels if (path / name).is_file()]
            if len(candidates) != 1:
                raise ValueError(f"Expected one local copy of {name}")
            count += _extract(_verified(candidates[0], pin), external)
        settings = dict(wheels=lock["wheels"], python=lock["version"], asset_sha256=lock["runtime_sha256"])
        env = dict(os.environ, OPERONSI_SOURCE_CHECK_INPUTS=json.dumps(settings), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
            env.pop(name, None)
        xml = output / "measurements.xml"
        argv = [str(binary), "-I", "-S", "-B", "-X", "utf8", "-c", BOOTSTRAP, lock["version"], str(external),
                str(ROOT / "tests"), str(ROOT), "-q", "--continue-on-collection-errors", "-rs", "--tb=short",
                "-p", "no:cacheprovider", "-o", "junit_family=legacy", "--junitxml=" + str(xml), *tests]
        result = subprocess.run(argv, cwd=ROOT, env=env, check=False)
        manifest = dict(acceptance=False, scope="Source units only", tests=tests, python=_digest(binary),
                        script_sha256=_digest(Path(__file__)), asset_files=count, lock_sha256=PIN,
                        wheels=lock["wheels"], runtime_sha256=lock["runtime_sha256"],
                        public_inputs_supplied=bool(env.get("OPERONSI_PUBLIC_INPUTS")),
                        classical_r_supplied=bool(env.get("OPERONSI_CLASSICAL_R")),
                        junit_sha256=_digest(xml) if xml.exists() else None, exit_code=result.returncode)
        with (output / "run.json").open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
        return result.returncode


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--runtime", type=Path, required=True)
    cli.add_argument("--wheels", type=Path, required=True, action="append")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    raise SystemExit(run(args.runtime, args.wheels, args.output.resolve()))
