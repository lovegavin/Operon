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
      "version": "0.0.0",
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

* ``ssh`` - spawns ``ssh -o BatchMode=yes -o ConnectTimeout=15 [-i IDENTITY]
  [USER@]HOST -- operon __remote-exec``.  Authentication is the user's existing
  SSH key; ``password`` is accepted for callers that pass one but is **never**
  stored or used (there is no password transport in this release).
* ``loopback`` - test/embedded transport that runs ``exec`` as a local
  command; the command must run ``operon __remote-exec``.
* ``https`` and ``vpn`` - profiles are accepted and listed but have no client
  transport in this release: every attempt raises
  ``remote_unsupported_channel`` instead of pretending to connect.  A future
  release replaces that with a real TLS/HTTPS client.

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
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

from . import root_state, tree_registry
from .paths import data_dir

SCHEMA = "operon-root-remotes/1"
CHANNELS = ("ssh", "loopback", "https", "vpn")
TRANSPORTS = ("ssh", "loopback")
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
    inner = "exec operon __remote-exec"
    if root:
        inner = "exec operon --root %s __remote-exec" % shlex.quote(root)
    return "bash -lc " + shlex.quote(inner)

EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_STATE = 4
EXIT_REMOTE = 5

FILE_MODE = 0o600
DIR_MODE = 0o700

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

__all__ = [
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

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise RemoteError("state_corrupt", "remote profile is not a JSON object")
        known = {item.name for item in fields(cls)}
        return cls(**{key: data[key] for key in data if key in known})


class RemoteAdapter:
    """Read, write and call the remote roots of one data directory."""

    def __init__(self, root, data_root):
        self.root = Path(root).expanduser()
        self.data_root = Path(data_root).expanduser()
        self.directory = self.data_root / "root" / "remotes"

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
        return profiles

    def get(self, name):
        path = self.profile_path(name)
        if not path.is_file():
            raise RemoteError(
                "remote_unknown", "no remote named %r" % name, exit_code=EXIT_STATE
            )
        return self._read(path)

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
            return RemoteProfile.from_dict(document).to_dict()
        except TypeError as error:
            raise RemoteError(
                "state_corrupt", "%s: %s" % (path, error), exit_code=EXIT_STATE
            ) from error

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
        target=DEFAULT_TARGET,
        account=None,
        exec=None,
        remote_root=None,
        password=None,
        created_by="",
    ):
        """Create one profile, probe it, and only then persist it.

        ``password`` is accepted for API compatibility and never stored.  A
        profile whose probe fails is not written, so there is never a
        half-created remote.
        """

        name = _check_name(name)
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
        target = (target or DEFAULT_TARGET).strip() or DEFAULT_TARGET
        account = (account or "").strip()
        command = (exec or "").strip()
        remote_root = (remote_root or "").strip()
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
        return profile

    def login(self, name, password):
        """Exchange a peer account password for a revocable remote session."""

        profile = self.get(name)
        if not isinstance(password, str) or not password:
            raise RemoteError("password_required", "remote login needs a password", exit_code=EXIT_USAGE)
        account = str(profile.get("account") or "")
        if not account:
            raise RemoteError(
                "remote_account_missing",
                "remote %r has no account; re-add it with --account" % name,
                exit_code=EXIT_USAGE,
            )
        result = self.execute(
            profile,
            "auth.login",
            {"account": account, "password": password},
        )
        token = str(result.get("session_token") or "")
        if not token:
            raise RemoteError("remote_protocol_error", "peer did not return a session token")
        profile["session_token"] = token
        profile["session_expires_at"] = str(result.get("expires_at") or "")
        self._write(profile)
        return {
            "name": name,
            "account": result.get("account") or account,
            "expires_at": result.get("expires_at") or "",
            "root_id": profile.get("root_id") or "",
        }

    def connect(self, name):
        """Probe one stored profile, record the result and return it."""

        profile = self.get(name)
        info = self.probe(profile)
        profile["root_id"] = info["root_id"]
        profile["version"] = info["version"]
        profile["last_connected"] = _now_iso()
        self._write(profile)
        return profile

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
            destination = (user + "@" + host) if user else host
            command = [
                "ssh",
                "-o",
                "BatchMode=yes",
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

    def execute(self, profile, method, params=None):
        """Call one method on the remote root and return its result object."""

        profile = self._profile(profile)
        if not isinstance(method, str) or not method.strip():
            raise RemoteError(
                "invalid_method", "method must be a non-empty string", exit_code=EXIT_USAGE
            )
        params = dict(params or {})
        token = str(profile.get("session_token") or "")
        if token and method != "auth.login":
            params.setdefault("remote_session", token)
        request = json.dumps(
            {"method": method, "params": params},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        command = self._command(profile)
        try:
            completed = subprocess.run(
                command,
                input=request,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=EXEC_TIMEOUT,
            )
        except subprocess.TimeoutExpired as error:
            raise RemoteError(
                "remote_unreachable",
                "remote %r did not answer within %d seconds"
                % (profile.get("name"), EXEC_TIMEOUT),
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

        profile = self._profile(profile)
        if profile.get("channel") not in TRANSPORTS:
            raise RemoteError(
                "remote_unsupported_channel",
                "the %s channel has no client transport in this release; "
                "profile %r was not contacted"
                % (profile.get("channel"), profile.get("name")),
            )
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

    def execute_named(self, name, method, params=None):
        """``execute`` a stored profile by name."""

        return self.execute(self.get(name), method, params)
