"""Remote root profiles and the transport that reaches them.

A profile is how this root (the *client* root, A) remembers another root (the
*server* root, B) that it may submit work to.  Profiles live one file per name
at ``<data>/root/remotes/<name>.json``::

    {
      "name": "b",
      "channel": "ssh",
      "ssh_host": "b.example.test",
      "ssh_user": "gavin",
      "identity": "~/.ssh/id_ed25519",
      "target": "127.0.0.1:8443",
      "account": "admin",
      "exec": "",
      "root_id": "root:...",
      "version": "1.0.0",
      "created_at": "2026-12-12T00:00:00Z",
      "created_by": "admin",
      "last_connected": "2026-12-12T00:00:00Z"
    }

The transport is deliberately thin: every call sends one JSON request
``{"method": ..., "params": ...}`` on stdin to B's hidden
``operon __remote-exec`` command and reads one JSON answer
``{"ok": true, "result": ...}`` or ``{"ok": false, "error": {...}}`` on stdout.
No HTTP endpoint, no listening socket and no protocol version are introduced
here.

Channels:

* ``ssh`` - uses the user's SSH key to reach the workspace for identity,
  sign-in and access checks. Work submission stays disabled.
* ``loopback`` - test/embedded transport that runs ``exec`` as a local
  command; the command must run ``operon __remote-exec``.
* ``https`` - a browser link to a separate workspace, not a transport for
  remote RPC. VPN alone does not define a transport.

The module is stdlib-only; it imports :mod:`operon.root_state` and
:mod:`operon.tree_registry` only to name this root's own identity.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path

from . import root_state, tree_registry
from .accounts import Accounts, AccountsError
from .mcp_service import validate_endpoint
from .paths import data_dir, secrets_dir

SCHEMA = "operon-root-remotes/1"
CHANNELS = ("ssh", "loopback", "https", "vpn")
TRANSPORTS = ("ssh", "loopback")
# Caller-supplied fields only. compute.access uses the actor's stored session.
_SSH_PARAMS = {"root.info": set(), "auth.login": {"account", "password"}, "compute.access": set()}
DEFAULT_TARGET = "127.0.0.1:8443"
CONNECT_TIMEOUT = 15
EXEC_TIMEOUT = 120
# These methods persist tracked work on the target root. While their
# transport call is running, the submitting root polls that task over
# the same authenticated channel and mirrors its real steps locally.
TRACKED_METHODS = frozenset({
    "capsule.build", "run.start", "asset.deploy_plan",
    "library.deploy_assets", "library.install", "slot.install",
})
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


def _workspace_url(target):
    """Studio and its root-relative API require an HTTPS origin."""
    if not isinstance(target, str) or not re.fullmatch(r"https://[^/]+/?", target, re.I):
        return None
    origin = target.removesuffix("/")
    try:
        validate_endpoint(origin + "/mcp")
    except ValueError:
        return None
    # Browsers interpret a final hexadecimal label as an IPv4 number.
    if re.search(r"(?:/|\.)0x[0-9a-f]*(?::[0-9]+)?$", origin, re.I):
        return None
    return origin.lower() + "/"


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
    from urllib.parse import urlsplit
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
        # Legacy profiles can contain unrelated RPC metadata. Only a validated
        # browser origin may supply the displayed address or an action.
        row.update(account="", accounts={}, root_id="", version="", last_connected="",
                   session_expires_at="", transport_supported=False, identity_verified=False,
                   logged_in=False, selectable=False, display_target="-", state="unsupported",
                   next_action=None)
        workspace = _workspace_url(profile.get("target"))
        if workspace:
            row.update(workspace_url=workspace, display_target=_display_target(profile),
                       state="workspace_link", next_action="open_in_browser")
        return row

    supported = row["channel"] in TRANSPORTS
    verified = bool(supported and row["root_id"].strip() and row["last_connected"])
    if not supported:
        state, action = "unsupported", None
    elif not verified:
        state, action = "unverified", "remote.connect" if can_connect else None
    elif not row["account"] or not profile.get("session_token"):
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
        logged_in=state == "saved", selectable=state == "saved" and row["channel"] == "loopback",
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
    session_token: str = ""
    session_expires_at: str = ""
    accounts: dict = field(default_factory=dict)
    actor_sessions: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise RemoteError("state_corrupt", "remote profile is not a JSON object")
        known = {item.name for item in fields(cls)}
        return cls(**{key: data[key] for key in data if key in known})


def _normalize_accounts(profile):
    """Migrate the single-session shape to per-account saved sessions."""
    raw = profile.get("accounts")
    accounts = {}
    if isinstance(raw, dict):
        for account, entry in raw.items():
            if not isinstance(account, str) or not account.strip() or not isinstance(entry, dict):
                continue
            token = str(entry.get("session_token") or "")
            if not token:
                continue
            accounts[account] = {
                "account": account,
                "session_token": token,
                "expires_at": str(entry.get("expires_at") or ""),
            }
    token = str(profile.get("session_token") or "")
    account = str(profile.get("account") or "").strip()
    if token and account and account not in accounts:
        accounts[account] = {
            "account": account,
            "session_token": token,
            "expires_at": str(profile.get("session_expires_at") or ""),
        }
    profile["accounts"] = accounts
    return profile


def _normalize_actor_sessions(profile):
    """Keep each local account's saved remote sign-ins separate."""
    raw = profile.get("actor_sessions")
    sessions = {}
    if isinstance(raw, dict):
        for actor, entry in raw.items():
            if (
                not isinstance(actor, str)
                or not actor.strip()
                or not isinstance(entry, dict)
            ):
                continue
            accounts = {}
            raw_accounts = entry.get("accounts")
            if isinstance(raw_accounts, dict):
                for account, saved in raw_accounts.items():
                    if (
                        not isinstance(account, str)
                        or not account.strip()
                        or not isinstance(saved, dict)
                    ):
                        continue
                    token = str(saved.get("session_token") or "")
                    if not token:
                        continue
                    accounts[account] = {
                        "account": account,
                        "session_token": token,
                        "expires_at": str(saved.get("expires_at") or ""),
                    }
            if not accounts:
                continue
            active = str(entry.get("account") or "").strip()
            if active not in accounts:
                active = ""
            generation = entry.get("peer_generation")
            if isinstance(generation, str) and generation:
                sessions[actor] = {"peer_generation": generation, "account": active, "accounts": accounts}
    profile["actor_sessions"] = sessions
    return profile


class RemoteAdapter:
    """Read, write and call the remote roots of one data directory."""

    def __init__(self, root, data_root, actor=None):
        self.root = Path(root).expanduser()
        self.data_root = Path(data_root).expanduser()
        self.directory = self.data_root / "root" / "remotes"
        # ``None`` is the legacy direct-API view.  RootApp and Studio always
        # set a local account name (the empty string means anonymous).
        self.actor = actor

    def _view(self, profile):
        """Return the profile with only the current local actor's sign-ins."""
        actor = getattr(self, "actor", None)
        view = dict(profile)
        if actor is None:
            view.pop("actor_sessions", None)
            return view
        entry = self._actor_bucket(profile)
        accounts = dict(entry.get("accounts") or {})
        active = str(entry.get("account") or "")
        if active not in accounts:
            active = ""
        saved = accounts.get(active) or {}
        view["accounts"] = accounts
        view["account"] = active
        view["session_token"] = str(saved.get("session_token") or "")
        view["session_expires_at"] = str(saved.get("expires_at") or "")
        view.pop("actor_sessions", None)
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
        if entry and entry.get("peer_generation") == generation:
            return entry
        if not for_login:
            return {}
        entry = {"peer_generation": generation, "accounts": {}, "account": ""}
        profile["actor_sessions"][actor] = entry
        return entry

    # -- local identity ------------------------------------------------
    def local_root_id(self):
        """This root's own identity, created once and then stable.

        Uses the root's existing installation identity (``data/root_id``) and
        exposes it in the same ``root:<hex>`` form the gateway and trees use.
        """

        tree_registry.root_id(self.root)
        fingerprint = root_state.root_fingerprint(self.root)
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

    def get(self, name):
        return self._view(self._require(name))

    def remove(self, name):
        profile = self.get(name)
        try:
            self.profile_path(name).unlink()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise RemoteError(
                "state_unwritable", "cannot remove %s: %s" % (name, error)
            ) from error
        return profile

    def _read(self, path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError) as error:
            raise RemoteError(
                "state_corrupt", "cannot read %s: %s" % (path, error), exit_code=EXIT_STATE
            ) from error
        try:
            profile = RemoteProfile.from_dict(document).to_dict()
        except TypeError as error:
            raise RemoteError(
                "state_corrupt", "%s: %s" % (path, error), exit_code=EXIT_STATE
            ) from error
        return _normalize_actor_sessions(_normalize_accounts(profile))

    def _write(self, profile):
        _normalize_actor_sessions(_normalize_accounts(profile))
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
        """Create a profile, probing only supported RPC transports before saving.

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
            target = _workspace_url(target)
            if not target:
                raise RemoteError("invalid_target", "provide an HTTPS origin, e.g. https://lab.example:8443, "
                                  "without credentials, path, query or fragment", exit_code=EXIT_USAGE)
            if ssh_host or ssh_user or identity or remote_root or exec or account or password:
                raise RemoteError("invalid_target", "sign in separately in the browser. Omit account, SSH "
                                  "and command options", exit_code=EXIT_USAGE)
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
        if channel in TRANSPORTS:
            info = self.probe(profile)
            profile["root_id"] = info["root_id"]
            profile["version"] = info["version"]
            profile["last_connected"] = _now_iso()
        self._write(profile)
        return self._view(profile)

    def require_transport(self, profile):
        """Resolve an RPC profile locally before requesting credentials or work."""
        profile = self._profile(profile)
        if profile.get("channel") in TRANSPORTS:
            return profile
        if profile.get("channel") == "https":
            raise RemoteError("remote_unsupported_channel",
                              "HTTPS workspaces are browser only. Check remote.show and sign in separately. "
                              "No delegation or credentials sent.")
        raise RemoteError("remote_unsupported_channel", "This channel has no RPC transport. Profile not contacted.")

    def require_run_transport(self, profile):
        """Reject unsupported work transfers locally, before even probing the peer."""
        profile = self.require_transport(profile)
        if profile["channel"] != "loopback":
            raise RemoteError(
                "remote_method_forbidden",
                "SSH supports workspace identity, sign-in and access checks only. No work sent.",
                exit_code=EXIT_AUTH,
            )
        return profile

    def login(self, name, password, username=None):
        """Sign one peer account in and remember its session for later use."""

        profile = self.require_transport(self._require(name))
        if not isinstance(password, str) or not password:
            raise RemoteError("password_required", "remote login needs a password", exit_code=EXIT_USAGE)
        account = str(username or "").strip() or str(profile.get("account") or "")
        if not account:
            raise RemoteError(
                "remote_account_missing",
                "remote %r has no account; supply a username" % name,
                exit_code=EXIT_USAGE,
            )
        actor = self.actor
        bucket = self._actor_bucket(profile, for_login=True) if actor is not None else None
        self._verify_destination(profile)
        result = self.execute(
            profile,
            "auth.login",
            {"account": account, "password": password},
        )
        token = str(result.get("session_token") or "")
        if not token:
            raise RemoteError("remote_protocol_error", "peer did not return a session token")
        signed_in = str(result.get("account") or account)
        expires = str(result.get("expires_at") or "")
        saved = {
            "account": signed_in,
            "session_token": token,
            "expires_at": expires,
        }
        if actor is None:
            accounts = dict(profile.get("accounts") or {})
            accounts[signed_in] = saved
            profile["accounts"] = accounts
            profile["account"] = signed_in
            profile["session_token"] = token
            profile["session_expires_at"] = expires
            visible_accounts = sorted(accounts)
        else:
            if self.actor != actor or self._actor_bucket(profile) is not bucket:
                raise RemoteError("remote_login_required", "local account changed during login", exit_code=EXIT_AUTH)
            bucket["accounts"][signed_in] = saved
            bucket["account"] = signed_in
            visible_accounts = sorted(bucket["accounts"])
        self._write(profile)
        return {
            "name": name,
            "account": signed_in,
            "expires_at": expires,
            "root_id": profile.get("root_id") or "",
            "accounts": visible_accounts,
        }

    def use_account(self, name, account):
        """Make a previously signed-in account the active account of a profile."""

        profile = self.require_transport(self._require(name))
        actor = getattr(self, "actor", None)
        if actor is None:
            accounts = profile.get("accounts") or {}
        else:
            bucket = self._actor_bucket(profile)
            accounts = bucket.get("accounts") or {}
        if account not in accounts:
            raise RemoteError(
                "remote_account_not_signed_in",
                "remote %r has no signed-in account %r" % (name, account),
                exit_code=EXIT_STATE,
            )
        entry = accounts[account]
        if actor is None:
            profile["account"] = account
            profile["session_token"] = entry.get("session_token") or ""
            profile["session_expires_at"] = entry.get("expires_at") or ""
        else:
            bucket["account"] = account
        self._write(profile)
        return {
            "name": name,
            "account": account,
            "expires_at": entry.get("expires_at") or "",
            "root_id": profile.get("root_id") or "",
        }

    def connect(self, name):
        """Probe one stored profile, record the result and return it."""

        profile = self._require(name)
        info = self.probe(self._view(profile))
        profile["root_id"] = info["root_id"]
        profile["version"] = info["version"]
        profile["last_connected"] = _now_iso()
        self._write(profile)
        return self._view(profile)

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

    def _poll_remote_task(self, profile, command, token, correlation, timeout):
        """Read one idempotent task snapshot from the target root."""
        poll_params = {"_client_task_id": correlation}
        if token:
            poll_params["remote_session"] = token
        request = json.dumps(
            {"method": "task.progress", "params": poll_params},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        try:
            completed = subprocess.run(
                command, input=request, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=max(2, min(int(timeout), 15)),
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        try:
            answer = json.loads((completed.stdout or b"").decode("utf-8", "replace"))
        except (ValueError, AttributeError):
            return None
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            return None
        result = answer.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("task"), dict):
            return None
        return result

    def execute(self, profile, method, params=None, *, timeout=None):
        """Call one method on the remote root and return its result object."""

        profile = self.require_transport(profile)
        wait = EXEC_TIMEOUT if timeout is None else int(timeout)
        if not isinstance(method, str) or not method.strip():
            raise RemoteError(
                "invalid_method", "method must be a non-empty string", exit_code=EXIT_USAGE
            )
        params = dict(params or {})
        if method not in _SSH_PARAMS:
            self.require_run_transport(profile)
        elif profile["channel"] == "ssh" and (
            params.keys() != _SSH_PARAMS[method] or not all(isinstance(v, str) for v in params.values())
        ):
            raise RemoteError("invalid_request", "Unexpected SSH workspace parameters", exit_code=EXIT_USAGE)
        token = str(profile.get("session_token") or "")
        if token and method not in ("auth.login", "root.info"):
            params.setdefault("remote_session", token)
        correlation = os.environ.get("OPERON_COMMAND_TASK_ID", "").strip()
        if correlation and profile["channel"] == "loopback" and method not in ("root.info", "compute.access"):
            params.setdefault("_client_task_id", correlation)
        request = json.dumps(
            {"method": method, "params": params},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        command = self._command(profile)
        tracked = bool(correlation and method in TRACKED_METHODS)
        try:
            if not tracked:
                completed = subprocess.run(
                    command,
                    input=request,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=wait,
                )
            else:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                deadline = time.monotonic() + wait
                try:
                    assert process.stdin is not None
                    process.stdin.write(request)
                    process.stdin.flush()
                    last_poll = 0.0
                    while True:
                        try:
                            stdout_bytes, stderr_bytes = process.communicate(timeout=0.4)
                            completed = subprocess.CompletedProcess(
                                command, process.returncode, stdout_bytes, stderr_bytes
                            )
                            break
                        except subprocess.TimeoutExpired:
                            now = time.monotonic()
                            if now >= deadline:
                                raise subprocess.TimeoutExpired(command, wait)
                            if now - last_poll >= 0.65:
                                snapshot = self._poll_remote_task(
                                    profile, command, token, str(correlation),
                                    max(2, deadline - now),
                                )
                                if snapshot is not None:
                                    try:
                                        from . import command_tasks
                                        from . import operation_log
                                        task_snapshot = snapshot.get("task") or {}
                                        command_tasks.mirror_remote_steps(
                                            self.data_root, str(correlation),
                                            task_snapshot.get("steps") or [],
                                        )
                                        remote_log = snapshot.get("operation_log")
                                        if isinstance(remote_log, dict):
                                            operation_log.accept_extension(
                                                self.data_root, remote_log, strict=True
                                            )
                                    except (OSError, ValueError):
                                        # A mirroring failure must never cancel the
                                        # real remote operation or replace its error.
                                        pass
                                last_poll = time.monotonic()
                except BaseException:
                    if process.poll() is None:
                        process.kill()
                        process.communicate()
                    raise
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

        stdout = (completed.stdout or b"").decode("utf-8", "replace").strip()
        stderr = (completed.stderr or b"").decode("utf-8", "replace").strip()
        answer = None
        if stdout:
            try:
                answer = json.loads(stdout)
            except ValueError:
                answer = None
        if isinstance(answer, dict) and "ok" in answer:
            if answer.get("ok") is True:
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
            message = str(error.get("message") or code)
            try:
                exit_code = int(error.get("exit_code") or EXIT_REMOTE)
            except (TypeError, ValueError):
                exit_code = EXIT_REMOTE
            if exit_code not in (EXIT_USAGE, EXIT_AUTH, EXIT_STATE, EXIT_REMOTE):
                exit_code = EXIT_REMOTE
            raise RemoteError(
                code, message, details=error.get("details"), exit_code=exit_code
            )
        detail = (stdout or stderr)[:600]
        raise RemoteError(
            "remote_unreachable",
            "remote %r did not answer with the __remote-exec protocol "
            "(exit %s)%s"
            % (
                profile.get("name"),
                completed.returncode,
                (": " + detail) if detail else "",
            ),
        )

    def probe(self, profile):
        """Ask the remote for ``root.info`` and pin its identity."""

        profile = self.require_transport(profile)
        info = self.execute(profile, "root.info", {})
        root_id = info.get("root_id")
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

    def _verify_destination(self, profile, *, require_login=False, for_run=False):
        self.require_transport(profile)
        row = public_profile(profile, can_connect=False)
        if not row["identity_verified"]:
            raise RemoteError("remote_unverified", "ask an administrator to verify this target", exit_code=EXIT_STATE)
        if (require_login or for_run) and not row["logged_in"]:
            code = "remote_session_expired" if row["state"] == "expired" else "remote_login_required"
            raise RemoteError(code, "sign in to this target with remote.login", exit_code=EXIT_AUTH)
        if for_run:
            self.require_run_transport(profile)
        # Validate the stored pin before sending a password or a local capsule.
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
        if (set(reply) != {"root_id", "account", "compute_granted", "analysis_submission"}
                or not isinstance(reply["compute_granted"], bool) or reply["analysis_submission"] is not False):
            raise RemoteError("remote_protocol_error", "Unexpected peer capabilities")
        return {"name": name, **reply, "signed_in": True, "cost": None, "quota": None,
                "next_action": None, "plan_sent": False}

    def execute_named(self, name, method, params=None, *, timeout=None,
                      expected_root_id=None, expected_account=None):
        """``execute`` a stored profile by name."""

        profile = self.get(name)
        if method == "run.start":
            if expected_root_id is not None or expected_account is not None:
                self._confirm_destination(profile, expected_root_id, expected_account)
            self._verify_destination(profile, for_run=True)
        return self.execute(profile, method, params, timeout=timeout)
