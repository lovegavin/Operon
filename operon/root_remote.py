"""Remote root profiles and the transport that reaches them.

Profiles are stored in the local root and viewed in the current account.

SSH and loopback send a JSON request
``{"method": ..., "params": ...}`` on stdin to B's hidden
``operon __remote-exec`` command and reads one JSON answer
``{"ok": true, "result": ...}`` or ``{"ok": false, "error": {...}}`` on stdout.

Channels:

* ``ssh`` - reaches a signed-in account's own files and queue. There is
  no transfer of a locally built plan to another root.
* ``loopback`` - test/embedded transport that runs ``exec`` as a local
  command; the command must run ``operon __remote-exec``.
* ``https`` - checks peer identity, sign-in and compute access at a fixed
  endpoint. An explicitly granted capsule run uses a separate endpoint.
  Registration alone makes no connection.

"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import shlex
import ssl
import stat
import subprocess
import time
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import remote_credentials, root_state, tree_registry
from .accounts import Accounts, AccountsError, USERNAME_PATTERN, _distinct_json_object
from .engine.fs import FileLock
from .mcp_service import validate_endpoint
from .paths import data_dir, secrets_dir

SCHEMA = "operon-root-remotes/1"
CHANNELS = ("ssh", "loopback", "https", "vpn")
TRANSPORTS = ("ssh", "loopback", "https")
_ROOT_ID = re.compile(r"root:[0-9a-f]{32}")
_HTTPS_REPLY_LIMIT = 16384
_COMPUTE_BINDING = re.compile(r"[0-9a-f]{64}")
_RUN_ENDPOINT = "/api/compute/run"
_RUN_STATES = ("queued", "started", "cancel_requested", "succeeded", "failed", "cancelled")
_RUN_ERRORS = {
    "invalid_argument", "invalid_plan", "quota_unavailable", "quota_exceeded", "budget_exhausted",
    "request_conflict", "target_changed", "not_found", "integrity_error", "remote_internal_error",
    "response_too_large", "request_too_large", "forbidden", "resume_unavailable", "asset_request_unavailable",
}
COMPUTE_ACCESS_FIELDS = {
    "root.info": set(),
    "auth.login": {"account", "password"},
    "compute.access": {"remote_session"},
    "auth.logout": {"remote_session", "expected_account", "expected_root_id", "expected_expires_at"},
}
# Caller-supplied fields only. compute.access uses the actor's stored session.
_SSH_PARAMS = {"root.info": set(), "auth.login": {"account", "password"}, "compute.access": set()}
DEFAULT_TARGET = "127.0.0.1:8443"
CONNECT_TIMEOUT = 15
EXEC_TIMEOUT = 120
REMOTE_EXEC_ARGV = ("bash", "-lc", "exec operon __remote-exec")


def _ssh_remote_command(profile):
    """Return the single remote command string SSH must run.

    The command is assembled here, with quoting, because ``ssh`` joins its
    arguments with spaces before the remote shell parses them again; passing
    ``bash -lc exec operon __remote-exec`` as separate arguments would make
    the remote shell run ``bash -lc exec`` and drop the rest.
    """

    root = (profile.get("remote_root") or "").strip()
    if root:
        clean = root.rstrip("/") or "/"
        launcher = clean + "/bin/operon"
        inner = "exec %s --root %s __remote-exec" % (
            shlex.quote(launcher),
            shlex.quote(clean),
        )
    else:
        inner = "exec operon __remote-exec"
    return "bash -lc " + shlex.quote(inner)

EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_STATE = 4
EXIT_REMOTE = 5

FILE_MODE = 0o600
DIR_MODE = 0o700

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

__all__ = [
    "public_profile",
    "CHANNELS",
    "CONNECT_TIMEOUT",
    "DEFAULT_TARGET",
    "EXEC_TIMEOUT",
    "EXIT_REMOTE",
    "EXIT_STATE",
    "EXIT_USAGE",
    "RemoteAdapter",
    "RemoteError",
    "RemoteProfile",
    "SCHEMA",
    "TRANSPORTS",
]


class RemoteError(Exception):
    """A coded remote-profile or transport failure.

    ``exit_code`` is the CLI status this failure should produce (2 usage,
    4 state, 5 remote); ``details`` is optional machine-readable context.
    """

    def __init__(self, code, message="", details=None, exit_code=EXIT_REMOTE):
        self.code = str(code)
        self.message = str(message or "")
        self.details = details
        self.exit_code = int(exit_code)
        super().__init__(self.message or self.code)

    def to_dict(self):
        return {"code": self.code, "message": self.message}


class ComputeAccessError(RemoteError):
    """A local grant or binding check failed before a compute request was sent."""


def _chmod(path, mode):
    if os.name != "posix":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _fsync_dir(path):
    if os.name != "posix":
        return
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _ensure_dir(path):
    path = Path(path)
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    path.mkdir(parents=True, exist_ok=True)
    for item in reversed(missing):
        _chmod(item, DIR_MODE)
    return path


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _session_current(expires_at):
    if not isinstance(expires_at, str):
        return False
    try:
        expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        return expires > datetime.now(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        # A missing, malformed or timezone-free expiry cannot establish validity.
        return False


def _service_address(target):
    """Normalize the stored HTTPS origin without contacting the service."""
    if not isinstance(target, str) or not re.fullmatch(r"https://[^/]+/?", target, re.I):
        return None
    origin = target.removesuffix("/")
    try:
        validate_endpoint(origin + "/mcp")
    except ValueError:
        return None
    # A final hexadecimal label can be interpreted as an IPv4 number.
    if re.search(r"(?:/|\.)0x[0-9a-f]*(?::[0-9]+)?$", origin, re.I):
        return None
    return origin.lower() + "/"


def _https_verified(profile):
    address = _service_address(profile.get("target"))
    return bool(address and address == profile.get("verified_address") and profile.get("last_connected")
                and _valid_string(profile.get("root_id"), _ROOT_ID))


def _https_exchange(profile, method, params, wait):
    """Use the saved HTTPS origin directly. No redirects or environment proxies."""
    if method not in COMPUTE_ACCESS_FIELDS:
        raise RemoteError("remote_method_forbidden", "This service only checks access", exit_code=EXIT_AUTH)
    if params.keys() != COMPUTE_ACCESS_FIELDS[method] or not all(isinstance(v, str) and v for v in params.values()):
        raise RemoteError("invalid_request", "Invalid compute service request", exit_code=EXIT_USAGE)
    address = _service_address(profile.get("target"))
    if not address:
        raise RemoteError("invalid_target", "Invalid HTTPS service address", exit_code=EXIT_USAGE)
    if method != "root.info" and not _https_verified(profile):
        raise RemoteError("remote_unverified", "Check the compute service identity first", exit_code=EXIT_STATE)
    pin = "" if method == "root.info" else profile["root_id"]
    request = json.dumps({"method": method, "params": params, "root_id": pin}).encode("utf-8")
    return _https_post(address, "/api/compute/access", request, wait, _HTTPS_REPLY_LIMIT)


def _https_post(address, path, request, wait, reply_limit):
    endpoint = urlsplit(address)
    try:
        with closing(http.client.HTTPSConnection(endpoint.hostname, endpoint.port,
                                                 timeout=min(wait, CONNECT_TIMEOUT),
                                                 context=ssl.create_default_context())) as connection:
            connection.request("POST", path, body=request,
                               headers={"Content-Type": "application/json", "Accept": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise RemoteError("remote_protocol_error", "Compute service did not accept the request")
            raw = response.read(reply_limit + 1)
            if len(raw) > reply_limit:
                raise RemoteError("remote_protocol_error", "Compute service response too large")
            reply = json.loads(raw.decode("utf-8"), object_pairs_hook=_distinct_json_object)
    except TimeoutError:
        raise RemoteError("remote_timeout", "Compute service did not respond in time") from None
    except ssl.SSLCertVerificationError:
        raise RemoteError("remote_unreachable", "Could not verify the compute service certificate") from None
    except (OSError, http.client.HTTPException):
        raise RemoteError("remote_unreachable", "Could not reach the HTTPS compute service") from None
    except (ValueError, RecursionError):
        raise RemoteError("remote_protocol_error", "Invalid compute service response") from None

    if isinstance(reply, dict):
        if reply.keys() == {"ok", "result"} and reply["ok"] is True and isinstance(reply["result"], dict):
            return reply["result"]
        if reply.keys() == {"ok", "error"} and reply["ok"] is False:
            error = reply["error"]
            if isinstance(error, dict) and error.keys() == {"code"} and isinstance(error["code"], str):
                code = error["code"]
                if code in {"account_disabled", "account_locked", "invalid_credentials", "account_unknown",
                            "remote_login_required", "remote_session_invalid", "remote_session_expired",
                            "remote_session_revoked", "permission_denied"}:
                    raise RemoteError(code, "The compute service denied access", exit_code=EXIT_AUTH)
                if (code in {"remote_target_changed", "root_identity_mismatch", "root_identity_unavailable",
                             "remote_method_forbidden", "invalid_request"}
                        or (path == _RUN_ENDPOINT and code in _RUN_ERRORS)):
                    raise RemoteError(code, "The compute service rejected the request")
    raise RemoteError("remote_protocol_error", "Invalid compute service response")


def _compute_access(profile, reply, *, login=False):
    fields = {"root_id", "account", "compute_granted", "analysis_submission"}
    if login:
        fields.update(("session_token", "expires_at"))
    granted = reply.get("compute_granted")
    allowed = reply.get("analysis_submission")
    if (reply.get("root_id") != profile["root_id"] or type(granted) is not bool
            or type(allowed) is not bool):
        raise RemoteError("remote_protocol_error", "Cannot verify compute access")
    access = {"compute_granted": granted, "analysis_submission": allowed}
    if reply.keys() == fields and not allowed:
        return access
    if (profile["channel"] != "https" or reply.keys() != fields | {"binding", "quota", "cost"}
            or not granted or not _valid_string(reply["binding"], _COMPUTE_BINDING)
            or type(reply["cost"]) is not int or reply["cost"] != 0):
        raise RemoteError("remote_protocol_error", "Unexpected peer capabilities")
    from .analysis_delegation import can_submit

    try:
        available = can_submit(reply["quota"])
    except ValueError:
        raise RemoteError("remote_protocol_error", "Invalid compute allocation") from None
    if allowed is not available:
        raise RemoteError("remote_protocol_error", "Inconsistent compute allocation")
    if not login:
        access["binding"] = reply["binding"]
    return dict(access, quota=reply["quota"], cost=0)


def _compute_request(method, request, plan):
    from .analysis import AnalysisError
    from .analysis_delegation import _check_request

    if method not in ("submit", "status", "fetch", "cancel", "request_assets"):
        raise RemoteError("remote_method_forbidden", "Unknown compute operation", exit_code=EXIT_AUTH)
    target = request.get("target") if isinstance(request, dict) else None
    if (not isinstance(target, dict) or target.keys() != {"root_id", "account", "binding"}
            or not _valid_string(target["root_id"], _ROOT_ID)
            or not _valid_string(target["account"], USERNAME_PATTERN)
            or not _valid_string(target["binding"], _COMPUTE_BINDING)):
        raise RemoteError("invalid_request", "Expected one approved capsule run", exit_code=EXIT_USAGE)
    try:
        _check_request(request, target)
    except AnalysisError as exc:
        raise RemoteError("invalid_request", "Expected one approved capsule run", exit_code=EXIT_USAGE) from exc
    if method != "submit" and plan is not None:
        raise RemoteError("invalid_request", "Only submit accepts a plan", exit_code=EXIT_USAGE)
    return dict(request, target=dict(target), **({"resume": dict(request["resume"])} if "resume" in request else {}))


def _compute_body(method, token, request, plan=None):
    from .analysis import _encode

    body = {"method": method, "remote_session": token, "request": request}
    if method == "submit":
        body["plan"] = plan
    try:
        encoded = _encode(body)
    except (ValueError, TypeError, RecursionError):
        raise RemoteError("invalid_request", "Cannot encode the compute request", exit_code=EXIT_USAGE) from None
    if len(encoded) > (4 * 1024 * 1024 if method == "submit" else _HTTPS_REPLY_LIMIT):
        raise RemoteError("request_too_large", "Compute request exceeds the size limit", exit_code=EXIT_USAGE)
    return encoded


def _display_target(profile):
    channel = profile.get("channel")
    if channel == "loopback":
        return "loopback"
    if channel == "ssh":
        host = profile.get("ssh_host") or ""
        user = profile.get("ssh_user") or ""
        if re.fullmatch(r"[\w.:\[\]%-]+", host) and re.fullmatch(r"[\w.-]*", user):
            return (user + "@" if user else "") + host
        return "-"
    # Never echo URL userinfo, paths, queries or fragments from a saved profile.
    target = profile.get("target") or ""
    try:
        parsed = urlsplit(target if "://" in target else "//" + target)
        host = parsed.hostname
        if not host:
            return "-"
        label = "[%s]" % host if ":" in host else host
        return label + (":%s" % parsed.port if parsed.port is not None else "")
    except ValueError:
        return "-"


def public_profile(profile, *, can_connect):
    """Project an actor-filtered local snapshot; never probe or return credentials."""
    row = {key: profile.get(key) or "" for key in (
        "name", "channel", "account", "root_id", "version", "last_connected",
        "created_by", "created_at", "session_expires_at",
    )}
    if row["channel"] == "https":
        address = _service_address(profile.get("target"))
        row["analysis_submission"] = False
        if address:
            row["service_address"] = address
        if not _https_verified(profile):
            # A stored address, including one with legacy RPC metadata, has no verified identity.
            row.update(account="", accounts={}, root_id="", version="", last_connected="", session_expires_at="",
                       transport_supported=bool(address), identity_verified=False, logged_in=False, selectable=False,
                       display_target=_display_target(profile) if address else "-",
                       state="unverified" if address else "unsupported",
                       next_action="remote.connect" if address and can_connect else None)
            return row

    supported = row["channel"] in TRANSPORTS
    verified = bool(supported and row["root_id"].strip() and row["last_connected"])
    if not supported:
        state, action = "unsupported", None
    elif not verified:
        state, action = "unverified", "remote.connect" if can_connect else None
    elif not row["account"] or not profile.get("session_saved"):
        state, action = "sign_in_required", "remote.login"
    elif not _session_current(row["session_expires_at"]):
        state, action = "expired", "remote.login"
    else:
        state, action = "saved", "remote.check"
    row.update(
        accounts={name: {"account": name, "expires_at": saved.get("expires_at") or ""}
                  for name, saved in (profile.get("accounts") or {}).items()},
        display_target=_display_target(profile), transport_supported=supported,
        identity_verified=verified, state=state, next_action=action,
        logged_in=state == "saved", selectable=False,
    )
    return row


def _check_name(name):
    if not isinstance(name, str) or not _NAME_PATTERN.fullmatch(name):
        raise RemoteError(
            "invalid_name",
            "remote name must match %s" % _NAME_PATTERN.pattern,
            exit_code=EXIT_USAGE,
        )
    return name


@dataclass
class RemoteProfile:
    """The persisted description of one remote root."""

    name: str
    channel: str
    ssh_host: str = ""
    ssh_user: str = ""
    remote_root: str = ""
    identity: str = ""
    target: str = DEFAULT_TARGET
    account: str = ""
    exec: str = ""
    root_id: str = ""
    version: str = ""
    created_at: str = ""
    created_by: str = ""
    last_connected: str = ""
    profile_id: str = ""
    actor_sessions: dict = field(default_factory=dict)
    verified_address: str = ""

    def to_dict(self):
        row = asdict(self)
        if not row["verified_address"]:
            del row["verified_address"]
        return row

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise RemoteError("state_corrupt", "remote profile is not a JSON object")
        known = {item.name for item in fields(cls)}
        if data.keys() - known - {"accounts", "session_token", "session_expires_at"}:
            raise _corrupt()
        return cls(**{key: data[key] for key in data if key in known})


def _destination(profile):
    # Include the concrete transport, not just the administrator's display alias.
    fields = ("profile_id", "name", "channel", "root_id", "ssh_host", "ssh_user", "identity",
              "remote_root", "target", "exec", "created_at")
    if profile.get("channel") == "https":
        fields += ("verified_address",)
    data = json.dumps([profile.get(key, "") for key in fields], separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def _binding(profile, actor, bucket, saved):
    return {
        "source": bucket["local_root_id"], "actor": actor, "generation": bucket["peer_generation"],
        "destination": _destination(profile), "account": saved["account"], "expires_at": saved["expires_at"],
    }


def _entries(profile):
    for actor, bucket in profile["actor_sessions"].items():
        for saved in bucket["accounts"].values():
            yield _binding(profile, actor, bucket, saved), saved["credential_ref"]


def _corrupt():
    return RemoteError("state_corrupt", "Invalid saved connection. Check the local profile.", exit_code=EXIT_STATE)


def _valid_string(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value)


class _LoginStorage:
    """Publish references only after the private records can be read back."""

    def __init__(self, root):
        self.secrets = secrets_dir(root)

    def discard(self, entries):
        for binding, ref in entries:
            try:
                remote_credentials.discard(self.secrets, binding, ref)
            except remote_credentials.CredentialError:
                # A missing or replaced entry cannot authorize a deletion.
                continue

    @contextmanager
    def publish(self):
        created = []
        try:
            def add(binding, token):
                ref = remote_credentials.store(self.secrets, binding, token)
                created.append((binding, ref))
                return ref

            yield add
        except BaseException as error:
            self.discard(created)
            if isinstance(error, (remote_credentials.CredentialError, OSError)):
                raise RemoteError("state_unwritable", "Could not save the private sign-in",
                                  exit_code=EXIT_STATE) from None
            raise

    def read(self, profile, actor, bucket, saved):
        try:
            return remote_credentials.read(self.secrets, _binding(profile, actor, bucket, saved),
                                           saved["credential_ref"])
        except remote_credentials.CredentialError:
            return None


class RemoteAdapter:
    """Read, write and call the remote roots of one data directory."""

    def __init__(self, root, data_root, actor=None):
        self.root = Path(root).expanduser()
        self.data_root = Path(data_root).expanduser()
        self.directory = self.data_root / "root" / "remotes"
        self.actor = actor
        self._credentials = _LoginStorage(self.root)

    @contextmanager
    def _locked(self):
        try:
            lock = self.directory / ".profiles.lock"
            for path in (self.directory.parent, self.directory, lock):
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    continue
                if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        or (path == lock and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
                        or (path != lock and not stat.S_ISDIR(info.st_mode))):
                    raise _corrupt()
            _ensure_dir(self.directory)
            with FileLock(lock, timeout=15):
                yield
        except OSError:
            raise RemoteError("state_unwritable", "Cannot update saved connections", exit_code=EXIT_STATE) from None

    def _view(self, profile):
        if profile["channel"] == "https" and not _https_verified(profile):
            view = {k: v for k, v in profile.items() if k != "actor_sessions"}
            view.update(account="", root_id="", version="", last_connected="", accounts={},
                        session_saved=False, session_expires_at="")
            return view
        actor = self.actor
        bucket = self._actor_bucket(profile)
        accounts = {}
        for account, saved in bucket.get("accounts", {}).items():
            if self._credentials.read(profile, actor, bucket, saved):
                accounts[account] = {"account": account, "expires_at": saved["expires_at"]}
        active = bucket.get("account", "")
        if active not in accounts:
            active = ""
        view = {k: v for k, v in profile.items() if k != "actor_sessions"}
        view.update(accounts=accounts, account=active or (profile["account"] if actor is None else ""),
                    session_saved=bool(active), session_expires_at=accounts.get(active, {}).get("expires_at", ""))
        return view

    def _require(self, name):
        path = self.profile_path(name)
        if not path.is_file():
            raise RemoteError(
                "remote_unknown", "no remote named %r" % name, exit_code=EXIT_STATE
            )
        return self._read(path)

    def _actor_bucket(self, profile, *, for_login=False):
        actor = self.actor
        try:
            generation = None
            if actor:
                accounts = Accounts(self.data_root, secrets_dir(self.root))
                generation = accounts.peer_generation(actor, initialize=for_login)
        except AccountsError as error:
            if error.code not in ("account_unknown", "account_disabled", "username_invalid"):
                raise RemoteError(error.code, str(error), exit_code=EXIT_STATE) from error
            generation = None
        if not generation:
            if for_login:
                raise RemoteError(
                    "remote_login_required", "sign in to this root before saving a remote session",
                    exit_code=EXIT_AUTH,
                )
            return {}
        entry = profile["actor_sessions"].get(actor)
        source = self.local_root_id() if for_login else root_state.runtime_fingerprint(self.root, self.data_root)
        if (entry and source and entry.get("peer_generation") == generation
                and entry.get("local_root_id") == source):
            return entry
        if not for_login:
            return {}
        entry = {"local_root_id": source, "peer_generation": generation, "accounts": {}, "account": ""}
        profile["actor_sessions"][actor] = entry
        return entry

    def _session_for(self, view):
        with self._locked():
            profile = self._require(view["name"])
            actor = self.actor
            bucket = self._actor_bucket(profile)
            if not bucket:
                raise RemoteError("remote_login_required", "Sign in with remote.login", exit_code=EXIT_AUTH)
            account = bucket["account"]
            saved = bucket["accounts"].get(account)
            if (not saved or _destination(profile) != _destination(view) or view.get("account") != account
                    or view.get("session_expires_at") != saved["expires_at"]):
                raise RemoteError("remote_target_changed", "Review the selected connection again", exit_code=EXIT_STATE)
            token = self._credentials.read(profile, actor, bucket, saved)
            if not token or not _session_current(saved["expires_at"]):
                raise RemoteError("remote_login_required", "Sign in with remote.login", exit_code=EXIT_AUTH)
            return token

    # -- local identity ------------------------------------------------
    def local_root_id(self):
        """This root's own identity, created once and then stable.

        Uses the root's existing installation identity (``data/root_id``) and
        exposes it in the same ``root:<hex>`` form the gateway and trees use.
        """

        tree_registry.root_id(self.root)
        fingerprint = root_state.runtime_fingerprint(self.root, self.data_root)
        if not fingerprint:
            raise RemoteError(
                "root_identity_unavailable",
                "this root has no readable identity at %s" % (data_dir(self.root),),
            )
        return fingerprint

    # -- storage -------------------------------------------------------
    def profile_path(self, name):
        return self.directory / (_check_name(name) + ".json")

    def list(self):
        profiles = []
        if self.directory.is_dir():
            for path in sorted(self.directory.iterdir()):
                if not path.is_file() or not path.name.endswith(".json"):
                    continue
                name = path.name[:-5]
                if not _NAME_PATTERN.fullmatch(name):
                    continue
                profiles.append(self._read(path))
        profiles.sort(key=lambda item: item["name"])
        return [self._view(profile) for profile in profiles]

    def saved_https_aliases(self):
        """Project unambiguous labels only; do not migrate profiles, read credentials or probe a peer."""
        if not self.actor:
            return {}
        aliases = {}
        try:
            for directory in (self.directory.parent, self.directory):
                info = directory.lstat()
                if (not stat.S_ISDIR(info.st_mode)
                        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    return {}
            for path in self.directory.iterdir():
                if path.suffix != ".json" or not _NAME_PATTERN.fullmatch(path.stem):
                    continue
                profile, _ = self._profile_document(path)
                if profile["channel"] != "https" or not _https_verified(profile):
                    continue
                sessions = profile["actor_sessions"]
                if not isinstance(sessions, dict) or not isinstance(sessions.get(self.actor), dict):
                    continue
                bucket = self._actor_bucket(profile)
                account, entries = bucket.get("account"), bucket.get("accounts")
                if not _valid_string(account, USERNAME_PATTERN) or not isinstance(entries, dict):
                    continue
                saved = entries.get(account)
                if (not isinstance(saved, dict) or saved.get("account") != account
                        or not _valid_string(saved.get("credential_ref"), re.compile("[0-9a-f]{64}"))):
                    continue
                key = profile["root_id"], account
                aliases[key] = profile["name"] if key not in aliases else None
        except (RemoteError, OSError):
            return {}
        return {key: alias for key, alias in aliases.items() if alias}

    def get(self, name):
        return self._view(self._require(name))

    def remove(self, name):
        with self._locked():
            profile = self._require(name)
            view = self._view(profile)
            self.profile_path(name).unlink()
            _fsync_dir(self.directory)
            self._credentials.discard(_entries(profile))
            return view

    @staticmethod
    def _profile_document(path):
        try:
            info = path.lstat()
            if (info.st_nlink != 1 or not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise _corrupt()
            with path.open("r", encoding="utf-8") as handle:
                document = json.load(handle, object_pairs_hook=_distinct_json_object)
            profile = RemoteProfile.from_dict(document).to_dict()
            if profile["name"] != path.stem or profile["channel"] not in CHANNELS:
                raise _corrupt()
            if any(not isinstance(v, str) for k, v in profile.items() if k != "actor_sessions"):
                raise _corrupt()
            return profile, document
        except (ValueError, RecursionError, TypeError, KeyError, OSError):
            raise _corrupt() from None

    def _read(self, path):
        with self._locked():
            try:
                profile, document = self._profile_document(path)
                return self._upgrade(profile, document)
            except (ValueError, RecursionError, TypeError, KeyError, OSError):
                raise _corrupt() from None

    def _upgrade(self, profile, document):
        sessions = profile["actor_sessions"]
        if not isinstance(sessions, dict):
            raise _corrupt()
        # Top-level sessions from before local identity binding cannot be
        # assigned to any current account. Keep the connection, require sign-in.
        changed = bool({"accounts", "session_token", "session_expires_at"} & document.keys())
        if "profile_id" not in document:
            profile["profile_id"] = secrets.token_hex(32)
            changed = True
        elif not _valid_string(profile["profile_id"], re.compile("[0-9a-f]{64}")):
            raise _corrupt()
        with self._credentials.publish() as store:
            for actor, bucket in list(sessions.items()):
                if (not _valid_string(actor, USERNAME_PATTERN) or not isinstance(bucket, dict)
                        or bucket.keys() - {"peer_generation", "local_root_id", "account", "accounts"}):
                    raise _corrupt()
                if "peer_generation" not in bucket:
                    del sessions[actor]
                    changed = True
                    continue
                if (not _valid_string(bucket["peer_generation"], re.compile("[0-9a-f]{32}"))
                        or not isinstance(bucket.get("accounts"), dict)
                        or not bucket["accounts"] or not isinstance(bucket.get("account"), str)
                        or (bucket["account"] and bucket["account"] not in bucket["accounts"])):
                    raise _corrupt()
                for account, entry in bucket["accounts"].items():
                    if (not _valid_string(account, USERNAME_PATTERN) or not isinstance(entry, dict)
                            or entry.get("account") != account or not isinstance(entry.get("expires_at"), str)):
                        raise _corrupt()
                    if "session_token" in entry:
                        if "credential_ref" in entry or not profile["root_id"]:
                            raise _corrupt()
                        if "local_root_id" not in bucket:
                            bucket["local_root_id"] = self.local_root_id()
                        entry["credential_ref"] = store(_binding(profile, actor, bucket, entry),
                                                        entry.pop("session_token"))
                        changed = True
                    if (not _valid_string(bucket.get("local_root_id"), re.compile("root:[0-9a-f]{32}"))
                            or set(entry) != {"account", "credential_ref", "expires_at"}
                            or not _valid_string(entry["credential_ref"], re.compile("[0-9a-f]{64}"))):
                        raise _corrupt()
            if changed:
                self._write(profile)
        return profile

    def _write(self, profile):
        path = self.profile_path(profile["name"])
        payload = json.dumps(
            profile, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8") + b"\n"
        _ensure_dir(self.directory)
        temporary = self.directory / (
            ".%s.tmp-%d-%d" % (profile["name"], os.getpid(), time.time_ns())
        )
        try:
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE
            )
            try:
                view = memoryview(payload)
                while view:
                    written = os.write(descriptor, view)
                    if written <= 0:
                        raise OSError("short write")
                    view = view[written:]
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            _chmod(temporary, FILE_MODE)
            os.replace(temporary, path)
            _fsync_dir(self.directory)
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    # -- creation ------------------------------------------------------
    def add(
        self,
        name,
        channel,
        ssh_host=None,
        ssh_user=None,
        identity=None,
        target=None,
        account=None,
        exec=None,
        remote_root=None,
        password=None,
        created_by="",
    ):
        """Register HTTPS locally. SSH and loopback probe before saving.

        ``password`` is never stored. Failed probes leave no profile behind.
        """

        name = _check_name(name)
        if name == "local":
            raise RemoteError("invalid_name", "local is reserved for this root", exit_code=EXIT_USAGE)
        if channel not in CHANNELS:
            raise RemoteError(
                "invalid_channel",
                "channel must be one of " + ", ".join(CHANNELS),
                exit_code=EXIT_USAGE,
            )
        if self.profile_path(name).exists():
            raise RemoteError(
                "remote_exists", "remote %r already exists" % name, exit_code=EXIT_STATE
            )
        ssh_host = (ssh_host or "").strip()
        ssh_user = (ssh_user or "").strip()
        identity = (identity or "").strip()
        if channel == "https":
            target = _service_address(target)
            if not target:
                raise RemoteError("invalid_target", "provide an HTTPS origin, e.g. https://lab.example:8443, "
                                  "without credentials, path, query or fragment", exit_code=EXIT_USAGE)
            if ssh_host or ssh_user or identity or remote_root or exec or account or password:
                raise RemoteError("invalid_target", "HTTPS registration accepts only a compute service address. "
                                  "Omit account, password, SSH and command options.", exit_code=EXIT_USAGE)
        else:
            target = (target or DEFAULT_TARGET).strip() or DEFAULT_TARGET
        account = (account or "").strip()
        command = (exec or "").strip()
        remote_root = (remote_root or "").strip()
        if any(symbol in target for symbol in ("@", "?", "#", "\n", "\r")):
            raise RemoteError("invalid_target", "use an endpoint without credentials, query or fragment", exit_code=EXIT_USAGE)
        if channel == "ssh" and not ssh_host:
            raise RemoteError(
                "invalid_host",
                "ssh_host is required for the ssh channel",
                exit_code=EXIT_USAGE,
            )
        if channel == "loopback" and not command:
            raise RemoteError(
                "invalid_exec",
                "exec is required for the loopback channel",
                exit_code=EXIT_USAGE,
            )
        profile = RemoteProfile(
            profile_id=secrets.token_hex(32),
            name=name,
            channel=channel,
            ssh_host=ssh_host,
            ssh_user=ssh_user,
            identity=identity,
            target=target,
            account=account,
            exec=command,
            remote_root=remote_root,
            created_at=_now_iso(),
            created_by=(created_by or "").strip(),
        ).to_dict()
        if channel in ("ssh", "loopback"):
            info = self.probe(profile)
            profile["root_id"] = info["root_id"]
            profile["version"] = info["version"]
            profile["last_connected"] = _now_iso()
        with self._locked():
            if self.profile_path(name).exists():
                raise RemoteError("remote_exists", "remote already exists", exit_code=EXIT_STATE)
            self._write(profile)
        return self._view(profile)

    def require_transport(self, profile, *, probe=False):
        """Resolve an RPC profile locally before requesting credentials or work."""
        profile = self._profile(profile)
        if profile.get("channel") == "https":
            if not _service_address(profile.get("target")):
                raise RemoteError("invalid_target", "Invalid HTTPS service address", exit_code=EXIT_USAGE)
            if not probe and not _https_verified(profile):
                raise RemoteError("remote_unverified", "Ask an administrator to verify this service with remote.connect",
                                  exit_code=EXIT_STATE)
        if profile.get("channel") in TRANSPORTS:
            return profile
        raise RemoteError("remote_unsupported_channel", "This channel has no RPC transport. Profile not contacted.")

    def login(self, name, password, username=None, *, expected_root_id=None, expected_service_address=None):
        """Sign one peer account in and remember its session for later use."""

        profile = self.require_transport(self._require(name))
        if expected_root_id is not None or expected_service_address is not None:
            if (profile["channel"] != "https" or expected_root_id != profile["root_id"]
                    or expected_service_address != profile["verified_address"]):
                raise RemoteError("remote_target_changed", "Review the selected compute service again",
                                  exit_code=EXIT_STATE)
        if not isinstance(password, str) or not password:
            raise RemoteError("password_required", "remote login needs a password", exit_code=EXIT_USAGE)
        account = str(username or "").strip()
        if profile["channel"] != "https":
            account = account or str(profile.get("account") or "")
        elif account and not _valid_string(account, USERNAME_PATTERN):
            raise RemoteError("invalid_request", "Invalid remote account name", exit_code=EXIT_USAGE)
        if not account:
            raise RemoteError(
                "remote_account_missing",
                "remote %r has no account; supply a username" % name,
                exit_code=EXIT_USAGE,
            )
        actor = self.actor
        with self._locked():
            first = self._actor_bucket(profile, for_login=True)
        self._verify_destination(profile)
        result = self.execute(profile, "auth.login", {"account": account, "password": password})
        access = {}
        if profile["channel"] == "https":
            access = _compute_access(profile, result, login=True)
        with self._locked():
            current = self._require(name)
            if self.actor != actor or _destination(profile) != _destination(current):
                raise RemoteError("remote_target_changed", "Review the connection again", exit_code=EXIT_STATE)
            old = list(_entries(current))
            bucket = self._actor_bucket(current, for_login=True)
            if any(first[k] != bucket[k] for k in ("peer_generation", "local_root_id")):
                raise RemoteError("remote_login_required", "Local account changed during login", exit_code=EXIT_AUTH)
            expires = result.get("expires_at")
            if (result.get("account") != account or not _session_current(expires)
                    or not _valid_string(account, USERNAME_PATTERN)
                    or not _valid_string(result.get("session_token"), re.compile("rses1_[0-9a-f]{64}"))):
                raise RemoteError("remote_protocol_error", "Invalid sign-in response")
            saved = {"account": account, "expires_at": expires}
            with self._credentials.publish() as store:
                saved["credential_ref"] = store(_binding(current, actor, bucket, saved), result["session_token"])
                bucket["accounts"][account] = saved
                bucket["account"] = account
                if self.actor != actor or self._actor_bucket(current) is not bucket:
                    raise RemoteError("remote_login_required", "Local account changed during login", exit_code=EXIT_AUTH)
                self._write(current)
            refs = {ref for _, ref in _entries(current)}
            self._credentials.discard((binding, ref) for binding, ref in old if ref not in refs)
            return {"name": name, "account": account, "expires_at": expires,
                    "root_id": current["root_id"], "accounts": sorted(self._view(current)["accounts"]), **access}

    def logout(self, name, *, expected_root_id, expected_account, expected_expires_at, local_only=False):
        """End one actor's saved sign-in without changing any other selection."""
        if (type(local_only) is not bool or not _valid_string(expected_account, USERNAME_PATTERN)
                or not all(isinstance(v, str) and v for v in (expected_root_id, expected_expires_at))):
            raise RemoteError("invalid_request", "Select a saved account from remote.show", exit_code=EXIT_USAGE)

        actor = self.actor

        def changed():
            return RemoteError("remote_target_changed", "Sign-in changed. Check remote.show again",
                               exit_code=EXIT_STATE)

        with self._locked():
            profile = self.require_transport(self._require(name))
            bucket = self._actor_bucket(profile)
            saved = bucket.get("accounts", {}).get(expected_account)
            if not saved:
                raise RemoteError("remote_account_not_signed_in", "No such saved sign-in", exit_code=EXIT_STATE)
            if profile["root_id"] != expected_root_id or saved["expires_at"] != expected_expires_at:
                raise changed()
            binding = _binding(profile, actor, bucket, saved)

        def current():
            latest = self._require(name)
            selected = self._actor_bucket(latest)
            if (self.actor != actor or selected.get("accounts", {}).get(expected_account) != saved
                    or _binding(latest, actor, selected, saved) != binding):
                raise changed()
            return latest, selected

        if not local_only:
            # Never hold a local profile lock over a network round trip.
            self._verify_destination(profile)
            with self._locked():
                latest, selected = current()
                token = self._credentials.read(latest, actor, selected, saved)
                if not token:
                    raise changed()
            reply = self._exchange(profile, "auth.logout", {
                "remote_session": token, "expected_account": expected_account,
                "expected_root_id": expected_root_id, "expected_expires_at": expected_expires_at,
            }, EXEC_TIMEOUT)
            if (reply.keys() != {"root_id", "account", "revoked"} or reply["revoked"] is not True
                    or reply["root_id"] != expected_root_id or reply["account"] != expected_account):
                raise RemoteError("remote_protocol_error", "Cannot confirm remote sign-out. Refresh and retry")

        with self._locked():
            latest, selected = current()
            accounts = selected["accounts"]
            previous = selected["account"]
            del accounts[expected_account]
            if not accounts:
                del latest["actor_sessions"][actor]
            elif previous == expected_account:
                selected["account"] = ""
            self._write(latest)
            try:
                remote_credentials.discard(self._credentials.secrets, binding, saved["credential_ref"])
            except remote_credentials.CredentialError:
                # Retain a retry path if the private file is temporarily locked.
                accounts[expected_account] = saved
                selected["account"] = previous
                latest["actor_sessions"][actor] = selected
                self._write(latest)
                raise RemoteError("state_unwritable", "Cannot remove the saved sign-in. Retry sign-out",
                                  exit_code=EXIT_STATE) from None
        return {"name": name, "root_id": expected_root_id, "account": expected_account,
                "local_removed": True, "remote_revoked": None if local_only else True}

    def use_account(self, name, account):
        """Select a sign-in belonging to the current local account."""
        with self._locked():
            profile = self.require_transport(self._require(name))
            bucket = self._actor_bucket(profile)
            saved = bucket.get("accounts", {}).get(account)
            if (not saved or not _session_current(saved["expires_at"])
                    or not self._credentials.read(profile, self.actor, bucket, saved)):
                raise RemoteError("remote_account_not_signed_in", "Sign in to this account with remote.login",
                                  exit_code=EXIT_STATE)
            bucket["account"] = account
            self._write(profile)
            return {"name": name, "account": account, "expires_at": saved["expires_at"], "root_id": profile["root_id"]}

    def connect(self, name):
        profile = self._require(name)
        info = self.probe(self._view(profile))
        with self._locked():
            latest = self._require(name)
            if _destination(profile) != _destination(latest):
                raise RemoteError("remote_target_changed", "Review the connection again", exit_code=EXIT_STATE)
            if latest["channel"] == "https":
                latest.update(verified_address=_service_address(latest["target"]), account="")
            latest.update(root_id=info["root_id"], version=info["version"], last_connected=_now_iso())
            self._write(latest)
            return self._view(latest)

    # -- transport -----------------------------------------------------
    def _profile(self, profile):
        if isinstance(profile, RemoteProfile):
            return profile.to_dict()
        if isinstance(profile, str):
            return self.get(profile)
        if isinstance(profile, dict) and "name" in profile:
            return dict(profile)
        raise RemoteError("invalid_profile", "profile must be a name, dict or RemoteProfile")

    def _command(self, profile):
        channel = profile.get("channel")
        if channel == "loopback":
            command = shlex.split(profile.get("exec") or "")
            if not command:
                raise RemoteError("invalid_exec", "the loopback profile has no exec command")
            return command
        if channel == "ssh":
            host = (profile.get("ssh_host") or "").strip()
            if not host:
                raise RemoteError("invalid_host", "the ssh profile has no ssh_host")
            user = (profile.get("ssh_user") or "").strip()
            if host.startswith("-") or user.startswith("-") or _display_target(profile) == "-":
                raise RemoteError("invalid_host", "invalid SSH destination", exit_code=EXIT_USAGE)
            destination = (user + "@" + host) if user else host
            command = [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "ConnectTimeout=%d" % CONNECT_TIMEOUT,
            ]
            identity = (profile.get("identity") or "").strip()
            if identity:
                command.extend(["-i", os.path.expanduser(identity)])
            command.append(destination)
            command.append(_ssh_remote_command(profile))
            return command
        raise RemoteError(
            "remote_unsupported_channel",
            "the %s channel has no client transport in this release; "
            "profile %r was not contacted" % (channel, profile.get("name")),
        )

    @staticmethod
    def _check_method(profile, method):
        if method not in _SSH_PARAMS and not (
            method == "task.progress" and profile["channel"] == "loopback"
        ):
            raise RemoteError("remote_method_forbidden", "Remote method is unavailable. No work sent.",
                              details={"method": method}, exit_code=EXIT_AUTH)

    def execute(self, profile, method, params=None, *, timeout=None):
        """Call one method on the remote root and return its result object."""

        profile = self.require_transport(profile, probe=method == "root.info")
        wait = EXEC_TIMEOUT if timeout is None else int(timeout)
        if not isinstance(method, str) or not method.strip():
            raise RemoteError(
                "invalid_method", "method must be a non-empty string", exit_code=EXIT_USAGE
            )
        self._check_method(profile, method)
        params = dict(params or {})
        if method in _SSH_PARAMS:
            if params.keys() != _SSH_PARAMS[method] or not all(isinstance(v, str) for v in params.values()):
                raise RemoteError("invalid_request", "Unexpected workspace parameters", exit_code=EXIT_USAGE)
        elif set(params) - {"kind", "_client_task_id"} or not all(isinstance(v, str) for v in params.values()):
            raise RemoteError("invalid_request", "Unexpected history parameters", exit_code=EXIT_USAGE)
        if method not in ("auth.login", "root.info"):
            params["remote_session"] = self._session_for(profile)
        return self._exchange(profile, method, params, wait)

    def workspace(self, name, action, arguments, *, expected_root_id, expected_account):
        """Operate only in the selected SSH account. Do not expose a generic RPC tool."""
        from .analysis import AnalysisError
        from .workspace_actions import validate, validate_result

        try:
            validate(action, arguments)
        except AnalysisError as error:
            raise RemoteError(error.code, str(error), exit_code=EXIT_USAGE) from None
        if action == "submit" and arguments.get("retain_forms") is False:
            arguments = {key: value for key, value in arguments.items() if key != "retain_forms"}
        profile = self.get(name)
        if profile["channel"] != "ssh":
            raise RemoteError("remote_unsupported_channel", "Select a signed-in SSH workspace", exit_code=EXIT_USAGE)
        self._confirm_destination(profile, expected_root_id, expected_account)
        try:
            self._verify_destination(profile, require_login=True)
        except RemoteError as error:
            raise RemoteError(error.code, "Check the SSH target and sign in again", exit_code=error.exit_code) from None
        token = self._session_for(profile)
        params = {"remote_session": token, "expected_root_id": expected_root_id,
                  "expected_account": expected_account, "arguments": arguments}
        reply = self._exchange(profile, "workspace." + action, params, EXEC_TIMEOUT)
        if self._session_for(profile) != token:
            raise RemoteError("remote_target_changed", "Sign-in changed. Review the workspace again", exit_code=EXIT_AUTH)
        if reply.get("root_id") != expected_root_id or reply.get("account") != expected_account:
            raise RemoteError("remote_target_changed", "Check the target identity and account again")
        if reply.keys() != {"root_id", "account", "data"}:
            raise RemoteError("remote_protocol_error", "Unexpected workspace response")
        try:
            validate_result(action, arguments, reply["data"])
        except AnalysisError:
            raise RemoteError("remote_protocol_error", "Cannot verify workspace response") from None
        return reply["data"]

    def _exchange(self, profile, method, params, wait):
        if profile["channel"] == "https":
            return _https_exchange(profile, method, params, wait)
        request = json.dumps(
            {"method": method, "params": params},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        command = self._command(profile)
        try:
            completed = subprocess.run(
                command, input=request, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=wait,
            )
        except subprocess.TimeoutExpired as error:
            raise RemoteError(
                "remote_unreachable",
                "remote %r did not answer within %d seconds"
                % (profile.get("name"), wait),
            ) from error
        except FileNotFoundError as error:
            raise RemoteError(
                "remote_unreachable",
                "transport for remote %r is not available: %s"
                % (profile.get("name"), error),
            ) from error
        except OSError as error:
            raise RemoteError(
                "remote_unreachable",
                "cannot run the transport for remote %r: %s"
                % (profile.get("name"), error),
            ) from error

        answer = None
        if completed.returncode == 0 and completed.stdout:
            try:
                answer = json.loads(completed.stdout.decode("utf-8"), object_pairs_hook=_distinct_json_object)
            except (ValueError, RecursionError):
                answer = None
        if isinstance(answer, dict) and "ok" in answer:
            if answer.get("ok") is True:
                if answer.keys() != {"ok", "result"}:
                    raise RemoteError("remote_protocol_error", "Unexpected response fields")
                result = answer.get("result")
                if result is None:
                    result = {}
                if not isinstance(result, dict):
                    raise RemoteError(
                        "remote_protocol_error",
                        "remote %r returned a non-object result" % profile.get("name"),
                    )
                return result
            error = answer.get("error")
            error = error if isinstance(error, dict) else {}
            code = str(error.get("code") or "remote_error")
            if method.startswith("workspace."):
                from .workspace_actions import _MESSAGES

                if code in _MESSAGES:
                    raise RemoteError(code, _MESSAGES[code], exit_code=EXIT_STATE)
            if code not in {"account_disabled", "account_locked", "invalid_credentials", "account_unknown",
                            "remote_session_invalid", "remote_session_expired", "remote_session_revoked",
                            "remote_login_required", "remote_method_forbidden", "remote_target_changed",
                            "invalid_request"}:
                code = "remote_protocol_error"
            message = "The remote workspace rejected the request"
            try:
                exit_code = int(error.get("exit_code") or EXIT_REMOTE)
            except (TypeError, ValueError, OverflowError):
                exit_code = EXIT_REMOTE
            if exit_code not in (EXIT_USAGE, EXIT_AUTH, EXIT_STATE, EXIT_REMOTE):
                exit_code = EXIT_REMOTE
            raise RemoteError(
                code, message, exit_code=exit_code
            )
        raise RemoteError("remote_unreachable", "The remote workspace did not return a valid response")

    def probe(self, profile):
        """Ask the remote for ``root.info`` and pin its identity."""

        profile = self.require_transport(profile, probe=True)
        info = self.execute(profile, "root.info", {})
        root_id = info.get("root_id")
        if profile.get("channel") == "https":
            if (info.keys() != {"root_id", "version"} or not _valid_string(root_id, _ROOT_ID)
                    or not _valid_string(info["version"], re.compile(r"[A-Za-z0-9._+-]{1,128}"))):
                raise RemoteError("remote_protocol_error", "Invalid compute root identity")
        if not isinstance(root_id, str) or not root_id.strip():
            raise RemoteError(
                "remote_protocol_error",
                "remote %r returned no root_id" % profile.get("name"),
            )
        expected = str(profile.get("root_id") or "").strip()
        if expected and expected != root_id:
            raise RemoteError(
                "root_identity_mismatch",
                "remote %r identity changed: expected %r, answered %r"
                % (profile.get("name"), expected, root_id),
                details={"expected": expected, "actual": root_id},
            )
        return {"root_id": root_id, "version": str(info.get("version") or "")}

    def _verify_destination(self, profile, *, require_login=False):
        self.require_transport(profile)
        row = public_profile(profile, can_connect=False)
        if not row["identity_verified"]:
            raise RemoteError("remote_unverified", "ask an administrator to verify this target", exit_code=EXIT_STATE)
        if require_login and not row["logged_in"]:
            code = "remote_session_expired" if row["state"] == "expired" else "remote_login_required"
            raise RemoteError(code, "sign in to this target with remote.login", exit_code=EXIT_AUTH)
        # Validate the stored pin before sending credentials.
        self.probe(profile)

    @staticmethod
    def _confirm_destination(profile, expected_root_id, expected_account):
        # Match the same actor-scoped snapshot that supplies the session, before any probe.
        if not expected_root_id or not expected_account:
            raise RemoteError("invalid_target_confirmation", "supply both expected root id and account",
                              exit_code=EXIT_USAGE)
        if (expected_root_id, expected_account) != (profile.get("root_id"), profile.get("account")):
            raise RemoteError("remote_target_changed", "target changed; review root.targets again",
                              exit_code=EXIT_STATE)

    def check(self, name, *, expected_root_id=None, expected_account=None):
        """Check this actor's saved sign-in without submitting a plan or caching permission."""
        profile = self.require_transport(name)
        if expected_root_id is not None or expected_account is not None:
            self._confirm_destination(profile, expected_root_id, expected_account)
        try:
            self._verify_destination(profile, require_login=True)
            reply = self.execute(profile, "compute.access")
        except RemoteError as error:
            # Never forward a peer's free-form errors or echoed request.
            if error.code in {"remote_session_expired", "remote_session_invalid",
                              "remote_session_revoked", "remote_login_required"}:
                raise RemoteError(error.code, "Sign in again with remote.login",
                                  details={"next_action": "remote.login"}, exit_code=EXIT_AUTH) from None
            if error.code in {"remote_unverified", "root_identity_mismatch", "remote_unsupported_channel",
                              "remote_unreachable", "remote_timeout", "remote_method_forbidden"}:
                raise RemoteError(error.code, "Cannot verify access; check the saved target and peer support") from None
            raise RemoteError("remote_protocol_error", "Cannot verify peer access") from None
        if (reply.get("root_id"), reply.get("account")) != (profile["root_id"], profile["account"]):
            raise RemoteError("remote_target_changed", "Check the target identity and account again")
        access = _compute_access(profile, reply)
        return {"name": name, "root_id": profile["root_id"], "account": profile["account"], "signed_in": True,
                "cost": None, "quota": None, "next_action": None, "plan_sent": False, **access}

    def compute(self, name, method, request, plan=None, *, expected_limits=None, previously_collected=False):
        """Send a bound Outbox request. Only submit may transfer a docs/protocol/capsule.md plan."""
        from .analysis import AnalysisError, Workspace, _REVISION, _encode
        from .analysis_delegation import _valid_progress, can_submit
        from .nodes import placement_fields

        request = _compute_request(method, request, plan)
        target = request["target"]
        profile = self.require_transport(self.get(name))
        if profile["channel"] != "https":
            raise RemoteError("remote_unsupported_channel", "Choose a verified HTTPS service", exit_code=EXIT_USAGE)
        self._confirm_destination(profile, target["root_id"], target["account"])
        if method == "status" and public_profile(profile, can_connect=False)["state"] == "expired":
            raise RemoteError("remote_session_expired", "Sign in again with remote.login",
                              details={"next_action": "remote.login"}, exit_code=EXIT_AUTH)
        actor, token = self.actor, self._session_for(profile)
        body = _compute_body(method, token, request, plan)
        if method == "submit":
            try:
                graph, _, _ = Workspace._verify_plan(request["capsule_id"], plan)
            except AnalysisError:
                raise RemoteError("invalid_plan", "Cannot verify the selected plan", exit_code=EXIT_USAGE) from None
            steps = len(graph["nodes"]) - request.get("resume", {}).get("count", 0)
            if steps < 0:
                raise RemoteError("invalid_request", "Too many reused steps", exit_code=EXIT_USAGE)
            plan_bytes = len(_encode(plan))
        access = self.check(name, expected_root_id=target["root_id"], expected_account=target["account"])
        if not access["compute_granted"] or not access.get("binding"):
            raise ComputeAccessError("permission_denied", "Compute submission unavailable", exit_code=EXIT_AUTH)
        if access["binding"] != target["binding"]:
            raise ComputeAccessError("remote_target_changed", "Review the compute account again", exit_code=EXIT_STATE)
        if expected_limits is not None and access["quota"]["limits"] != expected_limits:
            raise RemoteError("confirmation_required", "Review the changed allocation again", exit_code=EXIT_STATE)

        def verify_session():
            if self.actor != actor or self._session_for(profile) != token:
                raise RemoteError("remote_target_changed", "Sign-in changed during request", exit_code=EXIT_AUTH)

        def send(operation, encoded):
            limit = 32 * 1024 * 1024 if operation == "fetch" else _HTTPS_REPLY_LIMIT
            verify_session()
            try:
                reply = _https_post(profile["verified_address"], _RUN_ENDPOINT, encoded, EXEC_TIMEOUT, limit)
            finally:
                verify_session()
            try:
                if operation == "fetch":
                    # Outbox.collect verifies the complete record before publication.
                    if (reply.keys() == {"request", "envelope"} and _encode(reply["request"]) == _encode(request)
                            and isinstance(reply["envelope"], dict)):
                        record = reply["envelope"].get("record", {})
                        if (isinstance(record, dict) and ("retain_forms" in record) == ("retain_forms" in request)
                                and record.get("retain_forms") is request.get("retain_forms")):
                            return reply
                elif operation == "request_assets":
                    if (reply.keys() == {"request", "asset_plan_sha256", "submitted"} and reply["submitted"] is True
                            and _valid_string(reply["asset_plan_sha256"], _REVISION)
                            and _encode(reply["request"]) == _encode(request)):
                        return reply
                elif isinstance(reply.get("state"), str) and reply["state"] in _RUN_STATES:
                    expected = {**request, "state": reply["state"]}
                    if reply["state"] != "queued":
                        expected.update(placement_fields(reply))
                    if ("progress" in reply and reply["state"] in ("started", "cancel_requested")
                            and _valid_progress(reply["progress"], request)):
                        expected["progress"] = reply["progress"]
                    if _encode(reply) == _encode(expected):
                        return reply
            except (ValueError, TypeError, RecursionError):
                pass
            raise RemoteError("remote_protocol_error", "Unexpected compute receipt")

        if method == "submit" and not can_submit(access["quota"], steps=steps, plan_bytes=plan_bytes,
                                                 previously_collected=previously_collected):
            # A previous submission may already have reserved the last quota unit.
            try:
                return send("status", _compute_body("status", token, request))
            except RemoteError as error:
                if error.code != "not_found":
                    raise
                raise RemoteError("quota_exceeded", "No quota for a new run", exit_code=EXIT_STATE) from None
        return send(method, body)

    def execute_named(self, name, method, params=None, *, timeout=None,
                      expected_root_id=None, expected_account=None):
        """``execute`` a stored profile by name."""

        profile = self.require_transport(self.get(name), probe=method == "root.info")
        if not isinstance(method, str) or not method.strip():
            raise RemoteError("invalid_method", "method must be a non-empty string", exit_code=EXIT_USAGE)
        self._check_method(profile, method)
        if expected_root_id is not None or expected_account is not None:
            self._confirm_destination(profile, expected_root_id, expected_account)
        if method == "task.progress":
            self._verify_destination(profile, require_login=True)
        return self.execute(profile, method, params, timeout=timeout)
