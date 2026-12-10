"""Executor-side run history (design 2.5 follow-up).

Progress and receipts are written by the executing tree into its own run history;
the capsule keeps only `control.json`. An owner tree reads verified deltas that are
filtered to the sandbox it owns, never another tree's history file.
"""

import json
import os
import time
import uuid
from pathlib import Path

from .capsule import receipt as _receipt


class RunHistoryError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def _inside(base, name):
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise RunHistoryError("run_id_invalid")
    return base / name


class RunHistory:
    """Append-only per-run event log owned by the executing tree."""

    def __init__(self, root):
        self.root = Path(root) / "data" / "history" / "runs"

    def run_dir(self, run_id):
        return _inside(self.root, run_id)

    def runs(self):
        if not self.root.is_dir():
            return []
        return sorted(entry.name for entry in self.root.iterdir() if entry.is_dir())

    def append(self, run_id, event, private_key):
        directory = self.run_dir(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        record = dict(event)
        record.setdefault("run_id", run_id)
        record.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        events = self.events(run_id, verify=False)
        record["seq"] = len(events) + 1
        record["prev_sha256"] = events[-1]["sha256"] if events else "0" * 64
        signed = _receipt.sign_event(record, private_key)
        path = directory / "events.log"
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(signed, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return signed

    def events(self, run_id, sandbox_id=None, verify=True):
        path = self.run_dir(run_id) / "events.log"
        if not path.is_file():
            return []
        lines = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                lines.append(json.loads(raw))
            except ValueError:
                break  # a trailing partial line is ignored
        if verify:
            lines = _receipt.verify_chain(lines)
        if sandbox_id is not None:
            lines = [line for line in lines if line.get("sandbox_id") == sandbox_id]
        return lines

    def stream(self, run_id, sandbox_id):
        """Only this sandbox's events; what an owner may receive over the network."""
        return _receipt.executor_stream(self.events(run_id), sandbox_id)


def new_run_id():
    return "run-" + uuid.uuid4().hex[:16]
