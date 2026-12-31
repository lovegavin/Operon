"""Local HTTPS identity checks for docs/protocol/remote-connection.md."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from pathlib import Path
import shutil
import ssl
import stat

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID

from operonsi import lan_identity as lan
from operonsi.accounts import Accounts


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.delenv("OPERONSI_DATA", raising=False)
    monkeypatch.delenv("OPERONSI_SECRETS", raising=False)


def _connect(cert, key, anchor, hostname):
    """Complete a strict client/server TLS handshake without opening any network port."""
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.verify_flags |= ssl.VERIFY_X509_STRICT
    client.load_verify_locations(cafile=str(anchor))
    to_client, to_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    reader = client.wrap_bio(to_client, to_server, server_hostname=hostname)
    writer = server.wrap_bio(to_server, to_client, server_side=True)
    for _ in range(10):
        for stream in (reader, writer):
            try:
                stream.do_handshake()
            except ssl.SSLWantReadError:
                pass
        if reader.version() and writer.version():
            return reader.getpeercert(binary_form=True)
    pytest.fail("Incomplete TLS handshake")


def _cert(path):
    return x509.load_pem_x509_certificate(path.read_bytes())


def test_private_ca_and_pem_work_with_strict_clients(tmp_path):
    ips = ["10.0.0.8", "172.16.0.1", "172.31.255.254", "192.168.50.7", "fd00::b", "fc01::f", "127.0.0.7"]
    one = lan.ensure_identity(tmp_path, ips + ["localhost", "127.0.0.1", "::1", ips[0]])
    cert, key, anchor = one
    ca_key = key.parent / lan._CA_KEY
    assert cert.parent == key.parent == tmp_path / "secrets" / "lan-tls"
    assert anchor == tmp_path / "data" / "OperonSI-Trust.cer"
    ca = _cert(anchor)
    leaf = _cert(cert)
    assert anchor.read_bytes() == ca.public_bytes(serialization.Encoding.PEM)
    assert "OperonSI LAN CA " in ca.subject.rfc4514_string()
    assert ca.subject == ca.issuer == leaf.issuer
    assert ca.public_key() != leaf.public_key()
    assert ca_key.read_bytes() != key.read_bytes()
    assert ca.extensions.get_extension_for_class(x509.BasicConstraints).value == x509.BasicConstraints(True, 0)
    assert ca.extensions.get_extension_for_class(x509.NameConstraints).critical
    assert not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert list(leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) == [
        ExtendedKeyUsageOID.SERVER_AUTH]
    assert (anchor.parent / lan._PIN).read_text().strip() == ca.fingerprint(hashes.SHA256()).hex()
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file():
            assert b"PRIVATE KEY" not in path.read_bytes()
    if os.name == "posix":
        for path in (key, ca_key):
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for name in ("localhost", "::1", "127.0.0.1", *ips):
        assert _connect(*one, name) == leaf.public_bytes(serialization.Encoding.DER)
    for name in ("192.168.50.8", "private.example.org"):
        with pytest.raises(ssl.SSLCertVerificationError):
            _connect(*one, name)
    other = lan.ensure_identity(tmp_path / "other", ips)
    assert other[2].read_bytes() != anchor.read_bytes()
    with pytest.raises(ssl.SSLCertVerificationError):
        _connect(cert, key, other[2], "localhost")


def test_restart_reuses_rotation_keeps_trust_and_refreshes_only_leaf(tmp_path, monkeypatch):
    when = lan._now()
    monkeypatch.setattr(lan, "_now", lambda: when)
    addresses = ["192.168.4.1", "fd00::a"]
    paths = lan.ensure_identity(tmp_path, addresses)
    cert, key, ca = paths
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (*paths, key.parent / lan._CA_KEY)}
    Accounts(tmp_path / "data", tmp_path / "secrets")  # sets Windows hidden attributes
    assert lan.ensure_identity(tmp_path, [*reversed(addresses), "::1"]) == paths
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before}
    changed = ["10.2.3.4"]
    assert lan.ensure_identity(tmp_path, changed) == paths
    assert cert.read_bytes() != before[cert][0]
    _connect(*paths, changed[0])
    with pytest.raises(ssl.SSLCertVerificationError):
        _connect(*paths, addresses[0])

    previous = cert.read_bytes()
    when += timedelta(days=151)
    lan.ensure_identity(tmp_path, changed)
    assert cert.read_bytes() != previous
    previous = cert.read_bytes()
    when += timedelta(days=190)
    lan.ensure_identity(tmp_path, changed)
    assert cert.read_bytes() != previous
    assert _cert(cert).not_valid_after_utc > when
    for path in before:
        if path != cert:
            assert (path.read_bytes(), path.stat().st_mtime_ns) == before[path]
    previous = cert.read_bytes()
    when += timedelta(days=3650)
    with pytest.raises(ValueError, match="HTTPS identity"):
        lan.ensure_identity(tmp_path, changed)
    assert cert.read_bytes() == previous and ca.read_bytes() == before[ca][0]


@pytest.mark.parametrize("name", ["0.0.0.0", "::", "172.15.0.1", "172.32.0.1", "192.169.1.1", "8.8.8.8",
                                  "fe80::4", "fd00::1%5", "::ffff:127.0.0.1", "*.example.org",
                                  "example.org", "https://127.0.0.1", "10.1", 42])
def test_reject_unmanaged_addresses_before_writing(tmp_path, name):
    with pytest.raises(ValueError):
        lan.ensure_identity(tmp_path, [name])
    assert not (tmp_path / "secrets").exists()
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("name", ["ca", "ca_key", "leaf", "key", "pin", "root_id"])
@pytest.mark.parametrize("problem", ["missing", "damaged", "other_root", "hardlink"])
def test_unavailable_or_replaced_files_fail_closed(tmp_path, name, problem):
    def material(root):
        leaf, key, ca = lan.ensure_identity(root, [])
        return dict(ca=ca, ca_key=key.parent / lan._CA_KEY, leaf=leaf, key=key,
                    pin=ca.parent / lan._PIN, root_id=ca.parent / "root_id")

    files = material(tmp_path)
    path = files[name]
    if problem == "missing":
        path.unlink()
    elif problem == "damaged":
        path.write_bytes(path.read_bytes() + b"invalid")
    elif problem == "other_root":
        shutil.copyfile(material(tmp_path / "second")[name], path)
    else:
        os.link(path, tmp_path / "duplicate")
    previous = {k: p.read_bytes() for k, p in files.items() if p.is_file()}
    with pytest.raises(ValueError, match="HTTPS identity"):
        lan.ensure_identity(tmp_path, ["192.168.1.1"])
    assert {k: p.read_bytes() for k, p in files.items() if p.is_file()} == previous


@pytest.mark.parametrize("place", ["data", "secrets", "secrets/lan-tls", "data/OperonSI-Trust.cer",
                                   "data/.lan-identity.lock", "secrets/lan-tls/ca.key"])
def test_refuse_linked_directories_or_files(tmp_path, place):
    outside = tmp_path / "outside"
    folder = "." not in Path(place).name
    if folder:
        outside.mkdir()
    else:
        outside.write_bytes(b"manual")
    target = tmp_path / "root" / place
    target.parent.mkdir(parents=True)
    try:
        target.symlink_to(outside, target_is_directory=folder)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("This Windows account cannot create symbolic links")
        raise
    with pytest.raises(ValueError):
        lan.ensure_identity(tmp_path / "root", [])
    if folder:
        assert not list(outside.iterdir())
    else:
        assert outside.read_bytes() == b"manual"


def test_private_paths_are_not_workspaces_and_overrides_are_respected(tmp_path, monkeypatch):
    data = tmp_path / "custom-data"
    monkeypatch.setenv("OPERONSI_DATA", str(data))
    for forbidden in (data, data / "workspaces" / "A", data / "root-workspace" / "capsules"):
        monkeypatch.setenv("OPERONSI_SECRETS", str(forbidden))
        with pytest.raises(ValueError):
            lan.ensure_identity(tmp_path, [])
    assert not data.exists()
    private = tmp_path / "custom-secrets"
    monkeypatch.setenv("OPERONSI_SECRETS", str(private))
    cert, key, anchor = lan.ensure_identity(tmp_path / "install", [])
    assert key.is_relative_to(private) and cert.is_relative_to(private)
    assert anchor.parent == data
    if os.name == "posix":
        key.chmod(0o644)
        with pytest.raises(ValueError):
            lan.ensure_identity(tmp_path / "install", [])


def test_manual_certificates_and_legacy_files_are_untouched(tmp_path):
    legacy = tmp_path / "data" / "tls" / "ca.key"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"old")
    manual = tmp_path / "data" / "OperonSI-Trust.cer"
    manual.write_bytes(b"manual")
    with pytest.raises(ValueError):
        lan.ensure_identity(tmp_path, [])
    assert manual.read_bytes() == b"manual"
    assert not list((tmp_path / "secrets").rglob("*.key"))
    assert legacy.read_bytes() == b"old"


def test_initial_write_and_renewal_are_atomic(tmp_path, monkeypatch):
    publish = lan._publish_csv

    def fail_before_publication(folder, fd, verify, name, content):
        if name == lan._CA_CERT:
            raise OSError("out of space")
        publish(folder, fd, verify, name, content)

    with monkeypatch.context() as fault:
        fault.setattr(lan, "_publish_csv", fail_before_publication)
        with pytest.raises(OSError, match="out of space"):
            lan.ensure_identity(tmp_path, [])
    assert not list((tmp_path / "secrets" / "lan-tls").iterdir())
    assert not (tmp_path / "data" / lan._CA_CERT).exists()
    assert not (tmp_path / "data" / lan._PIN).exists()

    paths = lan.ensure_identity(tmp_path, [])
    previous = {p: p.read_bytes() for p in paths}

    def fail_replace(*args, **kwargs):
        raise OSError("disk unavailable")

    with monkeypatch.context() as fault:
        fault.setattr(lan.os, "replace", fail_replace)
        with pytest.raises(OSError, match="disk unavailable"):
            lan.ensure_identity(tmp_path, ["10.2.0.5"])
    assert all(p.read_bytes() == previous[p] for p in paths)
    assert not list(paths[0].parent.glob("*.tmp"))
    _connect(*paths, "127.0.0.1")
    lan.ensure_identity(tmp_path, ["10.2.0.5"])
    _connect(*paths, "10.2.0.5")


def test_concurrent_initialization_has_one_issuer(tmp_path):
    def load(_):
        return tuple(p.read_bytes() for p in lan.ensure_identity(tmp_path, ["10.0.0.8"]))

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert len(set(pool.map(load, range(12)))) == 1
