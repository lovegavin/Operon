"""Two independent installations per device under docs/protocol/{capsule,capsule-run}.md."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    driver = Path(os.environ.get("OPERONSI_EXCHANGE_DRIVER", here.parent))
    sys.path[:0] = [str(here), str(driver / "tests"), str(driver / "deps"), str(driver)]

from runtime_assets import supply_portable
from test_codex_library_graph_live import _application, _change
from test_codex_portable_peer_live import Initiator, TABLE_WHEEL, _release_sums
from test_codex_sync_recovery_live import _tables
from test_physical_delegation import _driver_files, _hardware
from test_public_case_matrix import (
    DATA_COMMIT, FILES, TASKS, TOLERANCE, _graphs, _hash, _produce, _raw, _receive, _write,
)


def _manifest(folder):
    files = {}
    for path in sorted(folder.rglob("*")):
        assert not path.is_symlink()
        if path.is_file():
            files[path.relative_to(folder).as_posix()] = _hash(path)
    return files


def _plan():
    return dict(inputs=FILES, commit=DATA_COMMIT, tasks=TASKS, tolerances=TOLERANCE,
                independent_repetitions=3, remote_delegations=0)


def _run(root, nonce, peer):
    assert __debug__ and re.fullmatch("[0-9a-f]{32}", nonce)
    platform = {"linux": "linux", "win32": "windows"}[sys.platform]
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    digest = os.environ["OPERONSI_TEST_INITIATOR_SHA256"]
    build = int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    assert _hash(archive) == digest
    name = "replay-" + platform if peer else platform
    dest = root / name
    dest.mkdir()
    _write(dest / "parameters.json", _plan())
    evidence = dict(nonce=nonce, machine=_hardware(), drivers=_driver_files(), build=build,
                    runner=_hash(Path(__file__)), start=datetime.now(timezone.utc).isoformat(),
                    peer_files=_manifest(peer) if peer else None, acceptance=False)
    if peer:
        assert (peer / "parameters.json").read_bytes().replace(b"\r\n", b"\n") == (
            dest / "parameters.json").read_bytes().replace(b"\r\n", b"\n")
        assert peer.name == ("windows" if platform == "linux" else "linux")
    with TemporaryDirectory() as scratch:
        prepare = Initiator if peer else _application
        app = prepare(Path(scratch), lambda *_: None)
        assert app.proof["mode"] == "portable" and app.proof["archive_sha256"] == digest
        assert app.proof["local_operators"] == 0 and not app.proof["host_python_on_path"]
        assert app.call("version")["build"] == build
        evidence.update(package=app.proof, installed={})
        if not peer:
            sums = _release_sums(archive.parent)
            for name in ("seed", "spatial"):
                wheel, = archive.parent.glob(f"operonsi_library-operonsi-{name}-*.whl")
                assert _hash(wheel) == sums[wheel.name]
                assert _change(app, "install", "--file", str(wheel))["digest"] == sums[wheel.name]
                evidence["installed"][wheel.name] = sums[wheel.name]
            app.call("logout")
            _tables(app, "install")
            evidence["installed"][TABLE_WHEEL] = sums[TABLE_WHEEL]
        app.login("owner", app.owner)
        try:
            supply_portable(app, Path(scratch))
        finally:
            app.call("logout")
        app.login("alice", app.analyst)
        try:
            assert app.call("analysis", "list") == {"capsules": [], "graphs": []}
            ids = []
            for task, graph in _graphs().items():
                raw = _raw(task)
                rows = _receive(app, dest, peer, task, graph, raw) if peer else _produce(app, dest, task, graph, raw)
                assert len(rows) == (3 if peer else 1)
                ids.extend(row["run"] for row in rows)
                print(platform, task, len(ids), flush=True)
            assert len(set(ids)) == len(TASKS) * (3 if peer else 1)
            history = app.call("analysis", "list")["capsules"]
            assert len(history) == len(TASKS)
            assert sorted(run for c in history for run in c["runs"]) == sorted(ids)
            assert not list((app.root / "data/analysis").glob("*/cache/*"))
            if peer:
                assert app.call("analysis", "discover")["operators"] == []
                assert evidence["peer_files"] == _manifest(peer)
            evidence.update(runs=ids, files=_manifest(dest), end=datetime.now(timezone.utc).isoformat())
        finally:
            app.call("logout")
    _write(root / (dest.name + ".json"), evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("nonce")
    parser.add_argument("--peer", type=Path)
    _run(**vars(parser.parse_args()))
