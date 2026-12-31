"""The standalone pool adapter is separate from the active root catalog."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest

from operonsi.pool_service import PoolClient

ROOT = Path(__file__).resolve().parents[1]
POOL_CLI = [sys.executable, "-B", "-c", "from operonsi.cli import main; main()", "pool"]


@pytest.mark.parametrize("action", ["serve", "status", "submit", "stop"])
def test_pool_is_not_exposed_as_a_root_command(tmp_path, action):
    root = tmp_path / "root"
    result = subprocess.run([sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "--json", "pool", action],
                            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=15)
    assert result.returncode != 0 and json.loads(result.stderr)["error"]["code"] == "unknown_command"
    assert not (root / "data" / "pool").exists()


def test_pool_submit_is_rejected_before_opening_a_graph_or_contacting_a_pool(tmp_path):
    blocked = subprocess.run(
        [*POOL_CLI, "submit", "--workspace", str(tmp_path), "--file", str(tmp_path / "missing.json"),
         "--request-id", "old-request"], cwd=ROOT,
        env={k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")},
        capture_output=True, text=True, timeout=15)
    assert blocked.returncode == 2 and not blocked.stdout
    assert json.loads(blocked.stderr)["error"]["code"] == "capsule_required"
    assert not list(tmp_path.iterdir())


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def test_pool_serve_cli_and_status_client(tmp_path):
    workspace = tmp_path / 'workspace'; workspace.mkdir()
    (workspace / 'input.csv').write_text('a,b\n1,2\n', encoding='utf-8')
    code = tmp_path / 'code'; (code / 'scripts').mkdir(parents=True)
    (code / 'scripts/run.py').write_text('import json,sys\nfrom pathlib import Path\nt=Path(sys.argv[1]); (t/"output").mkdir(); (t/"output/run_summary.json").write_text(json.dumps({"status":"complete"}))\n')
    config = {
        'root': str(tmp_path / 'pool-state'),
        'admission_dir': str(tmp_path / 'admission'),
        'workspaces': [{'root': str(workspace), 'principal': 'cli-user'}],
        'code_root': str(code),
        'capacity_bytes': 256 * 1024 ** 2,
        'cpu_threads': 2,
        'token': 'cli-pool-token',
    }
    config_path = tmp_path / 'pool.json'
    config_path.write_text(json.dumps(config), encoding='utf-8')
    env = dict({k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")},
               OPERONSI_ROOT=str(tmp_path / "root"), PYTHONPATH=str(ROOT), PYTHONIOENCODING='utf-8',
               PYTHONUNBUFFERED='1')
    log = tmp_path / 'pool.log'
    with log.open('wb') as output:
        process = subprocess.Popen(
            [*POOL_CLI, 'serve', '--config', str(config_path),
             '--port', '0'],
            cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT)
    try:
        import re
        deadline = time.monotonic() + 30
        port = None
        while time.monotonic() < deadline and port is None:
            if process.poll() is not None:
                break
            text = log.read_text(encoding='utf-8', errors='replace')
            match = re.search(r'"address":\s*\[\s*"127\.0\.0\.1",\s*(\d+)', text)
            if match:
                port = int(match.group(1))
            else:
                time.sleep(.1)
        if port is None:
            pytest.fail('pool CLI did not start: ' + log.read_text(encoding='utf-8', errors='replace')[-4000:])
        client = PoolClient(('127.0.0.1', port), 'cli-pool-token', timeout=5)
        status = client.status()
        assert status['workspaces'][0]['root'] == str(workspace)
        assert not status['coordinator']['running']
        assert not status['coordinator']['pool']['active_leases']
        cli = subprocess.run(
            [*POOL_CLI, 'status',
             '--address', f'127.0.0.1:{port}', '--token', 'cli-pool-token'],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        assert cli.returncode == 0, cli.stderr
        observed = json.loads(cli.stdout)
        assert observed['coordinator'] == status['coordinator']
        assert observed['owner'] == status['owner']
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
