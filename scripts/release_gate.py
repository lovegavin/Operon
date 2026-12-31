"""Release gate: verify the published artifacts, install them into a clean
directory, start the installed application, and run one real workflow.

The gate is deliberately independent of the release scripts: it consumes the
*artifacts* (setup exe + payload zip) and the *installed layout*, so it catches
packaging mistakes that unit tests cannot.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_pyproject_version(root: Path) -> str:
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("pyproject.toml has no version")
    return match.group(1)


def read_package_version(root: Path) -> str:
    return json.loads((root / "frontend/package.json").read_text(encoding="utf-8"))["version"]


def find_installation(workdir: Path) -> Path:
    candidates = sorted(workdir.rglob("installation.json"))
    if not candidates:
        raise SystemExit(f"installation.json not found below {workdir}")
    return candidates[0]


def wait_port(port: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.5)
    raise SystemExit(f"server did not listen on {port} within {timeout:.0f}s")


def request(token: str, port: int, method: str, path: str, body: dict | None = None, timeout: float = 120.0):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
    req.add_header("x-studio-token", token)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8") or "{}")


def wait_http(port: int, timeout: float, root: Path) -> str:
    """Wait until the API answers, then return its session token.

    The server may take a while to build its registry; probing the API is the
    same path the desktop client uses, so it also proves the token handshake.
    """
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/bootstrap"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))
            token = payload.get("token") or payload.get("session", {}).get("token") or ""
            if token:
                return token
        except (urllib.error.URLError, ConnectionError, TimeoutError, json.JSONDecodeError):
            pass
        time.sleep(1.0)
    raise SystemExit(f"API did not answer on {port} within {timeout:.0f}s; see {root / 'server.log'}")


def _pin_scratch(workdir: Path) -> None:
    """Keep temporary, cache, profile and shortcut paths off the system drive (C:)."""
    scratch = workdir / "scratch"
    for name in ("TEMP", "TMP", "PIP_CACHE_DIR", "XDG_CACHE_HOME",
                 "UV_CACHE_DIR", "MAMBA_ROOT_PREFIX", "PYTHONPYCACHEPREFIX",
                 "USERPROFILE", "LOCALAPPDATA", "OPERONSI_SETUP_WORK"):
        target = scratch / name.lower().replace("_", "-")
        target.mkdir(parents=True, exist_ok=True)
        os.environ[name] = str(target)


def run_protocol_guards(root: Path) -> None:
    """Run the protocol gates and guards before touching published artifacts."""
    checks = (
        ("check_version_consistency.py", ["--strict"]),
        ("check_protocol_status.py", []),
        ("guard_api.py", []),
        ("guard_adversarial.py", []),
        ("guard_release.py", []),
    )
    for name, extra in checks:
        script = root / "scripts" / name
        result = subprocess.run([sys.executable, str(script), *extra], cwd=root,
                                capture_output=True, text=True, timeout=1800)
        print(f"[release-gate] {name}: exit {result.returncode}")
        if result.returncode != 0:
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            raise SystemExit(f"{name} failed; refusing to gate artifacts")


def preflight(python: str) -> None:
    """Cheap whole-repo gate: compile every module, then collect every test.

    This catches syntax errors and broken imports/collection that would
    otherwise only surface after packaging (audit P0-3).
    """

    steps = [
        ("compileall", [python, "-m", "compileall", "-q", "operonsi", "src", "scripts"]),
        ("collect_only", [python, "-m", "pytest", "--collect-only", "-q", "tests"]),
    ]
    for name, command in steps:
        completed = subprocess.run(command, cwd=str(ROOT))
        if completed.returncode != 0:
            raise SystemExit(f"preflight {name} failed (exit {completed.returncode}): {' '.join(command)}")


def main() -> int:
    run_protocol_guards(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("--version")
    parser.add_argument("--setup", type=Path)
    parser.add_argument("--payload", type=Path)
    parser.add_argument("--tag", help="download and verify the published assets before installing")
    parser.add_argument("--assets", type=Path, help="local release files used to cross-check the published ones")
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--port", type=int, default=49701)
    parser.add_argument("--env-timeout", type=float, default=2400,
                        help="seconds to wait for the isolated core environment (fresh machines download it)")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--reuse", action="store_true", help="reuse an existing installation in the workdir")
    parser.add_argument("--core-python", type=Path,
                        help="existing core environment python.exe; recorded as a documented test override instead of downloading")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--skip-preflight", action="store_true",
                        help="skip compileall + pytest --collect-only (release artifacts already covered them)")
    parser.add_argument("--preflight-only", action="store_true",
                        help="run only the whole-repo compile/collect gate and exit")
    args = parser.parse_args()
    if not args.skip_preflight:
        preflight(str(args.core_python or sys.executable))
    if args.preflight_only:
        return 0
    expected = args.version or read_pyproject_version(ROOT)
    packaged = read_package_version(ROOT)
    if expected != packaged:
        raise SystemExit(f"version mismatch: pyproject.toml={expected} frontend/package.json={packaged}")
    report = {"application_version": expected, "artifacts": {}, "steps": [], "passed": False}
    default_parent = ROOT.parent / "workspace" / "tmp"
    default_parent.mkdir(parents=True, exist_ok=True)
    workdir = (args.workdir or Path(tempfile.mkdtemp(prefix="operonsi-gate-", dir=str(default_parent)))).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    _pin_scratch(workdir)
    if args.tag:
        published = workdir / "published"
        command = [sys.executable, str(ROOT / "scripts" / "verify_published_assets.py"), "--tag", args.tag,
                   "--download", str(published), "--json", str(workdir / "verify.json")]
        if args.assets is not None:
            command.extend(["--assets", str(args.assets)])
        completed = subprocess.run(
            command,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        try:
            verification = json.loads((workdir / "verify.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            verification = {"passed": False, "stdout": completed.stdout[-2000:], "stderr": completed.stderr[-2000:]}
        report["published_assets"] = verification
        report["steps"].append({"name": "published_assets", "ok": completed.returncode == 0 and bool(verification.get("passed"))})
        if not report["steps"][-1]["ok"]:
            return report_end(args, report)
        names = [entry["name"] for entry in verification.get("assets", [])]
        setup_name = next((name for name in names if name.startswith("OperonSI-Setup-")), None)
        payload_name = next((name for name in names if "Windows-x64" in name or name.endswith(".zip")), None)
        if setup_name is None or payload_name is None:
            raise SystemExit(f"published release is missing the setup/payload pair: {names}")
        args.setup = published / setup_name
        args.payload = published / payload_name
    if args.setup is None or args.payload is None:
        raise SystemExit("--setup and --payload are required unless --tag downloads them")
    for path in (args.setup, args.payload):
        if not path.is_file():
            raise SystemExit(f"missing artifact: {path}")
        report["artifacts"][path.name] = {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
    install_root = workdir / "install"
    result = workdir / "install-result.json"
    started = time.monotonic()
    reused = False
    previous = {}
    manifest_path = None
    try:
        manifest_path = find_installation(workdir)
    except (SystemExit, OSError):
        manifest_path = None
    if args.reuse and manifest_path is not None and result.is_file():
        try:
            previous = json.loads(result.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        current_name = Path(str(manifest.get("current", ""))).name
        reused = bool(previous.get("status") == "installed"
                      and current_name.startswith(args.version))
        if reused:
            run = None
            report["install"] = {"seconds": 0.0, "exit": 0, "reused": True, "result": previous}
    if not reused:
        run = subprocess.run([str(args.setup), "--quiet", "--force", "--no-register",
                              "--install-dir", str(install_root), "--result", str(result)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        previous = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else None
        report["install"] = {"seconds": round(time.monotonic() - started, 1), "exit": run.returncode,
                             "reused": False, "result": previous}
    result = report["install"]["result"] or {}
    installed = bool(result.get("status") == "installed" or (result.get("json") or {}).get("status") == "installed" or result.get("ok") is True)
    report["steps"].append({"name": "install", "ok": installed, "reused": reused})
    if not report["steps"][-1]["ok"]:
        if run is not None:
            report["install"]["stdout"] = (run.stdout or "")[-2000:]
            report["install"]["stderr"] = (run.stderr or "")[-2000:]
        return report_end(args, report)
    manifest = find_installation(workdir)
    root = manifest.parent
    data = json.loads(manifest.read_text(encoding="utf-8"))
    version_dir = root / data["current"]
    python = version_dir / "runtime/python/python.exe"
    server = version_dir / "scripts/desktop_server.py"
    log = workdir / "server.log"
    handle = log.open("w", encoding="utf-8")
    # The desktop host owns the backend's stdin: EOF means "shut down".  Keep
    # an open pipe for the lifetime of the gate so the server stays up.
    process = subprocess.Popen([str(python), "-u", str(server), "--workspace", str(root / "workspace"),
                                "--profile-dir", data["profile"], "--frontend", str(version_dir / "frontend"),
                                "--port", str(args.port)], stdin=subprocess.PIPE, stdout=handle,
                               stderr=subprocess.STDOUT,
                               env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                                    "OPERONSI_ADMISSION_DIR": str(workdir / "admission"),
                                     **( {"OPERONSI_ENV_CORE": str(args.core_python)} if args.core_python else {} )})
    try:
        token = wait_http(args.port, 300, root)
        status, health = request(token, args.port, "GET", "/health")
        report["health"] = {"status": status, "body": health}
        studio = health.get("studio") if isinstance(health, dict) else None
        reported = studio.get("version") if isinstance(studio, dict) else studio
        report["steps"].append({"name": "health", "ok": status == 200 and reported == expected})
        deadline = time.monotonic() + 120
        names: list[str] = []
        libraries: dict = {}
        while time.monotonic() < deadline:
            status, libraries = request(token, args.port, "GET", "/api/libraries")
            names = [item.get("name") or item.get("library") for item in libraries.get("libraries", [])]
            if status == 200 and names:
                break
            time.sleep(1)
        report["libraries"] = {"status": status, "names": names, "body": libraries}
        report["steps"].append({"name": "libraries", "ok": status == 200 and bool(names)})
        input_dir = root / "workspace/input"
        input_dir.mkdir(parents=True, exist_ok=True)
        (input_dir / "gate.fasta").write_text(">gate\nMSTNPKPQRK\n", encoding="utf-8")
        graph = {"nodes": [
            {"id": "src", "kind": "source", "position": {"x": 0, "y": 0},
             "source": {"reader": "FastaReader", "path": "input/gate.fasta", "dims": ["sequence", "position"],
                        "labels": {"sequence": "builtin"}, "args": {"alphabet": "protein"}}},
            {"id": "comp", "kind": "operator", "operator": "protein_composition",
             "params": {"output": "composition"}, "position": {"x": 300, "y": 0}}],
            "edges": [{"id": "e1", "source": "src", "sourceHandle": "out", "target": "comp", "targetHandle": "in-0"}]}
        # Fresh installs have no isolated environments yet; prepare the one the
        # smoke operators declare, then wait until the API reports it ready.
        environment_ready = False
        if args.core_python:
            report["steps"].append({"name": "environment_prepare", "ok": True, "skipped": True,
                                    "override": "OPERONSI_ENV_CORE", "path": str(args.core_python)})
            environment_ready = True

        def _core_ready():
            status, listing = request(token, args.port, "GET", "/api/environments")
            entries = listing.get("environments") if isinstance(listing, dict) else listing
            entries = entries or []
            if isinstance(entries, dict):
                entries = [{"name": name, **(value if isinstance(value, dict) else {"status": value})}
                           for name, value in entries.items()]
            core = next((item for item in entries if item.get("name") == "core"), None)
            return status == 200 and bool(core) and core.get("status") == "ready"

        if _core_ready():
            report["steps"].append({"name": "environment_prepare", "ok": True, "status": 200, "skipped": True})
            environment_ready = True
        else:
            status, prepared = request(token, args.port, "POST", "/api/environments/prepare", {"names": ["core"]})
            report["steps"].append({"name": "environment_prepare", "ok": status in (200, 202), "status": status})
            if status not in (200, 202):
                raise SystemExit(f"environment prepare failed: {status} {prepared}")
        deadline = time.monotonic() + args.env_timeout
        while not environment_ready and time.monotonic() < deadline:
            if _core_ready():
                environment_ready = True
                break
            time.sleep(5)
        report["steps"].append({"name": "environment_ready", "ok": environment_ready})
        if not environment_ready:
            raise SystemExit("environment 'core' did not become ready")
        status, submitted = request(token, args.port, "POST", "/api/jobs", {"nodes": graph["nodes"], "edges": graph["edges"], "base_dir": str(root / "workspace")}, timeout=900)
        job_id = (submitted.get("job_id") or submitted.get("id")) if isinstance(submitted, dict) else None
        report["job"] = {"status": status, "job_id": job_id, "body": submitted}
        done = False
        for _ in range(600):
            status, job = request(token, args.port, "GET", f"/api/jobs/{job_id}")
            if job.get("status") in {"complete", "failed", "cancelled"}:
                done = job.get("status") == "complete"
                break
            time.sleep(1)
        report["job"]["finished"] = done
        report["steps"].append({"name": "workflow", "ok": done})
    finally:
        process.terminate()
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
        handle.close()
        report["server_log"] = str(log)
    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return report_end(args, report)


def report_end(args, report: dict) -> int:
    report["passed"] = all(step["ok"] for step in report["steps"])
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text, encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
