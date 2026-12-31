"""Trusted-origin admission shared by the desktop and headless application hosts.

A browser sends ``Origin`` on cross-origin requests and on same-origin writes;
the desktop build and the headless service must agree on which origins are
trusted, otherwise a deployment is either locked to one machine or silently
opened to the network.  The rules here are deliberately small:

* loopback origins (``127.0.0.1``, ``localhost``, ``::1``, any port) are trusted;
* extra origins come from ``server.allowed_origins`` in ``<data root>/config.json``
  and from ``OPERONSI_ALLOWED_ORIGINS`` (comma separated); both lists are merged;
* ``--allow-remote`` additionally trusts the machine's own resolved addresses so a
  LAN address or a reverse proxy works without pinning every interface address;
* ``Host`` must be trusted and must name the same host:port as ``Origin``;
* a request without ``Origin`` is not a browser origin decision (curl, MCP, CLI,
  top-level navigation) and is admitted, while write methods still need the
  session token (CSRF);
* a rejected origin is never reflected in a header, so the response cannot be
  used to probe which origins would be accepted.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import socket
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# UI sign-in and sign-out carry no session token yet; the UI session
# middleware enforces the bearer token before the request reaches these.
CSRF_EXEMPT_PREFIXES = ("/api/agent/", "/api/v1/", "/api/login", "/api/logout")
ENV_ALLOWED_ORIGINS = "OPERONSI_ALLOWED_ORIGINS"
CONFIG_SECTION = "server"
CONFIG_KEY = "allowed_origins"

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class OriginRule:
    """One configured origin; ``scheme``/``port`` are ``None`` when unspecified."""

    scheme: str | None
    host: str
    port: int | None

    def matches(self, scheme: str, host: str, port: int | None) -> bool:
        if self.scheme is not None and self.scheme != scheme:
            return False
        if self.host != host:
            return False
        expected = self.port if self.port is not None else _default_port(self.scheme or scheme)
        return expected == (port if port is not None else _default_port(scheme))

    def __str__(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        port = "" if self.port is None else f":{self.port}"
        scheme = f"{self.scheme}://" if self.scheme else ""
        return f"{scheme}{host}{port}"


@dataclass(frozen=True)
class Rejection:
    code: str
    message: str
    status: int = 403

    def response(self) -> JSONResponse:
        return JSONResponse({"code": self.code, "message": self.message}, status_code=self.status)


def _default_port(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def _strip_host(value: str) -> str:
    return str(value or "").strip().lower().rstrip(".")


def split_host(value: str) -> tuple[str | None, int | None]:
    """Split ``host``/``host:port``/``[v6]:port``; return ``(host, port)``."""
    text = _strip_host(value)
    if not text:
        return None, None
    port_text = ""
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return None, None
        host, rest = text[1:end], text[end + 1:]
        if rest and not rest.startswith(":"):
            return None, None
        port_text = rest[1:]
    elif text.count(":") == 1:
        host, port_text = text.split(":", 1)
    else:
        host = text
    host = _strip_host(host)
    if not host:
        return None, None
    if port_text:
        if not port_text.isdigit():
            return None, None
        number = int(port_text)
        if not 0 < number < 65536:
            return None, None
        return host, number
    return host, None


def parse_origin(value: str) -> OriginRule:
    """Parse one configured origin; raise ``ValueError`` for an unusable entry."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("allowed origin must not be empty")
    parts = urlsplit(text if "://" in text else "//" + text)
    scheme = (parts.scheme or "").lower() or None
    if scheme not in (None, "http", "https"):
        raise ValueError(f"allowed origin must use http or https: {text}")
    if parts.username or parts.password:
        raise ValueError(f"allowed origin must not carry credentials: {text}")
    if parts.query or parts.fragment or (parts.path not in ("", "/")):
        raise ValueError(f"allowed origin must not carry a path: {text}")
    host, port = split_host(parts.netloc)
    if host is None:
        raise ValueError(f"allowed origin must name a host: {text}")
    return OriginRule(scheme, host, port)


def parse_allowed_origins(values) -> tuple[OriginRule, ...]:
    """Normalize a list or comma-separated string into deduplicated rules."""
    if values is None:
        return ()
    if isinstance(values, str):
        values = values.split(",")
    if not isinstance(values, (list, tuple, set, frozenset)):
        raise ValueError(f"{CONFIG_SECTION}.{CONFIG_KEY} must be a list of origins")
    rules: list[OriginRule] = []
    for item in values:
        text = str(item).strip()
        if not text:
            continue
        rule = parse_origin(text)
        if rule not in rules:
            rules.append(rule)
    return tuple(rules)


def _values(value, label: str) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [part for part in value.split(",")]
    if isinstance(value, (list, tuple)):
        return list(value)
    raise ValueError(f"{label} must be a list of origins or a comma-separated string")


def load_allowed_origins(directory, environ=None) -> tuple[OriginRule, ...]:
    """Merge ``config.json`` ``server.allowed_origins`` and the environment variable.

    The file is read from the profile data root, the same place the UI keeps
    ``agent_scopes``; a missing or malformed file contributes no origins, so an
    unreadable whitelist fails closed instead of opening the service.
    """
    env = os.environ if environ is None else environ
    values: list = []
    path = Path(directory) / "config.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raw = None
    except ValueError:
        LOGGER.warning("ignoring malformed settings file %s; remote origins stay disabled", path)
        raw = None
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError(f"settings in {path.name} must be an object")
        section = raw.get(CONFIG_SECTION)
        if section is not None:
            if not isinstance(section, dict):
                raise ValueError(f"{CONFIG_SECTION} settings must be an object")
            values.extend(_values(section.get(CONFIG_KEY), f"{CONFIG_SECTION}.{CONFIG_KEY}"))
    values.extend(_values(env.get(ENV_ALLOWED_ORIGINS), ENV_ALLOWED_ORIGINS))
    return parse_allowed_origins(values)


@lru_cache(maxsize=1)
def local_addresses() -> frozenset[str]:
    """Addresses this machine resolves to, used only when remote access is explicit."""
    hosts: set[str] = set()
    try:
        hostname = socket.gethostname()
    except OSError:
        return frozenset()
    if hostname:
        hosts.add(hostname.split(".", 1)[0].lower())
    try:
        for info in socket.getaddrinfo(hostname, None):
            address = str(info[4][0]).split("%", 1)[0]
            host, _ = split_host(address)
            if host and host not in LOCAL_HOSTS:
                hosts.add(host)
    except OSError:
        pass
    return frozenset(host for host in hosts if host and host not in LOCAL_HOSTS)


@dataclass(frozen=True)
class AccessPolicy:
    """The origin/host decision table for one application host."""

    origins: tuple[OriginRule, ...] = ()
    allow_remote: bool = False
    testing: bool = False
    addresses: frozenset[str] = frozenset()

    @classmethod
    def from_settings(cls, settings) -> "AccessPolicy":
        allow_remote = bool(getattr(settings, "allow_remote", False))
        return cls(tuple(getattr(settings, "allowed_origins", ()) or ()),
                   allow_remote,
                   bool(getattr(settings, "testing", False)),
                   local_addresses() if allow_remote else frozenset())

    def trusted_host(self, hostname: str) -> bool:
        if hostname in LOCAL_HOSTS:
            return True
        if self.allow_remote and hostname in self.addresses:
            return True
        return any(rule.host == hostname for rule in self.origins)

    def trusted_origin(self, scheme: str, host: str, port: int | None) -> bool:
        if host in LOCAL_HOSTS:
            return True
        if self.allow_remote and host in self.addresses:
            return True
        return any(rule.matches(scheme, host, port) for rule in self.origins)


def _same_endpoint(host_header: str, scheme: str, origin_host: str, origin_port: int | None) -> bool:
    host, port = split_host(host_header)
    if host != origin_host:
        return False
    default = _default_port(scheme)
    return (port if port is not None else default) == (origin_port if origin_port is not None else default)


def _parse_origin_header(origin: str) -> tuple[str, str, int | None] | None:
    parts = urlsplit(origin)
    scheme = (parts.scheme or "").lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    return scheme, _strip_host(parts.hostname), port


def admit(request, policy: AccessPolicy, *, token: str | None = None,
          enforce_csrf: bool = False) -> Rejection | None:
    """Return a rejection for an untrusted request, or ``None`` when admitted."""
    if not policy.testing:
        host_header = request.headers.get("host") or request.url.netloc
        hostname, _ = split_host(host_header)
        if not hostname or not policy.trusted_host(hostname):
            return Rejection("host_not_allowed", "This application service does not accept the requested host.")
        origin = request.headers.get("origin")
        if origin:
            parsed = _parse_origin_header(origin)
            if parsed is None:
                return Rejection("origin_not_allowed", "The request origin is not allowed.")
            scheme, origin_host, origin_port = parsed
            if not policy.trusted_origin(scheme, origin_host, origin_port):
                return Rejection("origin_not_allowed", "The request origin is not allowed.")
            if not _same_endpoint(host_header, scheme, origin_host, origin_port):
                return Rejection("origin_host_mismatch", "The Origin header does not match the Host header.")
    if (enforce_csrf and token and request.method not in SAFE_METHODS and
            not request.url.path.startswith(CSRF_EXEMPT_PREFIXES)):
        if not hmac.compare_digest(request.headers.get("x-studio-token", ""), token):
            return Rejection("session_token_required", "This session token is missing or stale; refresh the page.")
    return None
