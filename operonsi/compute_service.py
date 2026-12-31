"""Dedicated HTTPS listener for docs/protocol/remote-connection.md."""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import os
import ssl
import stat
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .engine.fs import FileLock
from .paths import data_dir


_ROUTES = frozenset({"/api/compute/access", "/api/compute/run"})


async def _reject(send, status):
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-length", b"0")]})
    await send({"type": "http.response.body", "body": b""})


class StudioOnly:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") in _ROUTES:
            return await _reject(send, 403)
        return await self.app(scope, receive, send)


class ComputeOnly:
    def __init__(self, app, root):
        self.app = app
        self.accounts = data_dir(root) / "accounts" / "accounts.json"

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope["scheme"] != "https" or scope["method"] != "POST"
                or scope["path"] not in _ROUTES):
            return await _reject(send, 404)
        # An external request must never bootstrap a fresh workspace.
        if not self.accounts.is_file():
            return await _reject(send, 503)
        return await self.app(scope, receive, send)


def _address(options):
    from .root_remote import _service_address

    host = getattr(options, "compute_host", "127.0.0.1")
    port = getattr(options, "compute_port", 8443)
    if not host or any(c in host for c in "/[]%") or not 1 <= port <= 65535:
        raise ValueError("Specify --compute-host and a fixed --compute-port from 1 to 65535")
    authority = f"[{host}]" if ":" in host else host
    origin = getattr(options, "compute_url", None)
    if origin is None and getattr(options, "public_host", None) is not None:
        from .mcp_service import public_origin
        origin = public_origin(options.public_host, port)
    if origin is None:
        origin = f"https://{authority}:{port}"
    target = _service_address(origin)
    if not target:
        raise ValueError("Specify --compute-url with a reachable HTTPS address for a wildcard listener")
    return host, port, target.rstrip("/")


def _name(label):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])


def _new_cert(key, subject, issuer, now, days, *, authority):
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=authority, path_length=0 if authority else None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=authority,
                                         crl_sign=authority, encipher_only=False, decipher_only=False), critical=True))


def _pem(key, cert):
    return cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _private_file(path):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (os.name == "nt" or not info.st_mode & 0o077))


def _valid_now(cert, now):
    if hasattr(cert, "not_valid_before_utc"):
        return cert.not_valid_before_utc <= now < cert.not_valid_after_utc
    return cert.not_valid_before <= now.replace(tzinfo=None) < cert.not_valid_after


def _authority(root, now):
    # Keep the trust anchor stable across restarts and listener address changes.
    directory = data_dir(root) / "tls"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Invalid compute TLS directory")
    path = directory / "compute-ca.pem"
    lock = directory / "compute-ca.lock"
    if lock.is_symlink():
        raise ValueError("Invalid compute TLS lock")
    with FileLock(lock, timeout=10):
        try:
            if not _private_file(path):
                raise ValueError("Check compute CA file permissions")
        except FileNotFoundError:
            key = ec.generate_private_key(ec.SECP256R1())
            name = _name("OperonSI Compute CA")
            cert = _new_cert(key, name, name, now, 3650, authority=True).sign(key, hashes.SHA256())
            fd, temp = tempfile.mkstemp(dir=directory)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(_pem(key, cert))
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp, path)
            finally:
                Path(temp).unlink(missing_ok=True)
            return key, cert
        material = path.read_bytes()
        cert = x509.load_pem_x509_certificate(material)
        key = serialization.load_pem_private_key(material, password=None)
        if (not isinstance(key, ec.EllipticCurvePrivateKey)
                or key.public_key().public_numbers() != cert.public_key().public_numbers()
                or not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
                or not _valid_now(cert, now)):
            raise ValueError("Invalid or expired compute CA")
        return key, cert


def _issued(root, host):
    now = datetime.now(timezone.utc)
    authority, ca = _authority(root, now)
    key = ec.generate_private_key(ec.SECP256R1())
    try:
        address = x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        address = x509.DNSName(host)
    cert = (_new_cert(key, _name("OperonSI Compute"), ca.subject, now, 365, authority=False)
            .add_extension(x509.SubjectAlternativeName([address]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(authority.public_key()), critical=False)
            .sign(authority, hashes.SHA256()))
    # Present the public issuer during TLS negotiation for fingerprint comparison.
    public_chain = cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM)
    material = public_chain + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return material, base64.b64encode(ca.public_bytes(serialization.Encoding.DER)).decode("ascii")


def _check_identity(server, certificate, host):
    """Exercise the installed chain and its advertised SAN before announcing readiness."""
    # Only this in-memory preflight trusts the supplied leaf. Connecting roots
    # independently validate the chain with their own trust configuration.
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.hostname_checks_common_name = False
    client.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    leaf = x509.load_pem_x509_certificate(Path(certificate).read_bytes())
    client.load_verify_locations(cadata=leaf.public_bytes(serialization.Encoding.DER))
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    caller = client.wrap_bio(incoming, outgoing, server_hostname=host)
    listener = server.wrap_bio(outgoing, incoming, server_side=True)
    for _ in range(8):
        try:
            caller.do_handshake()
            return
        except ssl.SSLWantReadError:
            try:
                listener.do_handshake()
            except ssl.SSLWantReadError:
                pass
    raise ValueError("Could not verify the advertised compute TLS identity")


def configure(root, options, app):
    import uvicorn

    host, port, url = _address(options)
    cert = getattr(options, "compute_cert", None)
    key = getattr(options, "compute_key", None)
    if (cert is None) != (key is None) or cert == "" or key == "":
        raise ValueError("Supply --compute-cert and --compute-key together")
    public = {"url": url}
    with tempfile.TemporaryDirectory(prefix="operonsi-compute-") as temporary:
        if cert is None:
            material, public["ca"] = _issued(root, urlsplit(url).hostname)
            fd, cert = tempfile.mkstemp(dir=temporary)
            with os.fdopen(fd, "wb") as handle:
                handle.write(material)
        # Avoid prompting for encrypted private keys, including on headless servers.
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=b"")
        config = uvicorn.Config(ComputeOnly(app, root), host=host, port=port, lifespan="off", ws="none",
                                proxy_headers=False, log_level="warning", ssl_certfile=cert, ssl_keyfile=key)
        config.load()
        if key is not None:
            _check_identity(config.ssl, cert, urlsplit(url).hostname)
    return config, public


async def bind(server, config):
    """Share the gateway lifetime and connection drain, without starting another worker."""
    loop = asyncio.get_running_loop()

    def protocol():
        return config.http_protocol_class(config=config, server_state=server.server_state,
                                          app_state=server.lifespan.state, _loop=loop)
    return await loop.create_server(protocol, host=config.host, port=config.port, ssl=config.ssl,
                                    backlog=config.backlog, start_serving=False)
