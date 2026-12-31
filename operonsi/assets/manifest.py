"""Signed artifact selections under docs/protocol/asset-library.md."""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

from .canonical import canonical_bytes
from .errors import AssetError

SCHEMA_ID = "asset-manifest"
KINDS = {"dependency-set", "resource"}
PLATFORMS = {"win-x64", "linux-x64", "darwin-arm64", "any"}
UNPACK = {"zip", "tar.gz", "none"}
MAX_VALIDITY = timedelta(days=30)
HEX = set("0123456789abcdef")


def _fail(message: str, code: str = "asset_schema_invalid") -> AssetError:
    return AssetError(code, message)


_RUNTIME_FIELDS = frozenset({
    "interpreter", "interpreter_version", "required_interpreter", "environment_lock",
    "environment_lock_sha256", "slot", "slots", "required_slot", "required_slots", "slot_version",
    "environment", "environments", "python", "python_version", "python_runtime", "requirements", "environment_cache",
})


def has_historical_placement(entries):
    return any(isinstance(entry, Mapping) and "placement" in entry for entry in entries)


def acquisition_entries(entries):
    """Check the fixed historical value, then discard it without changing signed input."""
    if not has_historical_placement(entries):
        return entries
    current = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise _fail("Expected an asset entry")
        digest = _require_hex(entry.get("sha256"), "entry.sha256")
        if entry.get("placement") != "assets/blobs/" + digest:
            raise _fail("Invalid historical asset location", "asset_plan_invalid")
        current.append({key: value for key, value in entry.items() if key != "placement"})
    return current


def check_artifact_fields(document: Mapping[str, Any]) -> None:
    """Apply docs/protocol/asset-plan.md before normalizing input or acquiring bytes."""
    if "placement" in document:
        raise _fail("The asset library chooses storage locations")
    if {"protocol", "protocol_version", "schema_version"}.intersection(document):
        raise _fail("Assets cannot select a protocol")
    if (_RUNTIME_FIELDS.intersection(document) or document.get("kind") == "interpreter"
            or document.get("type") == "lock"):
        raise _fail("Asset plans cannot select an interpreter or configure an environment")
    source = document.get("source")
    for key in ("entries", "unresolved", "sources", "urls", "requires", "links"):
        items = document.get(key)
        if isinstance(items, (list, tuple)):
            if (key == "entries" and document.get("schema") in ("asset-plan", "asset-plan/1")
                    and isinstance(source, Mapping) and "files" in source):
                items = acquisition_entries(items)
            for item in items:
                if isinstance(item, Mapping):
                    check_artifact_fields(item)
    for key in ("source", "manifest", "origin"):
        item = document.get(key)
        if isinstance(item, Mapping):
            check_artifact_fields(item)


def _require_hex(value: Any, field: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(ch not in HEX for ch in value):
        raise _fail(f"{field} must be 64 lowercase hex characters")
    return value


def strict_loads(text: str | bytes) -> Any:
    """Parse JSON rejecting duplicate object keys."""

    if isinstance(text, bytes):
        text = text.decode("utf-8")

    def hook(pairs):
        seen: set[str] = set()
        out = {}
        for key, value in pairs:
            if key in seen:
                raise _fail(f"duplicate key {key!r}", "manifest_duplicate_key")
            seen.add(key)
            out[key] = value
        return out

    try:
        return json.loads(text, object_pairs_hook=hook)
    except AssetError:
        raise
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise _fail(f"invalid JSON: {exc}") from exc


@dataclass(frozen=True)
class Keyring:
    """Ed25519 public keys plus the current revocation set."""

    keys: Mapping[str, bytes]
    revoked: frozenset[str] = frozenset()

    def public_key(self, key_id: str) -> bytes:
        raw = self.keys.get(key_id)
        if raw is None or key_id in self.revoked:
            raise _fail(f"unknown or revoked key {key_id!r}", "manifest_key_unknown")
        return raw


def load_keyring(value: str | bytes | Mapping[str, Any]) -> Keyring:
    if isinstance(value, (str, bytes)):
        value = strict_loads(value)
    if not isinstance(value, Mapping):
        raise _fail("keyring must be an object")
    revoked = frozenset(value.get("revoked", ()))
    raw_keys = value.get("keys", value)
    if not isinstance(raw_keys, Mapping) or not raw_keys:
        raise _fail("keyring has no keys")
    keys: dict[str, bytes] = {}
    for key_id, encoded in raw_keys.items():
        if not isinstance(encoded, str):
            raise _fail(f"key {key_id!r} must be base64 text")
        try:
            keys[key_id] = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise _fail(f"key {key_id!r} is not valid base64") from exc
    return Keyring(keys=keys, revoked=revoked)


def _parse_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise _fail(f"{field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _fail(f"{field} is not ISO-8601: {value!r}") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _validate_entry(entry: Any) -> None:
    if not isinstance(entry, Mapping):
        raise _fail("entry must be an object")
    for field in ("id", "version", "kind", "platform", "sha256", "unpack"):
        if field not in entry:
            raise _fail(f"entry missing {field!r}")
    check_artifact_fields(entry)
    if not isinstance(entry["kind"], str) or entry["kind"] not in KINDS:
        raise _fail(f"unknown kind {entry['kind']!r}")
    if entry["platform"] not in PLATFORMS:
        raise _fail(f"unknown platform {entry['platform']!r}")
    if entry["unpack"] not in UNPACK:
        raise _fail(f"unknown unpack {entry['unpack']!r}")
    _require_hex(entry["sha256"], "entry.sha256")
    if not isinstance(entry.get("size"), int) or entry["size"] < 0:
        raise _fail("entry.size must be a non-negative integer")
    urls = entry.get("urls", ())
    if not isinstance(urls, (list, tuple)):
        raise _fail("entry.urls must be a list")
    for url in urls:
        if not isinstance(url, Mapping) or "url" not in url:
            raise _fail("each url must be an object with 'url'")
        if not str(url["url"]).startswith("https://"):
            raise _fail("asset URLs must use https")
        _require_hex(url.get("sha256"), "url.sha256")
        if not isinstance(url.get("size"), int):
            raise _fail("url.size must be an integer")
    _validate_links(entry)


def _validate_links(entry: Mapping[str, Any]) -> None:
    """Declared links: resource-only, store-relative, sha-pinned (ASSET §3)."""
    links = entry.get("links")
    if not links:
        return
    if entry.get("kind") != "resource":
        raise _fail("only resource entries may declare links")
    if not isinstance(links, (list, tuple)):
        raise _fail("entry.links must be a list")
    for link in links:
        if not isinstance(link, Mapping):
            raise _fail("each link must be an object")
        path = link.get("path")
        if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
            raise _fail(f"link path {path!r} is not a safe relative path")
        mode = link.get("mode", "copy")
        if mode not in ("copy", "symlink"):
            raise _fail(f"link mode {mode!r} is invalid")
        _require_hex(link.get("target_sha256"), "link.target_sha256")


def _validate_document(document: Mapping[str, Any], now: datetime, floor_seq: int) -> None:
    check_artifact_fields(document)
    if document.get("schema") != SCHEMA_ID:
        raise _fail(f"schema must be {SCHEMA_ID}")
    if not isinstance(document.get("seq"), int) or document["seq"] < 0:
        raise _fail("seq must be a non-negative integer")
    if document["seq"] < floor_seq:
        raise _fail(f"manifest seq {document['seq']} is below floor {floor_seq}", "manifest_stale")
    if document["seq"] == floor_seq:
        raise _fail(
            f"manifest seq {document['seq']} was already accepted (floor {floor_seq})",
            "manifest_replay",
        )
    issued = _parse_time(document.get("issued_at"), "issued_at")
    expires = _parse_time(document.get("expires_at"), "expires_at")
    if expires <= issued:
        raise _fail("expires_at must be after issued_at")
    if expires - issued > MAX_VALIDITY:
        raise _fail("manifest validity exceeds 30 days")
    if now > expires:
        raise _fail("manifest expired", "manifest_expired")
    entries = document.get("entries")
    if not isinstance(entries, list) or not entries:
        raise _fail("entries must be a non-empty list")
    seen: set[tuple[str, str, str]] = set()
    for entry in entries:
        _validate_entry(entry)
        key = (entry["id"], entry["platform"], entry["version"])
        if key in seen:
            raise _fail(f"duplicate entry {key!r}")
        seen.add(key)
        for required in entry.get("requires", ()):
            if not isinstance(required, str):
                raise _fail("requires must contain asset ids")


def verify_manifest(
    document: Mapping[str, Any],
    signature: str | bytes | None = None,
    keyring: Keyring | None = None,
    floor_seq: int = 0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify one signed manifest envelope and return a validated copy."""

    if not isinstance(document, Mapping):
        raise _fail("manifest must be an object")
    unsigned = {k: v for k, v in document.items() if k != "signature"}
    signature = signature if signature is not None else document.get("signature")
    if not isinstance(signature, (str, bytes)) or not signature:
        raise _fail("manifest carries no signature")
    key_id = unsigned.get("key_id")
    if not isinstance(key_id, str):
        raise _fail("manifest has no key_id")
    if keyring is None:
        raise _fail("a keyring is required to verify a manifest")
    public = keyring.public_key(key_id)
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:  # pragma: no cover - dependency is declared in M1
        raise _fail("Ed25519 verification requires the 'cryptography' package") from exc
    if isinstance(signature, str):
        try:
            signature = base64.b64decode(signature, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise _fail("signature is not valid base64", "manifest_signature_invalid") from exc
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, canonical_bytes(unsigned))
    except Exception as exc:  # InvalidSignature and malformed keys both mean "do not trust"
        raise _fail("manifest signature does not verify", "manifest_signature_invalid") from exc
    _validate_document(unsigned, now or datetime.now(timezone.utc), floor_seq)
    return unsigned


@dataclass(frozen=True)
class AssetManifest:
    """A verified manifest; entries are indexed by (id, platform)."""

    document: Mapping[str, Any]

    @property
    def seq(self) -> int:
        return int(self.document["seq"])

    @property
    def entries(self) -> tuple[Mapping[str, Any], ...]:
        return tuple(self.document["entries"])

    def find(self, asset_id: str, platform: str = "any") -> Mapping[str, Any]:
        return select_entry(self.document, asset_id, platform)


def load_manifest(
    text: str | bytes,
    keyring: Keyring,
    floor_seq: int = 0,
    now: datetime | None = None,
) -> AssetManifest:
    document = strict_loads(text)
    verified = verify_manifest(document, keyring=keyring, floor_seq=floor_seq, now=now)
    return AssetManifest(verified)


def select_entry(manifest: AssetManifest | Mapping[str, Any], asset_id: str, platform: str = "any") -> Mapping[str, Any]:
    if isinstance(manifest, AssetManifest):
        document = manifest.document
    else:
        document = manifest
    entries = document.get("entries", ())
    matches = [e for e in entries if e.get("id") == asset_id]
    if not matches:
        raise _fail(f"asset {asset_id!r} is not in the manifest", "asset_entry_unknown")
    for wanted in (platform, "any"):
        for entry in matches:
            if entry.get("platform") == wanted:
                check_artifact_fields(entry)
                if not isinstance(entry.get("kind"), str) or entry.get("kind") not in KINDS:
                    raise _fail("Unsupported asset kind or interpreter selection")
                return entry
    raise _fail(f"asset {asset_id!r} has no {platform} build", "unsupported_platform")


def resolve_requires(
    manifest: AssetManifest | Mapping[str, Any],
    asset_id: str,
    platform: str = "any",
) -> list[Mapping[str, Any]]:
    """Return ``asset_id`` and its transitive ``requires``, parents last."""

    document = manifest.document if isinstance(manifest, AssetManifest) else manifest
    ordered: list[Mapping[str, Any]] = []
    seen: set[str] = set()

    def visit(current: str) -> None:
        if current in seen:
            return
        seen.add(current)
        entry = select_entry(document, current, platform)
        for required in entry.get("requires", ()):
            visit(required)
        ordered.append(entry)

    visit(asset_id)
    return ordered


# ---------------------------------------------------------------------------
# Keyring ceremony (design §10, M1 gate): generate and publish a key, sign a
# manifest, rotate; ``floor_seq`` and revocation are verification rules, not
# signing rules. Keep the private key out of the repository.
# ---------------------------------------------------------------------------
def generate_keypair():
    """Return ``(private_key, raw_public_bytes)`` for an Ed25519 asset key."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    return private, private.public_key().public_bytes_raw()


def sign_manifest(document: Mapping[str, Any], private_key, key_id: str) -> dict[str, Any]:
    """Sign a manifest document with the JCS canonical bytes."""
    unsigned = {key: value for key, value in document.items() if key != "signature"}
    unsigned["key_id"] = key_id
    signed = dict(unsigned)
    signed["signature"] = base64.b64encode(private_key.sign(canonical_bytes(unsigned))).decode("ascii")
    return signed


def keyring_document(keys: Mapping[str, bytes], revoked: Iterable[str] = ()) -> dict[str, Any]:
    """Build the published keyring JSON (base64 raw Ed25519 public keys)."""
    return {
        "schema": "keyring/1",
        "keys": {key: base64.b64encode(value).decode("ascii") for key, value in keys.items()},
        "revoked": sorted(revoked),
    }
