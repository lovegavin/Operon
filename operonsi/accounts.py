"""Accounts, sessions, scoped keys and the audit chain (design 2.3-2.6).

This module is self-contained: it owns account state, session signing material
and the security audit log, and has no dependency on the rest of OperonSI. The
CLI, HTTP, MCP and UI adapters all call the same ``Accounts`` instance.

Layout (the roots are chosen by the caller):

* ``<data_root>/accounts/accounts.json`` - accounts and password hashes
* ``<data_root>/accounts/sessions.json`` - live sessions and the revocation set
* ``<data_root>/remote_sessions.json`` - peer sessions indexed by token digest
* ``<data_root>/accounts/mcp_keys.json`` - hashes of scoped MCP keys
* ``<data_root>/accounts/elevated.json`` - hashes of single-use elevated tokens
* ``<data_root>/audit/audit.jsonl`` - append-only, hash-chained audit log
* ``<secrets_root>/session.key`` - 32-byte HMAC signing key (0600)
* ``<data_root>/root/bootstrap-token`` - one-time install token (0600)

Security properties:

* Passwords use scrypt (n=2**14, r=8, p=1) with a 16-byte random salt and
  ``hmac.compare_digest`` verification. The recovery secret exists only as a
  SHA-256 digest in the account row; no credential is ever written in plaintext
  and no built-in default password exists.
* Session tokens are HMAC-SHA256 over a JSON payload; MCP keys and elevated
  tokens are stored only as SHA-256 digests.
* ``accounts.json``, the session store and the audit log are written with an
  atomic tmp+``os.replace`` sequence; directories are 0700 and files 0600 on
  POSIX.
* Account listings and public account dictionaries never include hashes,
  salts or recovery state.
* Failed logins are recorded per ``(account, source)``; every record carries an
  exponentially growing retry hint (1, 2, 4, ... seconds) for transports. The
  fifth failure locks the account for 15 minutes. The counter stays
  authoritative so the documented lock is reachable in one burst and a test
  clock only has to advance for the lock window itself.

The module keeps no process-global state, so several ``Accounts`` objects may
point at different roots in one test process or application.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re

_SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9_.*-]+$")
import secrets
import string
import tempfile
import time
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path


ACCOUNTS_SCHEMA = "operonsi-accounts/1"
SESSIONS_SCHEMA = "operonsi-sessions/1"
MCP_KEYS_SCHEMA = "operonsi-mcp-keys/1"
ELEVATED_SCHEMA = "operonsi-elevated/1"
AUDIT_SCHEMA = "operonsi-audit/1"

SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_SALT_BYTES = 16
SCRYPT_DKLEN = 32
SCRYPT_MAXMEM = 64 * 1024 * 1024
DUMMY_SALT = b"operonsi-login-dummy"

BOOTSTRAP_SCHEMA = "operonsi-bootstrap-token/1"
BOOTSTRAP_PREFIX = "bst1_"
BOOTSTRAP_RANDOM_BYTES = 32
BOOTSTRAP_TTL_SECONDS = 24 * 60 * 60
RECOVERY_PREFIX = "rec1_"
RECOVERY_MIN_LENGTH = 8
PASSWORD_LENGTH = 16
PASSWORD_SYMBOLS = "-_=+,.:?@"  # shell-safe: no cmd/bash metacharacters
PASSWORD_ALPHABET = string.ascii_letters + string.digits + PASSWORD_SYMBOLS

ROLES = ("admin", "user")
LEGACY_ROLES = {"agent": "user"}
DEPLOY_ASSETS = "library-installer.deploy-assets"
_ACCOUNT_APPROVALS = frozenset({"account." + verb for verb in (
    "set-role", "transfer-owner", "create", "disable", "enable", "unlock", "delete", "reset")})
_ROOT_APPROVALS = _ACCOUNT_APPROVALS | frozenset({
    "account.set-storage", "root.update", "root.uninstall", "host.start", "host.stop",
    "asset.remove", "library-installer.uninstall",
})
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

LOCKOUT_FAILURES = 5
LOCKOUT_SECONDS = 15 * 60
IDLE_SECONDS = 24 * 60 * 60
ABSOLUTE_SECONDS = 7 * 24 * 60 * 60
ELEVATED_SECONDS = 10 * 60
REMOTE_SESSION_PREFIX = "rses1_"
REMOTE_SESSION_PATTERN = re.compile(re.escape(REMOTE_SESSION_PREFIX) + r"[0-9a-f]{64}")
REMOTE_SESSION_SCHEMA = "operonsi-remote-sessions/1"
REMOTE_SESSION_DAYS = 7
DEFAULT_MCP_KEY_TTL_DAYS = 7
MAX_BACKOFF_SECONDS = 300
TOKEN_VERSION = "v1"
AUDIT_GENESIS = "0" * 64


class AccountsError(Exception):
    """A coded accounts failure that adapters can map to a stable response."""

    def __init__(self, code, message="", details=None):
        super().__init__(message or code)
        self.code = code
        self.details = details or {}


def _coerce_moment(value):
    """Return an aware UTC datetime from a datetime, timestamp or ISO string."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value, timezone.utc)
    else:
        moment = datetime.fromisoformat(str(value))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment):
    return _coerce_moment(moment).isoformat(timespec="microseconds")


def _parse_iso(value):
    return _coerce_moment(value)


def _chmod(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _ensure_dir(path):
    path.mkdir(parents=True, exist_ok=True)
    _chmod(path, 0o700)


def _wsl_share(path):
    # Windows UNC drives include both the server and the share. POSIX drives are empty.
    server, _, share = path.drive.casefold().replace("\\", "/").rpartition("/")
    return bool(share) and server in ("//wsl.localhost", "//wsl$", "//?/unc/wsl.localhost", "//?/unc/wsl$")


def _hide_path_windows(path):
    """Set the Windows hidden attribute on a secret path (best effort)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetFileAttributesW.restype = ctypes.c_uint32
        kernel32.SetFileAttributesW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        kernel32.SetFileAttributesW.restype = ctypes.c_int
        name = str(Path(path))
        attributes = kernel32.GetFileAttributesW(name)
        if attributes == 0xFFFFFFFF:
            return
        if not attributes & 0x2:
            kernel32.SetFileAttributesW(name, attributes | 0x2)
    except Exception:
        pass


def _hide_secrets_tree(directory):
    """Hide the secrets directory and everything inside it on Windows."""
    path = Path(directory)
    _hide_path_windows(path)
    try:
        children = list(path.iterdir())
    except OSError:
        return
    for child in children:
        if child.is_dir():
            _hide_secrets_tree(child)
        else:
            _hide_path_windows(child)


def _write_bytes(path, payload, mode=0o600):
    """Write bytes atomically with a same-directory temporary file."""
    path = Path(path)
    _ensure_dir(path.parent)
    descriptor, temporary = tempfile.mkstemp(
        prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod(temporary, mode)
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.01 * (attempt + 1))
        _chmod(path, mode)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _write_json(path, value, mode=0o600):
    text = json.dumps(value, indent=2, sort_keys=True) + "\n"
    _write_bytes(path, text.encode("utf-8"), mode)


def _read_json(path, default, code="state_corrupt", *, object_pairs_hook=None):
    path = Path(path)
    for attempt in range(6):
        try:
            with open(path, encoding="utf-8") as handle:
                value = json.load(handle, object_pairs_hook=object_pairs_hook)
            break
        except FileNotFoundError:
            return default
        except PermissionError as error:
            if attempt == 5:
                raise AccountsError(code, "cannot read %s: %s" % (path.name, error)) from error
            time.sleep(0.01 * (attempt + 1))
        except (OSError, ValueError, RecursionError) as error:
            raise AccountsError(code, "cannot read %s: %s" % (path.name, error)) from error
    if not isinstance(value, dict):
        raise AccountsError(code, "%s is not a JSON object" % path.name)
    return value


def _remove(path):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


_RESULTS_SCOPE = "analysis.list,analysis.result,analysis.export"
_SCOPE_PRESETS = {
    "@results": _RESULTS_SCOPE,
    "@analysis": "analysis.discover," + _RESULTS_SCOPE,
    "@draft": "analysis.discover,analysis.draft,analysis.show,analysis.check,analysis.preview",
}


def _clean_scope(scope):
    """Only an explicit @all follows the active role and catalog (docs/protocol/identity.md)."""
    text = str(scope if scope is not None else "").strip()
    if not text:
        raise AccountsError("scope_invalid", "specify a scope or use @all for all permitted commands")
    if text == "@all":
        return text
    if text in _SCOPE_PRESETS:
        return _SCOPE_PRESETS[text]
    parts = [part.strip() for part in text.split(",")]
    cleaned = []
    for part in parts:
        if not part:
            raise AccountsError("scope_invalid", "scope contains an empty pattern")
        if not _SCOPE_PATTERN.match(part):
            raise AccountsError("scope_invalid", "scope pattern %r is not valid" % part)
        cleaned.append(part)
    return ",".join(cleaned)


def _peer_generation(account):
    value = account.get("peer_generation")
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value):
        return value
    return None


def _distinct_json_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


def _remote_session_digest(token):
    if not REMOTE_SESSION_PATTERN.fullmatch(token):
        raise AccountsError("remote_session_invalid", "unknown remote session token")
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _remote_session_time(value):
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is None:
            raise ValueError
        return moment
    except (TypeError, ValueError):
        raise AccountsError("state_corrupt", "remote session timestamp is invalid") from None


def _validate_remote_session(record):
    # Unbound sessions predate account generations. Never bind them during migration.
    fields = {"sub", "role", "created_at", "expires_at", "revoked_at"}
    if (not isinstance(record, dict) or record.keys() - {"peer_generation"} != fields
            or not isinstance(record["sub"], str) or not USERNAME_PATTERN.fullmatch(record["sub"])
            or record["role"] not in (*ROLES, *LEGACY_ROLES)
            or ("peer_generation" in record and not _peer_generation(record))):
        raise AccountsError("state_corrupt", "invalid remote session record")
    if _remote_session_time(record["expires_at"]) <= _remote_session_time(record["created_at"]):
        raise AccountsError("state_corrupt", "invalid remote session lifetime")
    if record["revoked_at"] is not None:
        _remote_session_time(record["revoked_at"])


def _clean_username(username):
    if not isinstance(username, str):
        raise AccountsError("username_invalid", "username must be a string")
    value = username.strip()
    if not USERNAME_PATTERN.match(value):
        raise AccountsError(
            "username_invalid",
            "username must be 1-64 characters of letters, digits, '.', '_' or '-'",
        )
    return value


def _normalise_role(role, default=None):
    value = str(role or default or "user").strip().lower()
    return LEGACY_ROLES.get(value, value)


def _clean_primary_password(password):
    if not isinstance(password, str) or not password:
        raise AccountsError("password_invalid", "password must be a non-empty string")
    if len(password) > 1024:
        raise AccountsError("password_invalid", "password is too long")
    return password


def _digest_secret(secret):
    """Validate a caller-issued recovery secret and return its SHA-256 digest."""
    if not isinstance(secret, str):
        raise AccountsError("recovery_invalid", "recovery secret must be a string")
    normalized = secret.strip()
    if len(normalized) < RECOVERY_MIN_LENGTH:
        raise AccountsError(
            "recovery_invalid",
            "recovery secret must be at least %d characters" % RECOVERY_MIN_LENGTH,
        )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _verify_secret(secret, digest):
    """Constant-time comparison of a recovery secret against a stored digest."""
    if not isinstance(secret, str):
        _burn_password_check("")
        return False
    computed = hashlib.sha256(secret.strip().encode("utf-8")).hexdigest()
    return hmac.compare_digest(computed, digest)


def generate_password(length=PASSWORD_LENGTH):
    """Return a CSPRNG password with letters, digits and symbols (>=96 bits).

    The alphabet is 77 characters, so 16 characters carry about 100 bits. The
    class check only rejects candidates that happen to miss a character class;
    it removes far less than one bit of entropy.
    """
    while True:
        candidate = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))
        if (
            any(character in string.ascii_lowercase for character in candidate)
            and any(character in string.ascii_uppercase for character in candidate)
            and any(character in string.digits for character in candidate)
            and any(character in PASSWORD_SYMBOLS for character in candidate)
        ):
            return candidate


def _scrypt_digest(password, salt, n, r, p, dklen=SCRYPT_DKLEN):
    return hashlib.scrypt(
        str(password).encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=dklen,
        maxmem=SCRYPT_MAXMEM,
    )


def _password_record(password, changed_at):
    salt = secrets.token_bytes(SCRYPT_SALT_BYTES)
    digest = _scrypt_digest(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return {
        "algorithm": "scrypt",
        "n": SCRYPT_N,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "salt": salt.hex(),
        "hash": digest.hex(),
        "changed_at": changed_at,
    }


def _verify_password_record(record, password):
    """Verify a password record in constant time; malformed records fail."""
    if not isinstance(record, dict) or record.get("algorithm") != "scrypt":
        return False
    try:
        n = int(record["n"])
        r = int(record["r"])
        p = int(record["p"])
        salt = bytes.fromhex(record["salt"])
        expected = bytes.fromhex(record["hash"])
    except (KeyError, TypeError, ValueError):
        return False
    if n < 2 or n > 2 ** 20 or n & (n - 1) or r < 1 or r > 64 or p < 1 or p > 64:
        return False
    if len(salt) < 8 or len(expected) < 16 or len(expected) > 128:
        return False
    try:
        actual = _scrypt_digest(password, salt, n, r, p, len(expected))
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


def _burn_password_check(password):
    """Spend the same scrypt work for an unknown username as for a known one."""
    try:
        _scrypt_digest(password, DUMMY_SALT, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    except (ValueError, MemoryError):
        pass


def _b64encode(payload):
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _b64decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _audit_hash(entry):
    body = {key: value for key, value in entry.items() if key != "hash"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _split_credential(value, prefix):
    if not isinstance(value, str):
        raise AccountsError("credential_invalid", "credential must be a string")
    parts = value.split(".")
    if len(parts) != 3 or parts[0] != prefix or not parts[1] or not parts[2]:
        raise AccountsError("credential_invalid", "credential is malformed")
    return parts[1], parts[2]


def _serialize(store):
    """Serialize credential ledger read-modify-write across workers."""
    from functools import wraps
    from .engine.fs import FileLock

    def wrap(method):
        @wraps(method)
        def locked(self, *args, **kwargs):
            with FileLock(self.accounts_dir / (store + ".lock"), timeout=15):
                return method(self, *args, **kwargs)
        return locked
    return wrap


class Accounts:
    """Accounts, authentication, scoped credentials and the audit chain."""

    def __init__(self, data_root, secrets_root, now=None, *, execution_root=None):
        self.data_root = Path(data_root).resolve()
        self.execution_root = Path(execution_root).resolve() if execution_root is not None else self.data_root.parent
        self.secrets_root = Path(secrets_root).resolve()
        self.accounts_dir = self.data_root / "accounts"
        self.audit_dir = self.data_root / "audit"
        self.root_dir = self.data_root / "root"
        self.bootstrap_path = self.root_dir / "bootstrap-token"
        self.accounts_path = self.accounts_dir / "accounts.json"
        self.sessions_path = self.accounts_dir / "sessions.json"
        self.mcp_keys_path = self.accounts_dir / "mcp_keys.json"
        self.elevated_path = self.accounts_dir / "elevated.json"
        self.audit_path = self.audit_dir / "audit.jsonl"
        self.session_key_path = self.secrets_root / "session.key"
        self._clock = now
        if self.secrets_root.is_dir():
            _hide_secrets_tree(self.secrets_root)
        if self.bootstrap_path.is_file():
            _hide_path_windows(self.bootstrap_path)

    # -- clock ---------------------------------------------------------
    def _now(self):
        value = self._clock() if callable(self._clock) else self._clock
        if value is None:
            return datetime.now(timezone.utc)
        return _coerce_moment(value)

    def _lock_until(self, account):
        raw = account.get("locked_until")
        if not raw:
            return None
        try:
            return _parse_iso(raw)
        except (TypeError, ValueError):
            return None

    def _is_locked(self, account, now=None):
        moment = self._now() if now is None else now
        until = self._lock_until(account)
        return until is not None and moment < until

    def _expire_lock(self, account, now):
        """Drop an expired lock and its counters; return True when it changed."""
        until = self._lock_until(account)
        if until is None or now < until:
            return False
        account["locked_until"] = None
        account["failures"] = {}
        return True

    # -- state ---------------------------------------------------------
    def _load_accounts(self):
        return self._read_accounts(self.accounts_path)

    @staticmethod
    def _read_accounts(path):
        document = _read_json(path, {"schema": ACCOUNTS_SCHEMA, "accounts": {}},
                              object_pairs_hook=_distinct_json_object)
        if not isinstance(document.get("accounts"), dict):
            raise AccountsError("state_corrupt", "accounts.json has no accounts map")
        revision = document.get("revision", 0)
        if (type(revision) is not int or revision < 0
                or not isinstance(document.get("retired_created_at", {}), dict)
                or not isinstance(document.get("retired_queues", {}), dict)):
            raise AccountsError("state_corrupt", "invalid account history")
        owners = 0
        for username, account in document["accounts"].items():
            if (not isinstance(account, dict) or account.get("username") != username
                    or not account.get("created_at") or type(account.get("is_owner", False)) is not bool
                    or type(account.get("prior_identity", False)) is not bool):
                raise AccountsError("state_corrupt", "invalid account identity")
            if account.get("role") == "owner":
                account.update(role="admin", is_owner=True)
            role = _normalise_role(account.get("role"))
            if role not in ROLES or (account.get("is_owner") and
                    (role != "admin" or account.get("status") != "active")):
                raise AccountsError("state_corrupt", "invalid administrator identity")
            owners += int(account.get("is_owner", False))
        if owners > 1 or (owners == 0 and any(
                a.get("role") == "admin" for a in document["accounts"].values())):
            raise AccountsError("state_corrupt", "expected exactly one active owner")
        return document

    def _save_accounts(self, document):
        from .engine.fs import FileLock

        # Never let an older sign-in or account update resurrect a deleted account.
        lock = FileLock(self.accounts_path.with_suffix(".lock"), timeout=15)
        with ExitStack() as stack:
            try:
                stack.enter_context(lock)
            except TimeoutError:
                message = "Timed out waiting for the account store lock. Try again."
                if os.name == "nt" and _wsl_share(self.data_root):
                    message += " If this persists on the WSL share, choose a local Windows folder for OperonSI data."
                raise AccountsError("storage_error", message) from None
            current = self._load_accounts()
            if document.get("revision", 0) != current.get("revision", 0):
                raise AccountsError("account_changed", "account state changed, try again")
            if document == current and document.get("identity_model") == "admin-owner-grant":
                return
            updated = dict(document, schema=ACCOUNTS_SCHEMA, identity_model="admin-owner-grant", revision=current.get("revision", 0) + 1)
            _write_json(self.accounts_path, updated)
            document["revision"] = updated["revision"]

    def _load_sessions(self):
        document = _read_json(self.sessions_path, {"schema": SESSIONS_SCHEMA, "sessions": {}})
        if not isinstance(document.get("sessions"), dict):
            raise AccountsError("state_corrupt", "sessions.json has no sessions map")
        return document

    def _save_sessions(self, document):
        document["schema"] = SESSIONS_SCHEMA
        _write_json(self.sessions_path, document)

    def _load_mcp_keys(self):
        document = _read_json(self.mcp_keys_path, {"schema": MCP_KEYS_SCHEMA, "keys": {}})
        if not isinstance(document.get("keys"), dict):
            raise AccountsError("state_corrupt", "mcp_keys.json has no keys map")
        return document

    def _save_mcp_keys(self, document):
        document["schema"] = MCP_KEYS_SCHEMA
        _write_json(self.mcp_keys_path, document)

    def _load_elevated(self):
        document = _read_json(self.elevated_path, {"schema": ELEVATED_SCHEMA, "tokens": {}})
        if not isinstance(document.get("tokens"), dict):
            raise AccountsError("state_corrupt", "elevated.json has no tokens map")
        return document

    def _save_elevated(self, document):
        document["schema"] = ELEVATED_SCHEMA
        _write_json(self.elevated_path, document)

    def _public(self, account, recovery=None):
        public = {
            "username": account["username"],
            "role": _normalise_role(account.get("role")),
            "status": account.get("status", "active"),
            "created_at": account.get("created_at"),
            "locked": self._is_locked(account),
            "is_owner": account.get("is_owner") is True,
        }
        public["recovery"] = bool(account.get("recovery_sha256"))
        return public

    # -- secrets -------------------------------------------------------
    def _session_key(self):
        if self.secrets_root.is_dir():
            _hide_secrets_tree(self.secrets_root)
        try:
            payload = self.session_key_path.read_bytes()
        except FileNotFoundError:
            _ensure_dir(self.secrets_root)
            _hide_path_windows(self.secrets_root)
            group = secrets.token_bytes(32)
            try:
                descriptor = os.open(
                    self.session_key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
            except FileExistsError:
                payload = self.session_key_path.read_bytes()
            else:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(group)
                    handle.flush()
                    os.fsync(handle.fileno())
                _chmod(self.session_key_path, 0o600)
                _hide_secrets_tree(self.secrets_root)
                return group
        except OSError as error:
            raise AccountsError("secrets_unavailable", str(error)) from error
        if len(payload) < 32:
            raise AccountsError("secrets_invalid", "session.key is shorter than 32 bytes")
        return payload[:32]

    def _bootstrap_path(self, token_file=None):
        return Path(token_file) if token_file else self.bootstrap_path

    def mint_bootstrap_token(self, token_file=None):
        """Create the one-time install token while the account store is empty."""
        document = self._load_accounts()
        if document["accounts"]:
            raise AccountsError(
                "already_initialized",
                "a bootstrap token requires an empty account store",
                {"accounts": len(document["accounts"])},
            )
        _ensure_dir(self.data_root)
        _ensure_dir(self.root_dir)
        now = self._now()
        token = BOOTSTRAP_PREFIX + secrets.token_hex(BOOTSTRAP_RANDOM_BYTES)
        record = {
            "schema": BOOTSTRAP_SCHEMA,
            "token": token,
            "created_at": _iso(now),
            "expires_at": _iso(now + timedelta(seconds=BOOTSTRAP_TTL_SECONDS)),
        }
        path = self._bootstrap_path(token_file)
        _write_json(path, record)
        return {"path": str(path), "expires_at": record["expires_at"]}

    def bootstrap_present(self):
        return self.bootstrap_path.exists()

    def _consume_bootstrap_token(self, token_file):
        path = self._bootstrap_path(token_file)
        try:
            document = _read_json(path, {}, code="bootstrap_token_invalid")
        except AccountsError as error:
            raise AccountsError(
                "bootstrap_token_invalid", "bootstrap token is missing or unreadable"
            ) from error
        if document.get("schema") != BOOTSTRAP_SCHEMA or not isinstance(
            document.get("token"), str
        ):
            raise AccountsError("bootstrap_token_invalid", "bootstrap token record is invalid")
        try:
            expires = _coerce_moment(document.get("expires_at"))
        except (TypeError, ValueError) as error:
            raise AccountsError(
                "bootstrap_token_invalid", "bootstrap token has no valid expiry"
            ) from error
        if expires is not None and self._now() >= expires:
            raise AccountsError("bootstrap_token_invalid", "bootstrap token has expired")
        return path

    # -- tokens --------------------------------------------------------
    def _sign_token(self, payload):
        encoded = _b64encode(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        signed = TOKEN_VERSION + "." + encoded
        signature = hmac.new(
            self._session_key(), signed.encode("ascii"), hashlib.sha256
        ).digest()
        return signed + "." + _b64encode(signature)

    def _check_token(self, token):
        if not isinstance(token, str):
            raise AccountsError("invalid_token", "token must be a string")
        parts = token.split(".")
        if len(parts) != 3 or parts[0] != TOKEN_VERSION or not parts[1] or not parts[2]:
            raise AccountsError("invalid_token", "token is malformed")
        signed = parts[0] + "." + parts[1]
        expected = hmac.new(
            self._session_key(), signed.encode("ascii"), hashlib.sha256
        ).digest()
        try:
            supplied = _b64decode(parts[2])
        except (ValueError, TypeError) as error:
            raise AccountsError("invalid_token", "token signature is malformed") from error
        if not hmac.compare_digest(expected, supplied):
            raise AccountsError("invalid_token", "token signature does not match")
        try:
            payload = json.loads(_b64decode(parts[1]).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            raise AccountsError("invalid_token", "token payload is malformed") from error
        if not isinstance(payload, dict):
            raise AccountsError("invalid_token", "token payload is not an object")
        for field in ("sub", "role", "sid", "iat", "exp", "abs"):
            if not isinstance(payload.get(field), str) or not payload[field]:
                raise AccountsError("invalid_token", "token payload misses " + field)
        if not isinstance(payload.get("recovery"), bool):
            raise AccountsError("invalid_token", "token payload misses recovery")
        try:
            _parse_iso(payload["iat"])
            _parse_iso(payload["exp"])
            _parse_iso(payload["abs"])
        except (TypeError, ValueError) as error:
            raise AccountsError("invalid_token", "token times are malformed") from error
        return payload

    @_serialize("session-ledger")
    def _issue_session(self, account, source, channel, now):
        sid = secrets.token_hex(16)
        payload = {
            "sub": account["username"],
            "role": _normalise_role(account["role"]),
            "sid": sid,
            "iat": _iso(now),
            "exp": _iso(now + timedelta(seconds=IDLE_SECONDS)),
            "abs": _iso(now + timedelta(seconds=ABSOLUTE_SECONDS)),
            "recovery": False,
        }
        token = self._sign_token(payload)
        document = self._load_sessions()
        document["sessions"][sid] = {
            "sid": sid,
            "sub": account["username"],
            "account_created_at": account["created_at"],
            "generation": _peer_generation(account),
            "role": _normalise_role(account["role"]),
            "created_at": _iso(now),
            "last_seen": _iso(now),
            "expires_at": payload["exp"],
            "absolute_expires_at": payload["abs"],
            "source": source,
            "channel": channel,
        }
        self._save_sessions(document)
        return {"token": token, "expires_at": payload["exp"], "sid": sid}

    @_serialize("session-ledger")
    def _revoke_sessions(self, username):
        document = self._load_sessions()
        doomed = [
            sid
            for sid, record in document["sessions"].items()
            if isinstance(record, dict) and record.get("sub") == username
        ]
        for sid in doomed:
            document["sessions"].pop(sid, None)
        if doomed:
            self._save_sessions(document)
        return len(doomed)

    @_serialize("personal-keys")
    def _revoke_mcp_keys(self, username):
        document = self._load_mcp_keys()
        changed = False
        now = self._now()
        for record in document["keys"].values():
            if not isinstance(record, dict) or record.get("sub") != username:
                continue
            if not record.get("revoked"):
                record["revoked"] = True
                record["revoked_at"] = _iso(now)
                changed = True
        if changed:
            self._save_mcp_keys(document)

    # -- audit ---------------------------------------------------------
    def _last_audit_entry(self):
        last = None
        try:
            with open(self.audit_path, encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        last = line.strip()
        except FileNotFoundError:
            return None
        if last is None:
            return None
        try:
            entry = json.loads(last)
        except ValueError as error:
            raise AccountsError("audit_corrupt", "audit log tail is not JSON") from error
        if not isinstance(entry, dict):
            raise AccountsError("audit_corrupt", "audit log tail is not an object")
        if not isinstance(entry.get("hash"), str) or not isinstance(entry.get("seq"), int):
            raise AccountsError("audit_corrupt", "audit log tail misses hash or seq")
        if not hmac.compare_digest(_audit_hash(entry), entry["hash"]):
            raise AccountsError("audit_corrupt", "audit log tail hash does not match")
        return entry

    @_serialize("audit-ledger")
    def _audit(self, event, account=None, details=None):
        """Append one hash-chained entry; callers must not pass secrets."""
        _ensure_dir(self.audit_dir)
        last = self._last_audit_entry()
        entry = {
            "schema": AUDIT_SCHEMA,
            "seq": 1 if last is None else last["seq"] + 1,
            "at": _iso(self._now()),
            "event": event,
            "prev": AUDIT_GENESIS if last is None else last["hash"],
        }
        if account is not None:
            entry["account"] = account
        if details:
            entry["details"] = details
        entry["hash"] = _audit_hash(entry)
        line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
        descriptor = os.open(
            self.audit_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
        )
        try:
            os.write(descriptor, line.encode("utf-8"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        _chmod(self.audit_path, 0o600)

    def verify_audit_chain(self):
        """Return True when every audit line links to its predecessor."""
        try:
            handle = open(self.audit_path, encoding="utf-8")
        except FileNotFoundError:
            return True
        except OSError:
            return False
        previous = AUDIT_GENESIS
        expected_seq = 1
        try:
            with handle:
                for line in handle:
                    if not line.strip():
                        return False
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        return False
                    if not isinstance(entry, dict):
                        return False
                    if entry.get("seq") != expected_seq or entry.get("prev") != previous:
                        return False
                    if not isinstance(entry.get("hash"), str):
                        return False
                    if not hmac.compare_digest(_audit_hash(entry), entry["hash"]):
                        return False
                    previous = entry["hash"]
                    expected_seq += 1
        except OSError:
            return False
        return True

    def record_audit(self, event, account=None, details=None):
        """Append one authorization audit entry to the hash chain.

        The root CLI and the MCP adapter call this to record a denied
        administrator-only action.  Callers must never pass passwords or
        tokens in details.
        """

        if not isinstance(event, str) or not event.strip():
            raise AccountsError("invalid_request", "audit event must be a name")
        if details is not None and not isinstance(details, dict):
            raise AccountsError("invalid_request", "audit details must be an object")
        cleaned = None
        if details:
            cleaned = {str(key): value for key, value in details.items() if value is not None}
        self._audit(event.strip(), account=account, details=cleaned)

    # -- accounts ------------------------------------------------------
    @staticmethod
    def _retired_at(document, username):
        key = hashlib.sha256(username.encode("utf-8")).hexdigest()
        retired = document.get("retired_created_at", {})
        if key not in retired:
            return key, None
        try:
            moment = datetime.fromisoformat(retired[key])
            if moment.tzinfo is None:
                raise ValueError
            return key, moment.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            raise AccountsError("state_corrupt", "invalid retired account time") from None

    def name_reused(self, username):
        """Unqualified historical ownership cannot follow a deleted account."""
        document = self._load_accounts()
        return (self._retired_at(document, username)[1] is not None
                or document["accounts"].get(username, {}).get("prior_identity", False))

    @classmethod
    def workspace_directory(cls, data, username, *, created_at=None):
        """Resolve the workspace for a verified account without inheriting a retired identity."""
        data = Path(data).resolve()
        document = cls._read_accounts(data / "accounts" / "accounts.json")
        return cls._workspace_directory(data, document, username, created_at)

    @classmethod
    def _workspace_directory(cls, data, document, username, created_at):
        from .account_settings import account_key
        from .graphs.bindings import _filename

        if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
            raise AccountsError("permission_denied", "Expected an account name")
        retired = cls._retired_at(document, username)[1]
        account = document["accounts"].get(username)
        creation = account.get("created_at") if account else None
        if created_at is not None and (creation != created_at or account.get("status") != "active"):
            raise AccountsError("permission_denied", "Workspace account changed")
        # Distinguish names that would alias each other or a device on Windows.
        separate = (retired is not None or username.casefold() != username
                    or (account or {}).get("prior_identity", False))
        try:
            _filename(username, "workspace")
        except ValueError:
            separate = True
        base = data / "workspaces"
        if separate:
            if not creation:
                raise AccountsError("permission_denied", "Workspace owner is unavailable")
            directory = base / ".accounts" / account_key({"username": username, "created_at": creation})
        else:
            directory = base / username
        if directory.resolve() != directory:
            raise AccountsError("permission_denied", "Unexpected link in workspace")
        if os.name == "nt" and directory.exists() and directory.resolve().name != directory.name:
            raise AccountsError("permission_denied", "Mismatched workspace name")
        return directory

    def _new_account(self, document, username, role, password, now, recovery_sha256=None):
        from .account_settings import account_key
        from .analysis import AnalysisError
        from .analysis_files import _lstat, _pinned_directory

        # Workspace keys use the original creation string, including its precision.
        # Advance only the new identity, including across a stopped or rewound clock.
        _, retired = self._retired_at(document, username)
        prior = False
        try:
            created = now if retired is None or now > retired else retired + timedelta(microseconds=1)
            while True:
                identity = {"username": username, "created_at": _iso(created)}
                # Older deletions did not retain a timestamp. Never adopt their storage.
                key = account_key(identity)
                for parts in (("analysis",), ("workspaces", ".accounts")):
                    try:
                        with _pinned_directory(self.data_root, parts, traverse_only=True) as (folder, parent, _):
                            _lstat(folder / key, parent)
                    except FileNotFoundError:
                        continue
                    prior = True
                    break
                else:
                    break
                created += timedelta(microseconds=1)
        except (AnalysisError, OverflowError, OSError):
            raise AccountsError("state_corrupt", "cannot allocate a distinct workspace") from None
        return {
            "username": username,
            "peer_generation": secrets.token_hex(16),
            "role": role,
            "status": "active",
            "created_at": identity["created_at"],
            **({"prior_identity": True} if prior else {}),
            "password": _password_record(password, _iso(now)),
            "recovery_sha256": recovery_sha256,
            "failures": {},
            "locked_until": None,
        }

    def _prepare_workspace(self, document, account):
        """Create fixed directories before publishing the login identity."""
        from .analysis import AnalysisError, Workspace
        from .analysis_files import _pinned_directory
        from .bytecode import io_path
        from .file_browse import PERSONAL, _provision

        ws = Workspace(self.data_root, account, root=self.execution_root)
        data = self.data_root

        def reserve(directory):
            with _pinned_directory(data, directory.parent.relative_to(data).parts,
                                   create=True, traverse_only=True) as (_, parent, _verify):
                if os.name == "nt":
                    os.mkdir(io_path(directory), 0o700)
                else:
                    os.mkdir(directory.name, 0o700, dir_fd=parent)

        try:
            personal = self._workspace_directory(data, document, ws.username, ws.created_at)
            try:
                reserve(personal)
            except FileExistsError:
                # Earlier stores omitted retirement records. An unowned legacy tree
                # must never become the newly created account's files or mailbox.
                if personal != data / "workspaces" / ws.username:
                    raise
                for name in PERSONAL:
                    try:
                        with _pinned_directory(data, (personal / name).relative_to(data).parts, traverse_only=True):
                            pass
                    except FileNotFoundError:
                        continue
                account["prior_identity"] = True
                personal = self._workspace_directory(data, document, ws.username, ws.created_at)
                reserve(personal)
            _provision(ws, personal, shared=False)
            if account.get("is_owner"):
                _provision(ws, self.data_root / "root-workspace", shared=True)
        except (AnalysisError, OSError, RuntimeError, ValueError):
            raise AccountsError("storage_error", "Cannot initialize workspace directories safely") from None

    def bootstrap(self, username="admin", token_file=None, recovery_secret=None):
        """Create the first account after a valid one-time install token."""
        username = _clean_username(username)
        document = self._load_accounts()
        if document["accounts"]:
            raise AccountsError(
                "already_initialized",
                "bootstrap is only allowed while no account exists",
                {"accounts": len(document["accounts"])},
            )
        path = self._consume_bootstrap_token(token_file)
        now = self._now()
        password = generate_password()
        if recovery_secret is None:
            recovery_secret = RECOVERY_PREFIX + secrets.token_hex(16)
        account = self._new_account(
            document, username, "user", password, now, _digest_secret(recovery_secret)
        )
        account.update(role="admin", is_owner=True)
        document["accounts"][username] = account
        self._prepare_workspace(document, account)
        self._session_key()
        self._save_accounts(document)
        _remove(path)
        self._audit("bootstrap", account=username, details={"role": "admin", "is_owner": True})
        return {
            "account": self._public(account),
            "password": password,
            "recovery_secret": recovery_secret,
        }

    def create(self, username, role="user", password=None, recovery_secret=None, *, actor=None):
        """Create an account; a generated password is returned exactly once."""
        username = _clean_username(username)
        role = _normalise_role(role)
        if role != "user":
            raise AccountsError("role_invalid", "New accounts must have the user role")
        generated = password is None
        if generated:
            password = generate_password()
        else:
            password = _clean_primary_password(password)
        document = self._load_accounts()
        if actor is not None:
            self._manager(document, actor)
        if username in document["accounts"]:
            raise AccountsError("account_exists", "account already exists")
        now = self._now()
        account = self._new_account(
            document,
            username,
            role,
            password,
            now,
            _digest_secret(recovery_secret) if recovery_secret is not None else None,
        )
        document["accounts"][username] = account
        self._prepare_workspace(document, account)
        self._save_accounts(document)
        self._audit("account-create", account=username, details={"role": role})
        return {
            "account": self._public(account),
            "password": password if generated else None,
        }

    def _manager(self, document, actor, target=None, *, owner=False):
        manager = document["accounts"].get(actor.get("username"))
        if (not manager or manager["created_at"] != actor.get("created_at")
                or manager.get("role") != "admin" or manager.get("status") != "active"
                or self._is_locked(manager)):
            raise AccountsError("permission_denied", "An active administrator is required")
        if (owner or (target is not None and target.get("role") == "admin")) and not manager.get("is_owner"):
            raise AccountsError("permission_denied", "Only the owner may manage administrators")
        return manager

    def set_role(self, actor, username, role, *, created_at=None):
        if role not in ROLES:
            raise AccountsError("role_invalid", "Expected admin or user")
        return self._appoint(actor, username, role, created_at)

    def transfer_owner(self, actor, username, *, created_at=None):
        return self._appoint(actor, username, None, created_at)

    def _appoint(self, actor, username, role, created_at):
        document = self._load_accounts()
        manager = self._manager(document, actor, owner=True)
        target = document["accounts"].get(_clean_username(username))
        if (not target or (created_at is not None and target["created_at"] != created_at)
                or target.get("status") != "active" or self._is_locked(target)):
            raise AccountsError("account_changed", "Select an active account and confirm its identity")
        if target is manager:
            raise AccountsError("owner_immutable", "Transfer ownership to another administrator first")
        if role is None:
            if target["role"] != "admin":
                raise AccountsError("role_invalid", "Transfer ownership to an administrator")
            manager["is_owner"] = False
            target["is_owner"] = True
        else:
            target["role"] = role
        # The revision check commits both sides together or neither.
        self._save_accounts(document)
        self._audit("transfer-owner" if role is None else "set-role", account=manager["username"],
                    details={"username": target["username"], "created_at": target["created_at"],
                             "role": target["role"]})
        return self._public(target)

    def list(self, *, only=None):
        """Public account view; never exposes hashes or recovery digests."""
        rows = []
        for username, account in sorted(self._load_accounts()["accounts"].items()):
            if only is not None and username != only:
                continue
            row = self._public(account)
            rows.append(row)
        return rows

    def disable(self, username, *, actor=None, created_at=None):
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if actor is not None:
            target = document["accounts"].get(username)
            self._manager(document, actor, target)
            if target and created_at != target["created_at"]:
                raise AccountsError("account_changed", "Confirm the current account identity")
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if account.get("is_owner"):
            raise AccountsError("owner_immutable", "the owner account cannot be disabled")
        account["status"] = "disabled"
        account["peer_generation"] = secrets.token_hex(16)
        self._save_accounts(document)
        self._revoke_sessions(username)
        self._revoke_mcp_keys(username)
        self._audit("disable", account=username)
        return self._public(account)

    def enable(self, username, *, actor=None, created_at=None):
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if actor is not None:
            target = document["accounts"].get(username)
            self._manager(document, actor, target)
            if target and created_at != target["created_at"]:
                raise AccountsError("account_changed", "Confirm the current account identity")
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        account["status"] = "active"
        self._save_accounts(document)
        self._audit("enable", account=username)
        return self._public(account)

    @_serialize("tickets")
    def delete(self, username, *, ordinary_only=False, actor=None, created_at=None):
        """Delete an account and every credential that belongs to it."""
        username = _clean_username(username)
        document = self._load_accounts()
        if username not in document["accounts"]:
            raise AccountsError("account_unknown", "account does not exist")
        if actor is not None:
            target = document["accounts"].get(username)
            self._manager(document, actor, target)
            if target and created_at != target["created_at"]:
                raise AccountsError("account_changed", "Confirm the current account identity")
        role = _normalise_role(document["accounts"][username].get("role"))
        if ordinary_only and role != "user":
            raise AccountsError("forbidden", "Only ordinary accounts may be removed")
        if document["accounts"][username].get("is_owner"):
            raise AccountsError("owner_immutable", "the owner account cannot be deleted")
        key, retired = self._retired_at(document, username)
        try:
            created = datetime.fromisoformat(document["accounts"][username]["created_at"])
            if created.tzinfo is None:
                raise ValueError
            created = created.astimezone(timezone.utc)
        except (KeyError, TypeError, ValueError, OverflowError):
            raise AccountsError("state_corrupt", "invalid account creation time") from None
        document.setdefault("retired_created_at", {})[key] = _iso(max(created, retired or created))
        from .analysis import Workspace
        ws = Workspace(self.data_root, document["accounts"].pop(username), root=self.execution_root)
        # Serialize with receipt admission. Preserve only the identity hashes
        # needed to settle abandoned queue entries during scheduled removal.
        with ws.storage.lock:
            if os.path.lexists(ws.base / "pending"):
                document.setdefault("retired_queues", {})[ws.base.name] = ws._stored_scope()
            self._save_accounts(document)
        self._revoke_sessions(username)
        self._revoke_mcp_keys(username)
        elevated = self._load_elevated()
        doomed = [
            token_id
            for token_id, record in elevated["tokens"].items()
            if isinstance(record, dict) and record.get("sub") == username
        ]
        for token_id in doomed:
            elevated["tokens"].pop(token_id, None)
        if doomed:
            self._save_elevated(elevated)
        self._audit("delete", account=username)

    def reset(self, username, *, ordinary_only=False, actor=None, created_at=None):
        """Set a new random password and revoke sessions and scoped keys."""
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if actor is not None:
            target = document["accounts"].get(username)
            self._manager(document, actor, target)
            if target and created_at != target["created_at"]:
                raise AccountsError("account_changed", "Confirm the current account identity")
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if account.get("is_owner"):
            raise AccountsError("owner_immutable", "The owner must use personal password change")
        if ordinary_only and _normalise_role(account.get("role")) != "user":
            raise AccountsError("forbidden", "Only ordinary accounts may have their password reset")
        now = self._now()
        password = generate_password()
        account["password"] = _password_record(password, _iso(now))
        account["peer_generation"] = secrets.token_hex(16)
        account["failures"] = {}
        account["locked_until"] = None
        self._save_accounts(document)
        revoked = self._revoke_sessions(username)
        self._revoke_mcp_keys(username)
        self._audit("reset", account=username, details={"revoked_sessions": revoked})
        return password

    def unlock(self, username, by="cli", *, actor=None, created_at=None):
        """Clear a lockout; the caller must already be an authenticated admin."""
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if actor is not None:
            target = document["accounts"].get(username)
            self._manager(document, actor, target)
            if target and created_at != target["created_at"]:
                raise AccountsError("account_changed", "Confirm the current account identity")
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        account["failures"] = {}
        account["locked_until"] = None
        self._save_accounts(document)
        self._audit("unlock", account=username, details={"by": str(by)})
        return self._public(account)

    def change_password(self, username, current, new):
        """Verify the current password and revoke sessions."""
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if not _verify_password_record(account.get("password"), current):
            raise AccountsError("invalid_password", "current password is not correct")
        password = _clean_primary_password(new)
        now = self._now()
        account["password"] = _password_record(password, _iso(now))
        account["peer_generation"] = secrets.token_hex(16)
        account["failures"] = {}
        account["locked_until"] = None
        self._save_accounts(document)
        revoked = self._revoke_sessions(username)
        self._audit(
            "password-change", account=username, details={"revoked_sessions": revoked}
        )
        return self._public(account)

    def set_recovery(self, username, secret, actor="cli"):
        """Store only the SHA-256 digest of a caller-issued recovery secret."""
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        account["recovery_sha256"] = _digest_secret(secret)
        self._save_accounts(document)
        self._audit("recovery-set", account=username, details={"by": str(actor)})
        return self._public(account)

    def recover(self, username, secret, new_password, source="cli", channel="cli"):
        """One-step recovery: digest check, password replace, full revocation."""
        username = _clean_username(username)
        source = str(source) if source is not None else "unknown"
        channel = str(channel) if channel is not None else "unknown"
        document = self._load_accounts()
        account = document["accounts"].get(username)
        now = self._now()
        if account is None:
            self._login_failure(username, source, channel, "unknown_account")
            raise AccountsError("invalid_credentials", "invalid username or recovery secret")
        if account.get("status") != "active":
            self._login_failure(username, source, channel, "account_disabled")
            raise AccountsError("account_disabled", "account is disabled")
        if self._is_locked(account, now):
            until = self._lock_until(account)
            raise AccountsError(
                "account_locked",
                "account is locked",
                {
                    "locked_until": _iso(until),
                    "retry_after": int((until - now).total_seconds()),
                },
            )
        self._expire_lock(account, now)
        digest = account.get("recovery_sha256")
        if not isinstance(digest, str) or not _verify_secret(secret, digest):
            count = self._record_failure(account, source, now)
            if count >= LOCKOUT_FAILURES:
                until = now + timedelta(seconds=LOCKOUT_SECONDS)
                account["locked_until"] = _iso(until)
                self._save_accounts(document)
                self._login_failure(username, source, channel, "account_locked")
                raise AccountsError(
                    "account_locked",
                    "too many failed recovery attempts; account is locked",
                    {"locked_until": _iso(until), "retry_after": LOCKOUT_SECONDS},
                )
            self._save_accounts(document)
            self._login_failure(username, source, channel, "invalid_recovery_secret")
            raise AccountsError("invalid_credentials", "invalid username or recovery secret")
        password = _clean_primary_password(new_password)
        account["password"] = _password_record(password, _iso(now))
        account["peer_generation"] = secrets.token_hex(16)
        account["failures"] = {}
        account["locked_until"] = None
        self._save_accounts(document)
        revoked = self._revoke_sessions(username)
        self._revoke_mcp_keys(username)
        self._audit("recovery", account=username, details={"revoked_sessions": revoked})
        return self._public(account)

    # -- login ---------------------------------------------------------
    def _record_failure(self, account, source, now):
        failures = account.setdefault("failures", {})
        record = failures.get(source)
        count = int(record.get("count", 0)) if isinstance(record, dict) else 0
        count += 1
        retry_after = min(2 ** min(count - 1, 16), MAX_BACKOFF_SECONDS)
        failures[source] = {
            "count": count,
            "last": _iso(now),
            "retry_after": retry_after,
        }
        return count

    def _login_failure(self, username, source, channel, reason, details=None):
        payload = {"source": source, "channel": channel, "reason": reason}
        if details:
            payload.update(details)
        self._audit("login-failure", account=username, details=payload)

    def login(self, username, password, source, channel):
        """Verify a password and return a signed session token."""
        return self._login(username, password, source, channel, remote=False)

    def login_remote(self, username, password):
        """Authenticate a peer without also creating a local session."""
        with self._remote_sessions_lock():
            return self._login(username, password, "remote", "remote", remote=True)

    def _login(self, username, password, source, channel, *, remote):
        username = _clean_username(username)
        source = str(source) if source is not None else "unknown"
        channel = str(channel) if channel is not None else "unknown"
        document = self._load_accounts()
        account = document["accounts"].get(username)
        now = self._now()
        if account is None:
            _burn_password_check(password)
            self._login_failure(username, source, channel, "unknown_account")
            raise AccountsError("invalid_credentials", "invalid username or password")
        if account.get("status") != "active":
            self._login_failure(username, source, channel, "account_disabled")
            raise AccountsError("account_disabled", "account is disabled")
        if self._is_locked(account, now):
            until = self._lock_until(account)
            self._login_failure(username, source, channel, "account_locked")
            raise AccountsError(
                "account_locked",
                "account is locked",
                {"locked_until": _iso(until), "retry_after": int((until - now).total_seconds())},
            )
        verified = _verify_password_record(account.get("password"), password)
        # Recheck after the slow password verification, before issuing a session.
        document = self._load_accounts()
        current = document["accounts"].get(username)
        if current != account:
            self._login_failure(username, source, channel, "account_changed")
            raise AccountsError("invalid_credentials", "account changed during sign-in")
        account = current
        self._expire_lock(account, now)
        if verified:
            account["failures"] = {}
            account["locked_until"] = None
            if not _peer_generation(account):
                account["peer_generation"] = secrets.token_hex(16)
            self._save_accounts(document)
            if remote:
                issued = self._issue_remote_session(account, None)
            else:
                issued = self._issue_session(account, source, channel, now)
            self._audit("login-success", account=username, details={"source": source, "channel": channel})
            if remote:
                return issued
            return {
                "token": issued["token"],
                "account": self._public(account),
                "role": _normalise_role(account["role"]),
                "expires_at": issued["expires_at"],
            }
        count = self._record_failure(account, source, now)
        if count >= LOCKOUT_FAILURES:
            until = now + timedelta(seconds=LOCKOUT_SECONDS)
            account["locked_until"] = _iso(until)
            self._save_accounts(document)
            self._login_failure(
                username, source, channel, "account_locked", {"attempts": count}
            )
            raise AccountsError(
                "account_locked",
                "too many failed attempts; account is locked",
                {"locked_until": _iso(until), "retry_after": LOCKOUT_SECONDS},
            )
        self._save_accounts(document)
        retry_after = account["failures"][source]["retry_after"]
        self._login_failure(
            username, source, channel, "invalid_credentials", {"attempts": count}
        )
        raise AccountsError(
            "invalid_credentials",
            "invalid username or password",
            {"attempts": count, "retry_after": retry_after},
        )

    def verify_password(self, username, password):
        """Check one password without issuing a session (password step-up)."""

        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        now = self._now()
        if account is None:
            _burn_password_check(password)
            raise AccountsError("invalid_credentials", "invalid username or password")
        if account.get("status") != "active":
            raise AccountsError("account_disabled", "account is disabled")
        if self._is_locked(account, now):
            until = self._lock_until(account)
            raise AccountsError(
                "account_locked",
                "account is locked",
                {"locked_until": _iso(until), "retry_after": int((until - now).total_seconds())},
            )
        self._expire_lock(account, now)
        if _verify_password_record(account.get("password"), password):
            account["failures"] = {}
            account["locked_until"] = None
            self._save_accounts(document)
            self._audit("password-step-up", account=username, details={"source": "cli"})
            return self._public(account)
        count = self._record_failure(account, "local", now)
        if count >= LOCKOUT_FAILURES:
            account["locked_until"] = _iso(now + timedelta(seconds=LOCKOUT_SECONDS))
        self._save_accounts(document)
        raise AccountsError("invalid_credentials", "invalid username or password")

    def issue_local_session(self, username, source="desktop", channel="ui"):
        """Issue a session for a trusted local adapter such as the desktop shell.

        A process that owns the data root already holds the session signing
        material and account store; this entry point lets it open a normal,
        ``verify``-compatible session instead of inventing a second credential
        format.  It must not be exposed by a remote transport.
        """
        username = _clean_username(username)
        source = str(source) if source is not None else "desktop"
        channel = str(channel) if channel is not None else "ui"
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if account.get("status") != "active":
            raise AccountsError("account_disabled", "account is disabled")
        now = self._now()
        if self._is_locked(account, now):
            raise AccountsError("account_locked", "The account is locked")
        issued = self._issue_session(account, source, channel, now)
        self._audit(
            "local-session-issue",
            account=username,
            details={"source": source, "channel": channel},
        )
        return {
            "token": issued["token"],
            "account": self._public(account),
            "role": _normalise_role(account["role"]),
            "expires_at": issued["expires_at"],
        }

    # -- sessions ------------------------------------------------------
    def verify_http(self, token):
        if isinstance(token, str) and token.startswith("api."):
            return self.verify_api_key(token)
        return self.verify(token)

    @_serialize("session-ledger")
    def verify(self, token):
        """Return the account for a live token or raise ``invalid_token``."""
        if isinstance(token, str) and token.startswith(("api.", "mcp.")):
            from .url_operations import credential_kind
            kind = credential_kind(token)
            if kind in ("api", "mcp"):
                return self.verify_mcp_key(token, kind=kind)
            raise AccountsError("invalid_token", "A user login is required")
        payload = self._check_token(token)
        now = self._now()
        document = self._load_accounts()
        account = document["accounts"].get(payload["sub"])
        if account is None or account.get("status") != "active":
            raise AccountsError("invalid_token", "account is not active")
        sessions = self._load_sessions()
        sid = payload["sid"]
        record = sessions["sessions"].get(sid)
        if (not isinstance(record, dict) or record.get("sub") != payload["sub"]
                or record.get("account_created_at") != account["created_at"]
                or record.get("generation") != _peer_generation(account) or self._is_locked(account, now)):
            raise AccountsError("invalid_token", "session is not active")
        absolute = _parse_iso(payload["abs"])
        if now >= absolute:
            sessions["sessions"].pop(sid, None)
            self._save_sessions(sessions)
            raise AccountsError("invalid_token", "session expired")
        last_seen = _parse_iso(record.get("last_seen") or record.get("created_at"))
        if now - last_seen >= timedelta(seconds=IDLE_SECONDS):
            sessions["sessions"].pop(sid, None)
            self._save_sessions(sessions)
            raise AccountsError("invalid_token", "session expired")
        if now - last_seen >= timedelta(seconds=1):
            record["last_seen"] = _iso(now)
            self._save_sessions(sessions)
        return self._public(account, recovery=payload["recovery"])

    @_serialize("session-ledger")
    def logout(self, token):
        """Revoke one session; logging out an already expired token is harmless."""
        payload = self._check_token(token)
        sessions = self._load_sessions()
        if sessions["sessions"].pop(payload["sid"], None) is not None:
            self._save_sessions(sessions)

    # -- scoped MCP keys ----------------------------------------------
    @_serialize("personal-keys")
    def issue_mcp_key(self, username, ttl_days=DEFAULT_MCP_KEY_TTL_DAYS, scope="@results", *,
                      name="", kind="mcp", created_at=None, generation=None):
        """Issue a scoped MCP key; only its SHA-256 digest is stored."""
        if (kind not in ("api", "mcp") or not isinstance(name, str)
                or len(name) > 80 or (name and not name.isprintable())):
            raise AccountsError("invalid_argument", "Expected a short printable key label and api or mcp")
        scope = _clean_scope(scope)
        username = _clean_username(username)
        if ttl_days is None:
            days = None
        else:
            try:
                days = float(ttl_days)
            except (TypeError, ValueError) as error:
                raise AccountsError("ttl_invalid", "ttl_days must be a number") from error
            if isinstance(ttl_days, bool) or not 0 < days <= 36500:
                raise AccountsError("ttl_invalid", "ttl_days must be positive")
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if account.get("status") != "active":
            raise AccountsError("account_disabled", "account is disabled")
        now = self._now()
        if (self._is_locked(account, now) or (created_at is not None and account["created_at"] != created_at)
                or (generation is not None and generation != _peer_generation(account))):
            raise AccountsError("account_changed", "The account is no longer available")
        expires = None if days is None else now + timedelta(days=days)
        expires_at = _iso(expires) if expires is not None else None
        key_id = secrets.token_hex(8)
        key = kind + "." + key_id + "." + secrets.token_urlsafe(32)
        store = self._load_mcp_keys()
        store["keys"][key_id] = {
            "kind": kind,
            "name": name.strip(),
            "generation": _peer_generation(account),
            "key_id": key_id,
            "sub": username,
            "account_created_at": account["created_at"],
            "sha256": hashlib.sha256(key.encode("utf-8")).hexdigest(),
            "created_at": _iso(now),
            "expires_at": expires_at,
            "scope": scope,
            "revoked": False,
        }
        self._save_mcp_keys(store)
        self._audit(
            kind + "-key-issue",
            account=username,
            details={"key_id": key_id, "expires_at": expires_at, "scope": scope},
        )
        return {"key": key, "key_id": key_id, "expires_at": expires_at, "scope": scope,
                "kind": kind, "name": name.strip()}

    def issue_api_key(self, username, ttl_days=DEFAULT_MCP_KEY_TTL_DAYS, scope="@results", **keywords):
        return self.issue_mcp_key(username, ttl_days, scope, kind="api", **keywords)

    def verify_api_key(self, key):
        return self.verify_mcp_key(key, kind="api")

    @classmethod
    def _owns_mcp_key(cls, document, username, record):
        account = document["accounts"].get(username)
        if not account or not isinstance(record, dict) or record.get("sub") != username:
            return False
        if "account_created_at" not in record:
            return cls._retired_at(document, username)[1] is None and not account.get("prior_identity")
        return record["account_created_at"] == account["created_at"]

    def verify_mcp_key(self, key, *, kind="mcp"):
        """Return the account for a live MCP key or raise ``invalid_mcp_key``."""
        try:
            key_id, _secret = _split_credential(key, kind)
        except AccountsError as error:
            raise AccountsError("invalid_mcp_key", "MCP key is not valid") from error
        store = self._load_mcp_keys()
        record = store["keys"].get(key_id)
        if not isinstance(record, dict) or record.get("revoked") or record.get("kind") != kind:
            raise AccountsError("invalid_mcp_key", "MCP key is not valid")
        now = self._now()
        if record.get("expires_at") is not None:
            try:
                expires = _parse_iso(record["expires_at"])
            except (KeyError, TypeError, ValueError) as error:
                raise AccountsError("invalid_mcp_key", "MCP key is not valid") from error
            if now >= expires:
                raise AccountsError("invalid_mcp_key", "MCP key has expired")
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(str(record.get("sha256", "")), digest):
            raise AccountsError("invalid_mcp_key", "MCP key is not valid")
        document = self._load_accounts()
        account = document["accounts"].get(record.get("sub"))
        if (account is None or account.get("status") != "active"
                or self._is_locked(account, now) or record.get("generation") != _peer_generation(account)
                or not self._owns_mcp_key(document, record.get("sub"), record)):
            raise AccountsError("invalid_mcp_key", "account is not active")
        public = self._public(account)
        public.update(scope=record["scope"], credential_kind=kind, key_id=key_id)
        return public

    @_serialize("personal-keys")
    def revoke_mcp_key(self, key_id, *, username=None, kind="mcp", created_at=None):
        """Revoke one MCP key; the record is kept so the audit trail stays complete."""
        store = self._load_mcp_keys()
        record = store["keys"].get(key_id)
        if (not isinstance(record, dict) or record.get("kind") != kind
                or (created_at is not None and record.get("account_created_at") != created_at)) or (
                username is not None and not self._owns_mcp_key(self._load_accounts(), username, record)):
            raise AccountsError("key_unknown", "MCP key does not exist")
        if not record.get("revoked"):
            record["revoked"] = True
            record["revoked_at"] = _iso(self._now())
            self._save_mcp_keys(store)
            self._audit(
                kind + "-key-revoke",
                account=record.get("sub"),
                details={"key_id": key_id},
            )
        return True

    def list_mcp_keys(self, username=None, include_revoked=False, *, kind="mcp"):
        """Public view of issued MCP keys; the secret is never returned."""

        store = self._load_mcp_keys()
        rows = []
        document = self._load_accounts() if username is not None else None
        for record in store["keys"].values():
            if record.get("kind") != kind:
                continue
            if username and not include_revoked and (
                    record.get("generation") != _peer_generation(document["accounts"].get(username, {}))):
                continue
            if username is not None and not self._owns_mcp_key(document, username, record):
                continue
            if not include_revoked and record.get("revoked"):
                continue
            rows.append(
                {
                    "key_id": record.get("key_id"),
                    "kind": kind,
                    "name": record.get("name", ""),
                    "sub": record.get("sub"),
                    "created_at": record.get("created_at"),
                    "expires_at": record.get("expires_at"),
                    "scope": str(record.get("scope") or "*"),
                    "revoked": bool(record.get("revoked")),
                    "revoked_at": record.get("revoked_at"),
                }
            )
        rows.sort(key=lambda row: (str(row.get("created_at") or ""), str(row.get("key_id") or "")), reverse=True)
        return rows

    # -- elevated tokens ----------------------------------------------
    @_serialize("tickets")
    def issue_elevated(self, username, purpose=None, *, deployment_sha256=None, service_instance=None,
                       created_at=None, generation=None):
        """Issue a single-use elevated token valid for at most ten minutes.

        ``purpose`` binds the token to one privileged operation. When omitted,
        the token is bound to the first purpose passed to ``consume_elevated``.
        """
        username = _clean_username(username)
        if purpose is not None:
            purpose = str(purpose).strip()
            if not purpose:
                raise AccountsError("purpose_invalid", "purpose must not be empty")
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if account.get("status") != "active":
            raise AccountsError("account_disabled", "account is disabled")
        now = self._now()
        if ((created_at is not None and account["created_at"] != created_at)
                or (generation is not None and generation != _peer_generation(account))):
            raise AccountsError("account_changed", "The account changed during confirmation")
        expires = now + timedelta(seconds=ELEVATED_SECONDS)
        approval = {}
        command = (purpose or "").partition(":")[0]
        if deployment_sha256 is not None:
            if (purpose != DEPLOY_ASSETS or not isinstance(deployment_sha256, str)
                    or not re.fullmatch("[0-9a-f]{64}", deployment_sha256)):
                raise AccountsError("purpose_invalid", "Invalid deployment request digest")
            approval["deployment_sha256"] = deployment_sha256
        if command == "host.stop":
            if not isinstance(service_instance, str) or not re.fullmatch("[a-f0-9]{32}", service_instance):
                raise AccountsError("purpose_invalid", "Missing instance identity")
            approval["service_instance"] = service_instance
        if command in _ROOT_APPROVALS:
            from .authorization import action_capability, allows_capability

            if (purpose != command or self._is_locked(account)
                    or not allows_capability(account, action_capability(command))):
                raise AccountsError("permission_denied", "This account cannot approve the root operation")
            if command in {"account.set-role", "account.transfer-owner"} and not account.get("is_owner"):
                raise AccountsError("permission_denied", "Only the owner may change administrator rights")
            approval["account_created_at"] = account["created_at"]
        if command == DEPLOY_ASSETS:
            if purpose != command or account.get("role") != "admin" or self._is_locked(account):
                raise AccountsError("permission_denied", "An active local administrator must approve deployment")
            approval["account_created_at"] = account["created_at"]
        token_id = secrets.token_hex(8)
        token = "elv." + token_id + "." + secrets.token_urlsafe(32)
        store = self._load_elevated()
        store["tokens"][token_id] = {
            **approval,
            "generation": _peer_generation(account),
            "token_id": token_id,
            "sub": username,
            "purpose": purpose,
            "sha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "created_at": _iso(now),
            "expires_at": _iso(expires),
            "used_at": None,
        }
        self._save_elevated(store)
        self._audit(
            "elevated-issue",
            account=username,
            details={"token_id": token_id, "purpose": purpose, "expires_at": _iso(expires)},
        )
        return {
            "token_id": token_id,
            "token": token,
            "expires_at": _iso(expires),
            "purpose": purpose,
        }

    @_serialize("tickets")
    def consume_elevated(self, token, purpose, *, deploy_actor=None,
                         deployment_sha256=None, root_actor=None, service_instance=None):
        """Consume an elevated token for exactly one privileged purpose."""
        if not isinstance(purpose, str) or not purpose.strip():
            raise AccountsError("purpose_invalid", "purpose must not be empty")
        purpose = purpose.strip()
        try:
            token_id, _secret = _split_credential(token, "elv")
        except AccountsError as error:
            raise AccountsError("invalid_elevated", "elevated token is not valid") from error
        store = self._load_elevated()
        record = store["tokens"].get(token_id)
        if not isinstance(record, dict):
            raise AccountsError("invalid_elevated", "elevated token is not valid")
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(str(record.get("sha256", "")), digest):
            raise AccountsError("invalid_elevated", "elevated token is not valid")
        if record.get("revoked"):
            raise AccountsError("invalid_elevated", "elevated token was revoked")
        if record.get("used_at"):
            raise AccountsError("elevated_used", "elevated token was already used")
        now = self._now()
        try:
            expires = _parse_iso(record["expires_at"])
        except (KeyError, TypeError, ValueError) as error:
            raise AccountsError("invalid_elevated", "elevated token is not valid") from error
        if now >= expires:
            raise AccountsError("elevated_expired", "elevated token has expired")
        bound = record.get("purpose")
        if bound is not None and str(bound) != purpose:
            raise AccountsError(
                "elevated_purpose_mismatch",
                "elevated token was issued for a different purpose",
                {"purpose": bound},
            )
        document = self._load_accounts()
        account = document["accounts"].get(record.get("sub"))
        if account is None or account.get("status") != "active":
            raise AccountsError("invalid_elevated", "account is not active")
        if record.get("generation") != _peer_generation(account):
            raise AccountsError("invalid_elevated", "Account credentials changed")
        if purpose in _ROOT_APPROVALS:
            from .authorization import action_capability, allows_capability

            if (bound != purpose or self._is_locked(account)
                    or (purpose == "host.stop" and (not service_instance or record.get("service_instance") != service_instance))
                    or not allows_capability(account, action_capability(purpose))
                    or record.get("account_created_at") != account.get("created_at")
                    or (root_actor is not None and (root_actor.get("username") != account["username"]
                        or root_actor.get("created_at") != account["created_at"]))):
                raise AccountsError("elevated_purpose_mismatch", "Confirm with the same authorized account")
        if purpose == DEPLOY_ASSETS:
            if (bound != purpose or not deploy_actor or account.get("role") != "admin"
                    or record.get("deployment_sha256") != deployment_sha256
                    or self._is_locked(account) or record.get("sub") != deploy_actor.get("username")
                    or record.get("account_created_at") != account.get("created_at")
                    or deploy_actor.get("created_at") != account.get("created_at")):
                raise AccountsError("elevated_purpose_mismatch", "Confirm deployment with this administrator")
        if purpose == DEPLOY_ASSETS or purpose in _ROOT_APPROVALS:
            # Concurrent CLI processes can both have read the old ticket ledger.
            group = "asset-approvals" if purpose == DEPLOY_ASSETS else "root-approvals"
            claims = self.accounts_dir / group
            _ensure_dir(claims)
            try:
                (claims / digest).touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                raise AccountsError("elevated_used", "elevated token was already used") from None
        record["used_at"] = _iso(now)
        record["used_purpose"] = purpose
        self._save_elevated(store)
        self._audit(
            "elevated-consume",
            account=account["username"],
            details={"token_id": token_id, "purpose": purpose},
        )
        return dict(self._public(account), purpose=purpose)

    def list_elevated(self, username=None):
        """Public view of issued elevated tickets."""

        store = self._load_elevated()
        rows = []
        for record in store["tokens"].values():
            if username is not None and record.get("sub") != username:
                continue
            rows.append(
                {
                    "token_id": record.get("token_id"),
                    "sub": record.get("sub"),
                    "purpose": record.get("purpose"),
                    "created_at": record.get("created_at"),
                    "expires_at": record.get("expires_at"),
                    "used_at": record.get("used_at"),
                    "revoked": bool(record.get("revoked")),
                }
            )
        rows.sort(key=lambda row: (str(row.get("created_at") or ""), str(row.get("token_id") or "")), reverse=True)
        return rows

    # -- remote sessions ---------------------------------------------------
    @property
    def remote_sessions_path(self):
        return self.data_root / "remote_sessions.json"

    def _remote_sessions_lock(self):
        from .engine.fs import FileLock

        return FileLock(self.remote_sessions_path.with_suffix(".lock"), timeout=15)

    def _read_remote_sessions(self):
        """Normalize the complete index under lock before replacing any on-disk state."""
        if self.remote_sessions_path.is_symlink():
            raise AccountsError("state_corrupt", "unexpected remote session link")
        document = _read_json(
            self.remote_sessions_path,
            {"schema": REMOTE_SESSION_SCHEMA, "sessions": {}},
            object_pairs_hook=_distinct_json_object,
        )
        if (document.keys() != {"schema", "sessions"}
                or document["schema"] != REMOTE_SESSION_SCHEMA
                or not isinstance(document["sessions"], dict)):
            raise AccountsError("state_corrupt", "invalid remote session index")
        sessions = {}
        migrated = False
        for key, record in document["sessions"].items():
            if REMOTE_SESSION_PATTERN.fullmatch(key):
                key = _remote_session_digest(key)
                migrated = True
            if not re.fullmatch("[0-9a-f]{64}", key) or key in sessions:
                raise AccountsError("state_corrupt", "invalid or duplicate remote session key")
            _validate_remote_session(record)
            sessions[key] = record
        document["sessions"] = sessions
        return document, migrated

    def _load_remote_sessions(self):
        with self._remote_sessions_lock():
            document, migrated = self._read_remote_sessions()
            if migrated:
                self._save_remote_sessions(document)
            return document

    def _save_remote_sessions(self, document):
        _write_json(self.remote_sessions_path, document)

    def peer_generation(self, username, *, initialize=False):
        """Identify this active account, not a username or a creation timestamp."""
        account = self._peer_account(username, initialize=initialize)
        return _peer_generation(account)

    @staticmethod
    def _compute_binding(username, generation, root_id):
        if not generation or not root_id:
            raise AccountsError("root_identity_unavailable", "Cannot verify this compute account")
        raw = json.dumps([root_id, username, generation], ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def compute_binding(self, username, root_id):
        return self._compute_binding(username, self.peer_generation(username), root_id)

    def _peer_account(self, username, *, initialize=False):
        username = _clean_username(username)
        document = self._load_accounts()
        account = document["accounts"].get(username)
        if account is None:
            raise AccountsError("account_unknown", "account does not exist")
        if account.get("status") != "active":
            raise AccountsError("account_disabled", "account is disabled")
        if initialize and not _peer_generation(account):
            account["peer_generation"] = secrets.token_hex(16)
            self._save_accounts(document)
        return account

    def issue_remote_session(self, username, days=None):
        """Mint a revocable session token a peer root uses against this root."""
        with self._remote_sessions_lock():
            return self._issue_remote_session(self._peer_account(username, initialize=True), days)

    def _issue_remote_session(self, account, days):
        username = account["username"]
        try:
            days = int(days if days is not None else REMOTE_SESSION_DAYS)
        except (TypeError, ValueError):
            raise AccountsError("ttl_invalid", "session lifetime must be an integer") from None
        if days < 1 or days > 30:
            raise AccountsError("ttl_invalid", "session lifetime must be between 1 and 30 days")
        now = self._now()
        expires = now + timedelta(days=days)
        token = REMOTE_SESSION_PREFIX + secrets.token_hex(32)
        store, _ = self._read_remote_sessions()
        digest = _remote_session_digest(token)
        if digest in store["sessions"]:
            raise AccountsError("state_corrupt", "duplicate remote session key")
        record = {
            "sub": username,
            "peer_generation": account["peer_generation"],
            "role": _normalise_role(account.get("role")),
            "created_at": _iso(now),
            "expires_at": _iso(expires),
            "revoked_at": None,
        }
        _validate_remote_session(record)
        store["sessions"][digest] = record
        self._save_remote_sessions(store)
        self._audit(
            "remote-session-issue",
            account=username,
            details={"expires_at": _iso(expires), "days": days},
        )
        return {"session_token": token, "account": username, "expires_at": _iso(expires)}

    def verify_remote_session(self, token):
        """Return the session record for a live rses1_ token or raise."""

        record = self._verified_remote_session(token)
        return {key: value for key, value in record.items() if key != "peer_generation"}

    def remote_compute_access(self, token, root_id):
        """Derive the destination from one live session, including the account creation identity."""
        user, generation = self.verify_remote_binding(token)
        return {"root_id": root_id, "account": user, "analysis_submission": True,
                "binding": self._compute_binding(user, generation, root_id)}

    def verify_remote_binding(self, token):
        """Return the user and generation from the same verified session, for internal use."""
        record = self._verified_remote_session(token)
        return record["sub"], record["peer_generation"]

    def _verified_remote_session(self, token):
        token = str(token or "").strip()
        if not token:
            raise AccountsError("remote_session_invalid", "no remote session token")
        digest = _remote_session_digest(token)
        store = self._load_remote_sessions()
        record = store["sessions"].get(digest)
        if not isinstance(record, dict):
            raise AccountsError("remote_session_invalid", "unknown remote session token")
        if record.get("revoked_at"):
            raise AccountsError("remote_session_revoked", "remote session was revoked")
        if _remote_session_time(record["expires_at"]) <= self._now():
            raise AccountsError("remote_session_expired", "remote session expired")
        account = self._load_accounts()["accounts"].get(str(record.get("sub")))
        if (
            not account or account.get("status") != "active" or self._is_locked(account)
            or not _peer_generation(account)
            or record.get("peer_generation") != account["peer_generation"]
        ):
            raise AccountsError("remote_session_invalid", "remote session account is gone or changed")
        return record

    def revoke_remote_session(self, token, *, expected_account=None, expected_expires_at=None):
        digest = _remote_session_digest(str(token or ""))
        with self._remote_sessions_lock():
            store, migrated = self._read_remote_sessions()
            record = store["sessions"].get(digest)
            if not record:
                raise AccountsError("remote_session_invalid", "unknown remote session token")
            if ((expected_account is not None and record["sub"] != expected_account)
                    or (expected_expires_at is not None and record["expires_at"] != expected_expires_at)):
                raise AccountsError("remote_target_changed", "The selected sign-in changed")
            if not record["revoked_at"]:
                record["revoked_at"] = _iso(self._now())
                self._save_remote_sessions(store)
                self._audit("remote-session-revoke", account=record["sub"])
            elif migrated:
                self._save_remote_sessions(store)
        return {"revoked": True}

    @_serialize("tickets")
    def revoke_elevated(self, token_id):
        """Revoke one ticket so a leaked token cannot be consumed."""

        store = self._load_elevated()
        record = store["tokens"].get(token_id)
        if not isinstance(record, dict):
            raise AccountsError("token_unknown", "elevated token does not exist")
        if not record.get("revoked") and not record.get("used_at"):
            record["revoked"] = True
            record["revoked_at"] = _iso(self._now())
            self._save_elevated(store)
            self._audit("elevated-revoke", account=record.get("sub"), details={"token_id": token_id})
        return True
