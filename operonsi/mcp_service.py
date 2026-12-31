"""Per-account MCP selection under docs/protocol/identity.md."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import account_settings
from .accounts import Accounts
from .paths import data_dir, secrets_dir

SCHEMA = "mcp-service/1"
FILE_NAME = "mcp-service.json"


def service_path(root: str | Path, *, account) -> Path:
    return account_settings.settings_path(data_dir(Path(root)), account)


def _service(selection=None):
    selection = selection or {}
    key_id = selection.get("key_id")
    return {"schema": SCHEMA, "enabled": bool(key_id), "key_id": key_id, "updated_at": selection.get("updated_at")}


def read_service(root: str | Path, *, account=None) -> dict[str, Any]:
    if account is None:
        return _service()
    try:
        with account_settings.edit(data_dir(Path(root)), account) as (settings, _):
            return _service(settings["mcp"])
    except (OSError, ValueError):
        return _service()


def write_service(root: str | Path, key_id: str, *, account) -> dict[str, Any]:
    data = data_dir(Path(root))
    with account_settings.edit(data, account) as (settings, current):
        accounts = Accounts(data, secrets_dir(Path(root)))
        if not any(key["key_id"] == key_id for key in accounts.list_mcp_keys(current["username"])):
            raise ValueError("Select an MCP key issued to this account")
        settings["mcp"] = {"key_id": key_id, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        return _service(settings["mcp"])


def clear_service(root: str | Path, *, account) -> dict[str, Any]:
    with account_settings.edit(data_dir(Path(root)), account) as (settings, _):
        settings["mcp"] = {"key_id": None, "updated_at": None}
        return _service()


def token_key_id(token: str) -> str | None:
    parts = str(token or "").split(".")
    if len(parts) == 3 and parts[0] == "mcp" and parts[1]:
        return parts[1]
    return None


# The only supported MCP transport is the authenticated Streamable HTTP
# endpoint.  Keep the client snippet in one place so CLI and the Studio both
# describe exactly the same connection.  OPERONSI_MCP_URL covers callers in the
# serving process; a small non-secret runtime record lets a separate CLI
# process discover the real address of a server bound to a non-default port.
STUDIO_PORT = 8765
COMPUTE_PORT = 8443
MCP_PORT = STUDIO_PORT
DEFAULT_MCP_URL = f"https://127.0.0.1:{MCP_PORT}/mcp"
MCP_URL_ENV = "OPERONSI_MCP_URL"
ENDPOINT_SCHEMA = "mcp-endpoint/1"
ENDPOINT_FILE_NAME = "mcp-endpoint.json"


def validate_endpoint(url: str) -> str:
    """Validate an advertised destination before attaching a bearer credential."""
    if (not isinstance(url, str) or not url.isascii() or not url.isprintable()
            or any(c in url for c in " \\@?#%")):
        raise ValueError("Invalid MCP service address")
    parsed = urlsplit(url)
    host = parsed.hostname
    if (not host or parsed.scheme not in ("http", "https") or parsed.port == 0
            or not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*/mcp", parsed.path)):
        raise ValueError("Expected a service URL ending in /mcp")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if (len(host) > 253 or host.split(".")[-1].isdigit()
                or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                           for label in host.split("."))):
            raise ValueError("Invalid service hostname") from None
    else:
        if address.is_unspecified:
            raise ValueError("A wildcard bind needs an explicit public service URL")
    authority = f"[{host}]" if ":" in host else host
    if parsed.port is not None:
        authority += f":{parsed.port}"
    if parsed.netloc.lower() != authority or parsed.scheme != "https":
        raise ValueError("Use HTTPS for every OperonSI connection")
    return url


def public_host(root) -> str | None:
    """Read the deployment name only at startup, never from an incoming Host header."""
    path = data_dir(root) / "public-host.json"
    try:
        if path.is_symlink():
            raise ValueError("Invalid public host file")
        item = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(item, dict) or set(item) != {"host"} or not isinstance(item["host"], str):
        raise ValueError("Invalid public host file")
    return item["host"]


def public_origin(host: str, port: int) -> str:
    if not isinstance(host, str) or not host or not re.fullmatch(r"[a-zA-Z0-9_.:-]+", host):
        raise ValueError("Specify a DNS name or IP address without a scheme, path or port")
    if ":" in host:
        host = "[" + str(ipaddress.IPv6Address(host)) + "]"
    origin = f"https://{host.lower()}:{port}"
    validate_endpoint(origin + "/mcp")
    return origin


def client_endpoint(endpoint: str | None = None, root: str | Path | None = None) -> str:
    if endpoint is None:
        endpoint = os.environ.get(MCP_URL_ENV)
    if endpoint is None:
        endpoint = read_runtime_endpoint(root) or DEFAULT_MCP_URL
    return validate_endpoint(endpoint)


def endpoint_path(root: str | Path) -> Path:
    return data_dir(root) / ENDPOINT_FILE_NAME


def _endpoint_alive(pid: int) -> bool:
    if not 0 < pid <= 2**31 - 1:
        return False
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # The process exists but belongs to someone else; it is still a live
        # candidate for a runtime endpoint record.
        return True
    except OSError:
        return False
    return True


def write_runtime_endpoint(root: str | Path, url: str, *, listeners=None, instance=None, trust_sha256=None, addresses=None) -> dict[str, Any]:
    """Record the live server's advertised MCP URL (never a credential)."""
    document = {
        "schema": ENDPOINT_SCHEMA,
        "url": validate_endpoint(url),
        "pid": os.getpid(),
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if trust_sha256 is not None:
        if not re.fullmatch("[0-9A-F]{64}", trust_sha256):
            raise ValueError("Invalid trust certificate fingerprint")
        document["trust_sha256"] = trust_sha256
    if addresses:
        document["addresses"] = list(addresses)
    if instance is not None:
        document["instance"] = instance
    if listeners is not None:
        document["listeners"] = _listeners(listeners)
    path = endpoint_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".mcp-endpoint-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    return document


def _live_record(root: str | Path | None) -> dict | None:
    """Ignore stale records without falling back from an unsafe live address."""
    if root is None:
        return None
    try:
        document = json.loads(endpoint_path(root).read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            return None
        url = document.get("url")
        if not isinstance(url, str):
            return None
        raw_pid = document.get("pid")
        if isinstance(raw_pid, bool):
            return None
        pid = int(raw_pid)
    except (OSError, TypeError, ValueError, OverflowError):
        return None
    if document.get("schema") != ENDPOINT_SCHEMA:
        return None
    return document if _endpoint_alive(pid) else None


def read_runtime_endpoint(root: str | Path | None) -> str | None:
    document = _live_record(root)
    return validate_endpoint(document["url"]) if document else None


def _listeners(value: Any) -> dict:
    """Return only the public listener fields in docs/protocol/remote-connection.md."""
    if not isinstance(value, dict) or set(value) != {"studio"}:
        raise ValueError("Invalid listener set")
    row = value["studio"]
    if not isinstance(row, dict):
        raise ValueError("Invalid listener")
    host, port, scheme, url = (row.get(key) for key in ("host", "port", "scheme", "url"))
    if (not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", host)
            or type(port) is not int or not 1 <= port <= 65535 or scheme != "https"
            or not isinstance(url, str) or not url.startswith("https://")):
        raise ValueError("Invalid listener configuration")
    validate_endpoint(url + "/mcp")
    return {"studio": dict(host=host, port=port, scheme=scheme, url=url)}


def read_listeners(root: str | Path | None) -> dict | None:
    document = _live_record(root)
    if not document or "listeners" not in document:
        return None
    try:
        listeners = _listeners(document["listeners"])
    except (TypeError, ValueError):
        return None
    return listeners if document["url"] == listeners["studio"]["url"] + "/mcp" else None


def clear_runtime_endpoint(root: str | Path | None) -> None:
    """Remove this process's endpoint record, leaving another live server alone."""
    if root is None:
        return
    path = endpoint_path(root)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            return
        raw_pid = document.get("pid")
        if isinstance(raw_pid, bool) or int(raw_pid) != os.getpid():
            return
        path.unlink()
    except (OSError, TypeError, ValueError, OverflowError):
        return


def client_config(token: str, endpoint: str | None = None, root: str | Path | None = None) -> dict[str, Any]:
    """Return a copy-pasteable MCP client config containing a fresh token.

    Callers must only hand this to the account that just issued ``token``.  The
    account store retains only the token hash; neither this function nor the
    runtime endpoint record writes the plaintext credential to disk.
    """
    url = client_endpoint(endpoint, root)
    return {
        "mcpServers": {
            "operonsi": {
                "type": "http",
                "url": url,
                "headers": {"Authorization": "Bearer %s" % token},
            }
        }
    }
