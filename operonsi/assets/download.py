"""Asset download: host allowlist, redirects, resumable ``.part`` files, digests.

Nothing here is usable until ``sha256`` and ``size`` verify; a failed download
never leaves a valid-looking entry behind (CF-5, CF-9, CF-18).  A partial
transfer is kept as ``<target>.part`` so a later call resumes with an HTTP
``Range`` request instead of restarting from zero.
"""

from __future__ import annotations

import hashlib
import os
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Mapping

from .errors import AssetError
from .manifest import check_artifact_fields
from .sources import declared_size

CHUNK = 1024 * 1024
MAX_REDIRECTS = 5
MAX_DEFAULT_BYTES = 32 * 1024**3
REDIRECT_STATUSES = (301, 302, 303, 307, 308)


def _host(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AssetError("asset_url_rejected", f"asset URL must be https: {url}")
    return parsed.hostname.lower()


class Downloader:
    def __init__(
        self,
        *,
        opener: Callable[..., Any] | None = None,
        timeout: float = 30.0,
        max_bytes: int = MAX_DEFAULT_BYTES,
        retries: int = 2,
    ):
        self.opener = opener or self._httpx_opener
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.retries = max(0, int(retries))
        # Digest of the most recent successful download (see download()).
        self.last_digest = ""

    # -- transport ------------------------------------------------------
    def _httpx_opener(self, url: str, headers: Mapping[str, str] | None = None):
        import httpx

        # Allow pointing downloads at a private CA bundle (trial deployments,
        # mirrored registries behind an internal CA).
        ca_bundle = os.environ.get("OPERONSI_ASSET_CA_BUNDLE") or True
        try:
            client = httpx.Client(timeout=self.timeout, follow_redirects=False,
                                  verify=ca_bundle)
            request = client.build_request("GET", url, headers=dict(headers or {}))
            return client.send(request, stream=True)
        except Exception as error:  # noqa: BLE001 - env proxy quirk fallback
            # A malformed proxy variable (e.g. NO_PROXY="[::1]") makes httpx
            # reject URLs with "Invalid port"; direct https still works.
            if "Invalid port" not in str(error):
                raise
            client = httpx.Client(timeout=self.timeout, follow_redirects=False,
                                  verify=ca_bundle, trust_env=False)
            request = client.build_request("GET", url, headers=dict(headers or {}))
            return client.send(request, stream=True)

    def _call(self, url: str, headers: Mapping[str, str] | None = None):
        try:
            return self.opener(url, headers=headers)
        except TypeError:
            # Test doubles and older openers only accept the URL.
            return self.opener(url)

    def _request(self, url: str, headers: Mapping[str, str] | None = None):
        if not url.startswith("https://"):
            raise AssetError("asset_url_rejected", f"asset URL must be https: {url}")
        try:
            return self._call(url, headers)
        except AssetError:
            raise
        except Exception as error:  # noqa: BLE001 - transport surfaces as one code
            raise AssetError("asset_unreachable", f"{url}: {error}") from error

    def _follow(self, url: str, headers: Mapping[str, str] | None = None):
        """Open *url*, following only HTTPS redirects.  Returns (response, url)."""
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            response = self._request(current, headers)
            status = getattr(response, "status_code", None)
            if status in REDIRECT_STATUSES:
                location = (getattr(response, "headers", {}) or {}).get("location")
                response.close()
                if not location:
                    raise AssetError("asset_unreachable", f"redirect without location: {current}")
                target = urllib.parse.urljoin(current, str(location))
                if not target.startswith("https://"):
                    raise AssetError("asset_url_rejected", f"redirect to non-https: {target}")
                current = target
                continue
            return response, current
        raise AssetError("asset_unreachable", f"too many redirects for {url}")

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

    # -- probe ----------------------------------------------------------
    def probe(self, url: str, manifest: Mapping[str, Any] | None = None) -> dict:
        """Check that *url* is reachable and downloadable without fetching it."""
        self.check_url(url, manifest)
        response = None
        final = url
        method = "HEAD"
        try:
            try:
                response, final = self._follow(url)
                status = getattr(response, "status_code", 0)
                if status >= 400 or status in (0, None):
                    response.close()
                    response = None
            except AssetError:
                response = None
            if response is None:
                method = "GET range"
                response, final = self._follow(url, {"Range": "bytes=0-0"})
                status = getattr(response, "status_code", 0)
                try:
                    if hasattr(response, "iter_bytes"):
                        next(response.iter_bytes(1), b"")
                    elif hasattr(response, "read"):
                        response.read(1)
                except Exception:  # noqa: BLE001 - body read is best effort
                    pass
            headers = getattr(response, "headers", {}) or {}
            length = headers.get("content-length")
            return {
                "url": url,
                "final_url": final,
                "reachable": bool(status and status < 400),
                "status": status,
                "content_length": int(length) if str(length or "").isdigit() else None,
                "accept_ranges": str(headers.get("accept-ranges") or ""),
                "method": method,
            }
        finally:
            if response is not None and hasattr(response, "close"):
                response.close()

    # -- download -------------------------------------------------------
    def download(
        self,
        entry: Mapping[str, Any],
        destination: str | os.PathLike[str],
        *,
        manifest: Mapping[str, Any] | None = None,
        url: str | None = None,
        resume: bool = True,
        unverified: bool = False,
    ) -> Path:
        check_artifact_fields(entry)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        expected = declared_size(entry)
        if expected is not None and expected > self.max_bytes:
            raise AssetError("asset_quota_exceeded", f"{entry.get('id')} exceeds the download cap")

        candidates = [url] if url else [item["url"] for item in entry.get("urls", ())]
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                self.check_url(candidate, manifest)
            except AssetError as error:
                last_error = error
                continue
            for attempt in range(self.retries + 1):
                try:
                    self._fetch_with_resume(candidate, part, expected, resume=resume)
                    digest = _sha256_file(part)
                    expected_digest = entry.get("sha256")
                    if expected_digest:
                        if digest != expected_digest:
                            raise AssetError(
                                "asset_signature_invalid",
                                f"{entry.get('id')}: digest {digest} does not match the manifest",
                            )
                    elif not unverified:
                        raise AssetError(
                            "asset_unverifiable",
                            f"{entry.get('id')}: the plan declares no sha256 for this source",
                        )
                    self.last_digest = digest
                    os.replace(part, target)
                    return target
                except AssetError as error:
                    last_error = error
                    if error.code in {"asset_signature_invalid", "asset_quota_exceeded"}:
                        _unlink(part)
                        break
                    if attempt >= self.retries:
                        break
        raise last_error or AssetError("asset_unreachable", f"{entry.get('id')} has no usable URL")

    def _fetch_with_resume(self, url: str, part: Path, expected: int | None,
                           *, resume: bool) -> None:
        import httpx

        existing = part.stat().st_size if resume and part.exists() else 0
        if existing and existing == expected:
            # A complete-but-unverified part is re-hashed by the caller.
            return
        if expected is not None and existing > expected:
            _unlink(part)
            existing = 0
        headers = {"Range": f"bytes={existing}-"} if existing else None
        response, _final = self._follow(url, headers)
        status = getattr(response, "status_code", None)
        if status is not None and status >= 400:
            response.close()
            raise AssetError("asset_unreachable", f"HTTP {status} for {url}")
        if status == 206 and existing:
            content_range = str((getattr(response, "headers", {}) or {}).get("content-range") or "")
            if content_range:
                start = content_range.split("/")[0].split(" ")[-1].split("-")[0]
                if not start.isdigit() or int(start) != existing:
                    response.close()
                    _unlink(part)
                    raise AssetError("asset_unreachable", f"server resumed at the wrong offset: {content_range}")
            mode = "ab"
        else:
            existing = 0
            mode = "wb"
        written = existing
        try:
            stream = response.iter_bytes(CHUNK) if hasattr(response, "iter_bytes") else None
            with part.open(mode) as handle:
                while True:
                    if stream is not None:
                        chunk = next(stream, b"")
                    else:
                        chunk = response.read(CHUNK) if hasattr(response, "read") else next(response, b"")
                    if not chunk:
                        break
                    written += len(chunk)
                    too_large = written > self.max_bytes or (
                        expected is not None and written > expected)
                    if too_large:
                        raise AssetError(
                            "asset_quota_exceeded",
                            f"payload exceeds the declared size ({expected if expected is not None else self.max_bytes} bytes)",
                        )
                    handle.write(chunk)
            if expected is not None and written != expected:
                raise AssetError(
                    "asset_signature_invalid",
                    f"payload is {written} bytes but the manifest declares {expected}",
                )
        except httpx.HTTPError as error:
            # Let the caller try the next approved mirror after a stream interruption.
            raise AssetError("asset_unreachable", type(error).__name__) from error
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
