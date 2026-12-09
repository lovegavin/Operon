"""Asset download: host allowlist, staged ``.part`` files, verified digests.

Nothing here is usable until ``sha256`` and ``size`` verify; a failed download
never leaves a valid-looking entry behind (CF-5, CF-9, CF-18).
"""

from __future__ import annotations

import hashlib
import os
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Mapping

from .errors import AssetError

CHUNK = 1024 * 1024
MAX_REDIRECTS = 5
MAX_DEFAULT_BYTES = 32 * 1024**3


def _host(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AssetError("asset_url_rejected", f"asset URL must be https: {url}")
    return parsed.hostname.lower()


class Downloader:
    def __init__(
        self,
        *,
        opener: Callable[[str], Any] | None = None,
        timeout: float = 30.0,
        max_bytes: int = MAX_DEFAULT_BYTES,
    ):
        self.opener = opener or self._httpx_opener
        self.timeout = timeout
        self.max_bytes = max_bytes

    # -- transport ------------------------------------------------------
    def _httpx_opener(self, url: str):
        import httpx

        client = httpx.Client(timeout=self.timeout, follow_redirects=False)
        request = client.build_request("GET", url)
        response = client.send(request, stream=True)
        return response

    def _open(self, url: str):
        if not url.startswith("https://"):
            raise AssetError("asset_url_rejected", f"asset URL must be https: {url}")
        try:
            return self.opener(url)
        except AssetError:
            raise
        except Exception as error:  # noqa: BLE001 - transport surfaces as one code
            raise AssetError("asset_unreachable", f"{url}: {error}") from error

    # -- allowlist ------------------------------------------------------
    @staticmethod
    def allowed_hosts(manifest: Mapping[str, Any] | None) -> set[str]:
        hosts: set[str] = set()
        if manifest:
            origin = manifest.get("mirror_origin")
            if origin:
                hosts.add(_host(origin))
            for extra in manifest.get("allowed_hosts", ()):
                hosts.add(str(extra).lower())
        return hosts

    @classmethod
    def check_url(cls, url: str, manifest: Mapping[str, Any] | None) -> str:
        host = _host(url)
        allowed = cls.allowed_hosts(manifest)
        if allowed and host not in allowed:
            raise AssetError("asset_url_rejected", f"{host} is not an allowed mirror")
        return url

    # -- download -------------------------------------------------------
    def download(
        self,
        entry: Mapping[str, Any],
        destination: str | os.PathLike[str],
        *,
        manifest: Mapping[str, Any] | None = None,
        url: str | None = None,
    ) -> Path:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        expected = int(entry.get("size", 0))
        if expected > self.max_bytes:
            raise AssetError("asset_quota_exceeded", f"{entry.get('id')} exceeds the download cap")

        candidates = [url] if url else [item["url"] for item in entry.get("urls", ())]
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                self.check_url(candidate, manifest)
                self._fetch_one(candidate, part, expected)
                digest = _sha256_file(part)
                if digest != entry.get("sha256"):
                    raise AssetError(
                        "asset_signature_invalid",
                        f"{entry.get('id')}: digest {digest} does not match the manifest",
                    )
                os.replace(part, target)
                return target
            except AssetError as error:
                last_error = error
                _unlink(part)
                continue
        raise last_error or AssetError("asset_unreachable", f"{entry.get('id')} has no usable URL")

    def _fetch_one(self, url: str, part: Path, expected: int) -> None:
        response = self._open(url)
        status = getattr(response, "status_code", None)
        if status is not None and status in (301, 302, 303, 307, 308):
            location = response.headers.get("location")
            response.close()
            raise AssetError("asset_url_rejected", f"redirect not followed: {url} -> {location}")
        if status is not None and status != 200:
            response.close()
            raise AssetError("asset_unreachable", f"HTTP {status} for {url}")
        written = 0
        try:
            with part.open("wb") as handle:
                while True:
                    chunk = response.read(CHUNK) if hasattr(response, "read") else next(response, b"")
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > expected or written > self.max_bytes:
                        raise AssetError(
                            "asset_quota_exceeded",
                            f"payload exceeds the declared size ({expected} bytes)",
                        )
                    handle.write(chunk)
            if written != expected:
                raise AssetError(
                    "asset_signature_invalid",
                    f"payload is {written} bytes but the manifest declares {expected}",
                )
        except OSError as error:
            raise _os_error(error) from error
        finally:
            if hasattr(response, "close"):
                response.close()


def _os_error(error: OSError) -> AssetError:
    if getattr(error, "errno", None) in (28, 122):
        return AssetError("asset_quota_exceeded", "disk full while downloading; free space and retry")
    return AssetError("asset_unreachable", str(error))


def _unlink(path: Path) -> None:
    for item in (path, path.with_name(path.name + ".part")):
        try:
            item.unlink()
        except FileNotFoundError:
            pass


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()
