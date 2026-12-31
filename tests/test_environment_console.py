"""Console output from an isolated environment must reach the job log."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

from operonsi import environments


def test_bridge_stdout_is_forwarded_to_the_console(tmp_path, monkeypatch):
    def execute(command, directory, python, paths, *, timeout, tools=None, cancel=None):
        Path(directory, 'result.json').write_text(
            json.dumps({'kind': 'none', 'export': {}, 'files': {}}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='[describe] form\n  shape:  (1, 2)\n', stderr='')

    monkeypatch.setattr(environments, '_execute', execute)
    console = io.StringIO()
    descriptor = {'entry_point': 'demo:Describe', 'id': 'describe', 'version': '1.0.0',
                  'inputs_arity': 0, 'resources': {}}
    form, export, tail = environments.run_step(
        descriptor, [], {}, Path('python'), console=console)
    assert '[describe] form' in console.getvalue()
    assert 'shape:  (1, 2)' in console.getvalue()
    assert form is None and export == {} and tail == ''
