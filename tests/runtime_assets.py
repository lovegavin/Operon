"""Real isolated runtime fixtures for docs/protocol/capsule-run.md."""

from hashlib import sha256
import os
from pathlib import Path

import pytest

from operon.assets import blob_store
from operon.capsules import python_runtime
from scripts import build_operator_runtime


def runtime_path():
    configured = os.getenv("OPERON_TEST_OPERATOR_RUNTIME")
    if configured:
        path = Path(configured)
    elif directory := os.getenv("OPERON_TEST_LIBRARY_DIR"):
        path = Path(directory) / build_operator_runtime.FILENAME
    else:
        pytest.skip("Set OPERON_TEST_OPERATOR_RUNTIME to the independently built operator ZIP")
    assert path.stat().st_size == build_operator_runtime.SIZE
    assert sha256(path.read_bytes()).hexdigest() == build_operator_runtime.SHA256
    return path


def install(data):
    """Explicitly provision the declared independent asset on one test root."""
    receipt = blob_store.add_asset(data, str(runtime_path()))
    assert receipt["blob_present"] and receipt["sha256"] == build_operator_runtime.SHA256
    return receipt


def declare(metadata, asset, version, payload):
    metadata["python_runtime"] = {"asset": asset, "version": version}
    metadata["environment"].append(asset)
    metadata["assets"].append(dict(id=asset, mount=asset + ".zip", required=True, kind="file",
                                   selector={"sha256": sha256(payload).hexdigest(), "min_bytes": len(payload),
                                             "max_bytes": len(payload)}))


def archive(version):
    key = "OPERON_TEST_CPYTHON_" + version.replace(".", "")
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
