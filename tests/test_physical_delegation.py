"""Exercise two packaged roots across a verified SSH connection under docs/protocol/capsule-run.md."""

from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys

if __name__ == "__main__":
    tests = Path(__file__).resolve().parent
    sys.path[:0] = [str(tests), str(tests.parent / "deps"), str(tests.parent)]

import pytest

from test_cross_system_delegation import PLATFORMS, SCHEDULE, _endpoint, _pipe, _read
from test_public_case_matrix import TASKS, _hash, _write

CHANNEL = dict(transport="HTTPS over OpenSSH", independent_replays=0, acceptance=False)


def _digest(value):
    return sha256(value.strip().lower().encode("utf-8")).hexdigest()


def _hardware():
    if sys.platform == "linux":
        detection = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True, timeout=10)
        assert detection.returncode == 1 and detection.stdout.strip() == "none"
        assert "microsoft" not in os.uname().release.lower()
        client, _, server, _ = os.environ["SSH_CONNECTION"].split()
        client, server = ip_address(client), ip_address(server)
        assert client != server and not client.is_loopback and not server.is_loopback
        model = Path("/sys/class/dmi/id/product_name").read_text().strip()
        vendor = Path("/sys/class/dmi/id/sys_vendor").read_text().strip()
        machine = Path("/etc/machine-id").read_text().strip()
        assert re.fullmatch("[0-9a-f]{32}", machine)
        details = dict(virtualization="none", kernel=os.uname().release,
                       ssh_address_sha256=_digest(str(server)), client_sha256=_digest(str(client)))
    else:
        assert sys.platform == "win32"
        query = ("$c=Get-CimInstance Win32_ComputerSystem; "
                 "$p=Get-CimInstance Win32_ComputerSystemProduct; "
                 "ConvertTo-Json -Compress @($c.Manufacturer,$c.Model,$p.UUID)")
        value = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query],
                                        text=True, timeout=30)
        vendor, model, machine = json.loads(value)
        assert re.fullmatch("[0-9a-fA-F-]{36}", machine)
        assert len(set(machine.lower().replace("-", ""))) > 1
        details = dict(kernel=sys.getwindowsversion().build)
    assert model and vendor
    assert not re.search(r"virtual|vmware|hyper-v|kvm|qemu|xen|parallels", vendor + " " + model, re.I)
    return dict(system=sys.platform, machine_sha256=_digest(machine), vendor_sha256=_digest(vendor),
                model_sha256=_digest(model), **details)


def _driver_files():
    root = Path(__file__).resolve().parent
    return {name: _hash(root / name) for name in ("test_physical_delegation.py", "test_cross_system_delegation.py",
                                                  "test_portable_https_spatial.py", "test_public_loopback.py",
                                                  "test_peer_outage_live.py", "test_public_case_matrix.py",
                                                  "test_codex_portable_peer_live.py", "runtime_assets.py")}


def _run(folder, sync, ports, nonce):
    machine = _hardware()
    local = dict(machine=machine, ports=ports, nonce=nonce, drivers=_driver_files())
    peer = sync("devices", local)
    assert peer["nonce"] == nonce and peer["ports"] == ports and peer["drivers"] == local["drivers"]
    assert peer["machine"]["system"] != sys.platform
    assert peer["machine"]["machine_sha256"] != machine["machine_sha256"]
    channel = dict(**CHANNEL, witness=local, peer_machine_sha256=peer["machine"]["machine_sha256"])
    _endpoint(folder, sync, serve_port=ports[sys.platform], channel=channel)
    other = sync("endpoint_digest", _hash(folder / sys.platform / "endpoint.json"))
    _write(folder / sys.platform / "peer.json", dict(endpoint_sha256=other, nonce=nonce))


def _linux_archive(work, manifest_digest, archive_digest):
    from test_codex_portable_peer_live import _linux_portable, _release_sums

    if _hash(work / "SHA256SUMS.txt") != manifest_digest:
        raise ValueError("Linux release checksums changed")
    archive = work / _linux_portable(_release_sums(work), archive_digest)
    if _hash(archive) != archive_digest:
        raise ValueError("Linux archive changed")
    return archive


def test_physical_archive_requires_both_pins(tmp_path):
    archive = tmp_path / "operonsi-1.0.1-portable-linux-x86_64.tar.gz"
    archive.write_bytes(b"portable")
    digest = _hash(archive)
    sums = tmp_path / "SHA256SUMS.txt"
    sums.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    pin = _hash(sums)
    assert _linux_archive(tmp_path, pin, digest) == archive
    with pytest.raises(ValueError, match="one pinned"):
        _linux_archive(tmp_path, pin, "0" * 64)
    archive.write_bytes(b"changed")
    with pytest.raises(ValueError, match="archive changed"):
        _linux_archive(tmp_path, pin, digest)
    sums.write_text(f"{_hash(archive)}  {archive.name}\n", encoding="ascii")
    with pytest.raises(ValueError, match="checksums changed"):
        _linux_archive(tmp_path, pin, _hash(archive))


def _linux():
    assert sys.platform == "linux" and __debug__
    config = json.loads(sys.stdin.buffer.readline())
    work = Path.cwd()
    archive = _linux_archive(work, config["linux_sums_sha256"], config["linux_sha256"])
    dest = work / ("pair-" + config["nonce"])
    dest.mkdir()
    for key in list(os.environ):
        if key.startswith("OPERONSI_"):
            del os.environ[key]
    os.environ.update(OPERONSI_CASE_LINUX=str(work / "driver" / config["baseline"]),
                      OPERONSI_SPATIAL_INPUTS=str(work / "driver/spatial"),
                      OPERONSI_PUBLIC_INPUTS=str(work / "driver/public"),
                      OPERONSI_TEST_INITIATOR_ARCHIVE=str(archive),
                      OPERONSI_TEST_INITIATOR_SHA256=config["linux_sha256"],
                      OPERONSI_TEST_SUMS_SHA256=config["linux_sums_sha256"],
                      OPERONSI_TEST_CANVAS_BUILD=str(config["build"]))
    _run(dest, _pipe(sys.stdin.buffer, sys.stdout.buffer), config["ports"], config["nonce"])


def _ports():
    with socket.socket() as a, socket.socket() as b:
        for sock in (a, b):
            sock.bind(("127.0.0.1", 0))
        return dict(linux=a.getsockname()[1], win32=b.getsockname()[1])


@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("OPERONSI_PHYSICAL_OUT"),
                    reason="Requires a separate provisioned Linux host and Windows portable archive")
def test_physical_pair(record_property):
    from test_codex_portable_peer_live import SSH

    dest = Path(os.environ["OPERONSI_PHYSICAL_OUT"])
    dest.mkdir()
    host = os.environ["OPERONSI_TEST_SSH_ALIAS"]
    bundle = os.environ["OPERONSI_TEST_SSH_BUNDLE"]
    baseline = os.environ["OPERONSI_PHYSICAL_BASELINE"]
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", host)
    assert re.fullmatch(r"operonsi-check-[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", bundle)
    assert re.fullmatch(r"[a-z][a-z0-9_-]+", baseline)
    config = dict(nonce=secrets.token_hex(16), ports=_ports(), baseline=baseline,
                  linux_sha256=os.environ["OPERONSI_TEST_SSH_SHA256"],
                  linux_sums_sha256=os.environ["OPERONSI_TEST_SSH_SUMS_SHA256"],
                  build=int(os.environ["OPERONSI_TEST_CANVAS_BUILD"]))
    _write(dest / "connection.json", config)
    cmd = list(SSH)
    for flag, system in (("-L", "linux"), ("-R", "win32")):
        port = config["ports"][system]
        cmd += [flag, f"127.0.0.1:{port}:127.0.0.1:{port}"]
    cmd += [host, f'set -e; umask 077; cd "$HOME/{bundle}"; '
                  'exec OperonSI/python/bin/python3 -I -B -X utf8 -u driver/tests/test_physical_delegation.py']
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            proc.stdin.write(json.dumps(config).encode("ascii") + b"\n")
            _run(dest, _pipe(proc.stdout, proc.stdin), config["ports"], config["nonce"])
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)
                raise
        assert proc.returncode == 0
    record_property("physical_pair", json.dumps(config))


if __name__ == "__main__":
    _linux()
