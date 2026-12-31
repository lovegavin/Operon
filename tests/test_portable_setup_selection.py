"""Check setup selection using the two shipped Python modules in an isolated portable install."""

import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from test_codex_portable_peer_live import Initiator, _release_sums


PROBE = '''
import json, sys
from pathlib import Path
from types import SimpleNamespace
from operonsi import github_release as gh, updates
from operonsi.__build__ import BUILD

doc = json.load(sys.stdin)
sources = {}
for module in (gh, updates):
    path = Path(module.__file__).resolve()
    assert path.is_relative_to(Path(sys.prefix).resolve())
    sources[path.name] = gh.file_digest(path)
release = gh.Release(tag="local-verification", assets=tuple(
    gh.Asset(name, "", sha256=digest) for name, digest in doc.items()))
matrix = {}
for platform in ("windows", "linux", "darwin"):
    for arch in ("x86", "x64", "arm64"):
        asset = updates._platform_setup_asset(release, SimpleNamespace(platform=platform, arch=arch))
        matrix[platform + "/" + arch] = asset.name if asset else None
print(json.dumps(dict(build=BUILD, host=gh.current_platform(), sources=sources, matrix=matrix,
                      platforms={a.name: a.platform for a in release.assets})))
'''


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE"), reason="Requires pinned portable files")
def test_setup_selection_in_the_portable_interpreter(tmp_path, record_property):
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    folder = archive.resolve().parent
    digest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    assert hashlib.sha256((folder / "SHA256SUMS.txt").read_bytes()).hexdigest() == digest
    pins = _release_sums(folder)
    assert pins[archive.name] == os.environ["OPERONSI_TEST_INITIATOR_SHA256"]
    for name, pin in pins.items():
        with (folder / name).open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == pin
    setup, = [name for name in pins if name.endswith("-setup-windows-x86_64.exe")]
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["host_python_on_path"] is False
    result = subprocess.run([app.host[0], "-I", "-B", "-X", "utf8", "-c", PROBE],
                            cwd=app.cwd, env=app.env, input=json.dumps(pins).encode(),
                            capture_output=True, check=True, timeout=30)
    data = json.loads(result.stdout)
    assert data["build"] == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    assert data["host"] == ["windows" if os.name == "nt" else "linux", "x64"]
    assert data["platforms"][archive.name] == data["host"]
    assert data["platforms"][setup] == ["windows", "x64"]
    assert data["matrix"] == {p + "/" + a: setup if (p, a) == ("windows", "x64") else None
                              for p in ("linux", "windows", "darwin") for a in ("x64", "x86", "arm64")}
    source = Path(__file__).resolve().parents[1] / "operonsi"
    assert data["sources"] == {n: hashlib.sha256((source / n).read_bytes()).hexdigest()
                               for n in ("github_release.py", "updates.py")}
    record_property("setup_selection", json.dumps(dict(
        data, acceptance=False, sums_sha256=digest, package=app.proof, setup_sha256=pins[setup])))
