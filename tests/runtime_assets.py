"""Real isolated runtime fixtures for docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi.assets import blob_store
from operonsi.capsules import python_runtime
from scripts import build_operator_runtime


def runtime_path():
    configured = os.getenv("OPERONSI_TEST_OPERATOR_RUNTIME")
    if configured:
        path = Path(configured)
    elif directory := os.getenv("OPERONSI_TEST_LIBRARY_DIR"):
        path = Path(directory) / build_operator_runtime.FILENAME
    else:
        pytest.skip("Set OPERONSI_TEST_OPERATOR_RUNTIME to the independently built operator ZIP")
    assert path.stat().st_size == build_operator_runtime.SIZE
    assert sha256(path.read_bytes()).hexdigest() == build_operator_runtime.SHA256
    return path


def stage_runtime(workspace):
    """Stage verified bytes in a test administrator's workspace before plan deployment."""
    workspace.mkdir(parents=True, exist_ok=True)
    target = workspace / build_operator_runtime.FILENAME
    with target.open("xb") as stream:
        stream.write(runtime_path().read_bytes())
    return target


def install(data):
    """Explicitly provision the declared independent asset on one test root."""
    receipt = blob_store.add_asset(data, str(runtime_path()))
    assert receipt["blob_present"] and receipt["sha256"] == build_operator_runtime.SHA256
    return receipt


def supply_portable(app, tmp_path):
    """Add the separate release artifact via an authenticated owner's CLI."""
    from test_codex_portable_peer_live import _release_sums

    folder = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).resolve().parent
    assert sha256((folder / "SHA256SUMS.txt").read_bytes()).hexdigest() == os.environ["OPERONSI_TEST_SUMS_SHA256"]
    runtime = folder / build_operator_runtime.FILENAME
    digest = build_operator_runtime.SHA256
    assert _release_sums(folder)[runtime.name] == digest == sha256(runtime.read_bytes()).hexdigest()
    assert not app.call("asset", "list")["receipt"]["detail"]["store"]
    request = tmp_path / "operator-runtime.json"
    with request.open("x", encoding="utf-8") as stream:
        json.dump({"file": str(runtime)}, stream)
    receipt = app.call("asset", "add", "--file", str(request))["receipt"]["detail"]
    assert receipt["sha256"] == digest and receipt["size"] == build_operator_runtime.SIZE
    stored, = app.call("asset", "list")["receipt"]["detail"]["store"]
    assert stored["sha256"] == digest and stored["blob_present"]
    app.proof["runtime_sha256"] = digest
    return digest


def declare(metadata, asset, version, payload):
    metadata["python_runtime"] = {"asset": asset, "version": version}
    metadata["environment"].append(asset)
    metadata["assets"].append(dict(id=asset, mount=asset + ".zip", required=True, kind="file",
                                   selector={"sha256": sha256(payload).hexdigest(), "min_bytes": len(payload),
                                             "max_bytes": len(payload)}))


def archive(version):
    key = "OPERONSI_TEST_CPYTHON_" + version.replace(".", "")
    if not os.environ.get(key):
        pytest.skip(f"{key} and its SHA256 are needed for the real runtime pair")
    data = Path(os.environ[key]).read_bytes()
    assert sha256(data).hexdigest() == os.environ[key + "_SHA256"]
    return data


def prepare(directory, metadata, source):
    runtime = archive("3.12")
    declare(metadata, "cpython", "3.12", runtime)
    (directory / "cpython.zip").write_bytes(runtime)
    env = {"HOME": str(directory), "TMPDIR": str(directory)}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    python_runtime.prepare(metadata, env, source, 30)
    return env


def select_links(document):
    """Simulate a user choosing existing workspace files, without modifying the official originals."""
    from copy import deepcopy

    edited = deepcopy(document)
    for item, entry in zip(edited["source"]["files"], edited["entries"], strict=True):
        assert item["id"] == entry["id"]
        assert len(entry["sources"]) >= 2 and all(s["kind"] == "https" for s in entry["sources"])
        entry["sources"].insert(0, {"kind": "local", "mode": "hardlink", "path": item["mount"]})
    return edited
