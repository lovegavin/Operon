"""User-level network settings (proxy) for outbound platform traffic.

The settings live in ``<data root>/network.json`` so they survive upgrades and are
readable through the platform API (``GET/PUT /api/v1/settings/network``).  Values are
applied to ``os.environ`` so every child process inherits the same proxy; secrets are
never logged.
"""

import json
import os
from pathlib import Path
from urllib.parse import urlparse

_KEYS = ("http_proxy", "https_proxy", "no_proxy")
_ENV = {"http_proxy": "HTTP_PROXY", "https_proxy": "HTTPS_PROXY", "no_proxy": "NO_PROXY"}


def _path(root: str) -> Path:
    return Path(root) / "network.json"


def load(root: str) -> dict:
    path = _path(root)
    if not path.is_file():
        return {key: "" for key in _KEYS}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {key: "" for key in _KEYS}
    return {key: str(raw.get(key, "")) for key in _KEYS}


def _validate(values: dict) -> dict:
    result = {}
    for key in _KEYS:
        value = str(values.get(key, "")).strip()
        if key != "no_proxy" and value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError(f"{key} must be an http(s) URL")
        result[key] = value
    return result


def save(root: str, values: dict) -> dict:
    cleaned = _validate(values)
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    apply(cleaned)
    return cleaned


def apply(values: dict | None = None, root: str | None = None) -> None:
    values = values if values is not None else load(root or ".")
    for key, env in _ENV.items():
        value = values.get(key, "")
        if value:
            os.environ[env] = value
            os.environ[env.lower()] = value
        else:
            os.environ.pop(env, None)
            os.environ.pop(env.lower(), None)
