"""Managed service certificates for docs/protocol/remote-connection.md."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from ipaddress import ip_address, ip_network
import os
from pathlib import Path
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, SignatureAlgorithmOID

from .analysis import AnalysisError
from .analysis_files import (_check_published, _lstat, _open, _pinned_directory,
                             _publish_csv, _regular, _stage, _write_staged)
from .bytecode import io_path
from .engine.fs import FileLock
from .paths import data_dir, secrets_dir
from .tree_registry import root_id


_CA_CERT = "OperonSI-Trust.cer"
_PIN = ".lan-ca.sha256"
_CA_KEY = "ca.key"
_CERT = "server.pem"
_KEY = "server.key"
_NETWORKS = tuple(map(ip_network, ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12",
                                   "192.168.0.0/16", "::1/128", "fc00::/7")))
_RENEW = timedelta(days=30)
_SKEW = timedelta(minutes=5)
_PEM = serialization.Encoding.PEM


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _names(addresses):
    ips = {ip_address("127.0.0.1"), ip_address("::1")}
    for address in addresses:
        if address == "localhost":
            continue
        if not isinstance(address, str) or "%" in address:
            raise ValueError("Expected an unscoped LAN IP address")
        ip = ip_address(address)
        if not any(ip in network for network in _NETWORKS):
            raise ValueError("Expected a loopback or private LAN IP address")
        ips.add(ip)
    return x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                        *(x509.IPAddress(ip) for ip in sorted(ips, key=str))])


def _subject(label):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])


def _extensions(public, signer, names):
    ca = names is None
    yield x509.BasicConstraints(ca=ca, path_length=0 if ca else None), True
    yield x509.KeyUsage(digital_signature=not ca, content_commitment=False, key_encipherment=False,
                        data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                        encipher_only=False, decipher_only=False), True
    yield x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False
    yield x509.SubjectKeyIdentifier.from_public_key(public), False
    yield x509.AuthorityKeyIdentifier.from_issuer_public_key(signer), False
    if ca:
        allowed = [x509.DNSName("localhost"), *(x509.IPAddress(net) for net in _NETWORKS)]
        yield x509.NameConstraints(permitted_subtrees=allowed, excluded_subtrees=None), True
    else:
        yield names, False


def _issue(subject, key, issuer, ca_key, start, end, names=None):
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
               .serial_number(x509.random_serial_number()).public_key(key.public_key())
               .not_valid_before(start).not_valid_after(end))
    for extension, critical in _extensions(key.public_key(), ca_key.public_key(), names):
        builder = builder.add_extension(extension, critical)
    return builder.sign(ca_key, hashes.SHA256())


def _key_bytes(key):
    return key.private_bytes(_PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _load_key(raw):
    key = serialization.load_pem_private_key(raw, password=None)
    if (not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1)
            or _key_bytes(key) != raw):
        raise ValueError
    return key


def _load_cert(raw, key, subject, now, issuer=None):
    cert = x509.load_pem_x509_certificate(raw)
    ca = issuer is None
    authority = cert if ca else issuer
    if (cert.public_bytes(_PEM) != raw or cert.subject != subject or cert.public_key() != key.public_key()
            or cert.signature_algorithm_oid != SignatureAlgorithmOID.ECDSA_WITH_SHA256
            or cert.not_valid_before_utc > now or cert.not_valid_after_utc > authority.not_valid_after_utc
            or cert.not_valid_before_utc < authority.not_valid_before_utc
            or ca and cert.not_valid_after_utc <= now):
        raise ValueError
    cert.verify_directly_issued_by(authority)
    names = None if ca else cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    expected = list(_extensions(key.public_key(), authority.public_key(), names))
    if len(cert.extensions) != len(expected) or any(
            actual.value != value or actual.critical != critical
            for actual, (value, critical) in zip(cert.extensions, expected)):
        raise ValueError
    return cert


def _read(directory, name, *, private=False):
    folder, parent, verify = directory
    path = folder / name
    verify()
    try:
        before = _lstat(path, parent)
    except FileNotFoundError:
        return None
    if not _regular(before) or before.st_size > 65536:
        raise ValueError
    with os.fdopen(_open(path, parent, folder=False), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not _regular(opened) or not os.path.samestat(before, opened)
                or private and os.name == "posix" and opened.st_mode & 0o077):
            raise ValueError
        raw = stream.read(65537)
        after = _lstat(path, parent)
        if (not _regular(after) or not os.path.samestat(opened, after) or len(raw) != opened.st_size
                or after.st_mtime_ns != before.st_mtime_ns or after.st_ctime_ns != before.st_ctime_ns):
            raise ValueError
    return raw


def _unlink(directory, name):
    folder, parent, verify = directory
    verify()
    if os.name == "nt":
        io_path(folder / name).unlink()
    else:
        os.unlink(name, dir_fd=parent)


def _renew(directory, previous, raw):
    # Keep the server key stable. Renewal has exactly one atomic publication.
    folder, fd, verify = directory
    name = "." + uuid4().hex + ".tmp"
    descriptor, temporary = _stage(folder, fd, name)
    original = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            staged = _write_staged(stream, temporary, raw)
        if (_read(directory, _CERT) != previous
                or not os.path.samestat(staged, _lstat(folder / name, fd))):
            raise ValueError
        verify()
        if os.name == "nt":
            os.replace(io_path(folder / name), io_path(folder / _CERT))
        else:
            os.replace(name, _CERT, src_dir_fd=fd, dst_dir_fd=fd)
        _check_published(folder, fd, staged, _CERT)
    finally:
        try:
            if os.path.samestat(original, _lstat(folder / name, fd)):
                _unlink(directory, name)
        except FileNotFoundError:
            pass


def _pin(ca):
    return ca.fingerprint(hashes.SHA256()).hex().encode("ascii") + b"\n"


def _initialize(data, private, ca_name, server_name, names, now):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    ca = _issue(ca_name, ca_key, ca_name, ca_key, now - _SKEW, now + timedelta(days=3650))
    cert = _issue(server_name, key, ca_name, ca_key, now - _SKEW, now + timedelta(days=180), names)
    # Nothing is advertised before all private material and the independent pin are durable.
    pending = [(private, _CA_KEY, _key_bytes(ca_key)), (private, _KEY, _key_bytes(key)),
               (private, _CERT, cert.public_bytes(_PEM)), (data, _PIN, _pin(ca)),
               (data, _CA_CERT, ca.public_bytes(_PEM))]
    written = []
    try:
        for directory, name, raw in pending:
            _publish_csv(*directory, name, raw)
            written.append((directory, name, raw))
    except BaseException:
        for directory, name, raw in reversed(written):
            if _read(directory, name) == raw:
                _unlink(directory, name)
        raise


def _ensure(root, data, private, names):
    now = _now()
    raw_ca = _read(data, _CA_CERT)
    pin = _read(data, _PIN)
    raw_ca_key = _read(private, _CA_KEY, private=True)
    raw_key = _read(private, _KEY, private=True)
    raw_cert = _read(private, _CERT)
    files = (raw_ca, pin, raw_ca_key, raw_key, raw_cert)
    fresh = all(item is None for item in files)
    if not fresh and any(item is None for item in files):
        raise ValueError
    identity = _read(data, "root_id")
    if fresh and identity is None:
        identity = root_id(root).encode("utf-8")
    if not identity or not identity.strip():
        raise ValueError
    tag = hashlib.sha256(identity.strip()).hexdigest()[:32]
    ca_name = _subject("OperonSI LAN CA " + tag)
    server_name = _subject("OperonSI " + tag)
    if fresh:
        _initialize(data, private, ca_name, server_name, names, now)
        return

    ca_key, key = _load_key(raw_ca_key), _load_key(raw_key)
    ca = _load_cert(raw_ca, ca_key, ca_name, now)
    if _pin(ca) != pin or ca_key.public_key() == key.public_key():
        raise ValueError
    cert = _load_cert(raw_cert, key, server_name, now, ca)
    current = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    end = min(ca.not_valid_after_utc, now + timedelta(days=180))
    if current != names or (cert.not_valid_after_utc <= now + _RENEW and cert.not_valid_after_utc < end):
        cert = _issue(server_name, key, ca_name, ca_key, max(now - _SKEW, ca.not_valid_before_utc), end, names)
        _renew(private, raw_cert, cert.public_bytes(_PEM))


def _directory(path):
    if ".." in path.parts:
        raise ValueError
    return _pinned_directory(Path(path.anchor), path.parts[1:], create=True)


def ensure_identity(root: Path, addresses: list[str]) -> tuple[Path, Path, Path]:
    """Return the managed leaf, its key and the single public PEM trust anchor."""
    names = _names(addresses)
    data = data_dir(root).absolute()
    secrets = secrets_dir(root).absolute()
    private = secrets / "lan-tls"
    if data.is_relative_to(secrets) or any(
            secrets.is_relative_to(data / name) for name in ("workspaces", "root-workspace")):
        raise ValueError("Keep service secrets outside workspaces and public service data outside secrets")
    try:
        with _directory(data) as store:
            lock = ".lan-identity.lock"
            try:
                if not _regular(_lstat(data / lock, store[1])):
                    raise ValueError
            except FileNotFoundError:
                pass
            with FileLock(data / lock, timeout=15), _directory(private) as keys:
                if not _regular(_lstat(data / lock, store[1])):
                    raise ValueError
                _ensure(root, store, keys, names)
    except (AnalysisError, InvalidSignature, TypeError, UnsupportedAlgorithm, ValueError,
            x509.DuplicateExtension, x509.ExtensionNotFound, x509.UnsupportedGeneralNameType):
        raise ValueError("Invalid managed HTTPS identity. Restore the original files for this root.") from None
    return private / _CERT, private / _KEY, data / _CA_CERT
