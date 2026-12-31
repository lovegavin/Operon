"""Official package sources under docs/protocol/{operator,asset-plan}.md."""

from contextlib import contextmanager
from urllib.parse import urlsplit

from .errors import AssetError
from ..operator_runtime_asset import FILENAME, SHA256, SIZE


# Both endpoints address the same immutable bytes. Signed delivery URLs are
# transient and never go into operator files, approvals or saved plans.
_RELEASE = "https://github.com/lovegavin/OperonSI/releases/download/studio-v1.0.1/"
_API = "https://api.github.com/repos/lovegavin/OperonSI/releases/assets/"
# Resolve only the exact pinned locations in already frozen plans. Their bytes
# and IDs are immutable under docs/protocol/capsule.md.
_ENDPOINTS = ((_RELEASE, _API),) + tuple(
    (_RELEASE.replace("/OperonSI/", path), _API.replace("/OperonSI/", path))
    for path in ("/Operon/", "/OperonAI/")
)
_CDN = "release-assets.githubusercontent.com"
_ASSETS = {
    SHA256: (FILENAME, SIZE, "962920127", "b2f1b57a-14f4-4f5f-b94d-2e50f16efab3"),
    "c6ddcd90c728bc0c7a4996df9c3d4ff21242b8666c772f878db39fbe2f624fc1":
        ("m49-regions.csv", 68, "962923585", "8e54e8e9-a861-46d0-a015-2993927f9f9c"),
}


def sources(digest, size):
    item = _ASSETS.get(digest)
    if item is None or size != item[1]:
        raise ValueError("Missing reviewed official download locations for this artifact")
    return [{"kind": "https", "url": address} for address in (_RELEASE + item[0], _API + item[2])]


def check_plan(document):
    """Enforce official distribution policy at build time, never on a user's edited copy."""
    entries = document.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Official operator plans must include the runtime")
    origin = document.get("source")
    if (document.keys() - {"schema", "source", "entries", "plan_id", "created_at",
                           "platform", "manifest", "bytes_total"}
            or document.get("manifest") is not None or not isinstance(origin, dict)
            or origin.keys() != {"type", "operator"} or origin["type"] != "operator"):
        raise ValueError("Official operator plans cannot carry extra source metadata")
    for entry in entries:
        approved = sources(entry.get("sha256"), entry.get("size"))
        if (len({s["url"] for s in approved}) < 2 or entry.get("sources") != approved
                or entry.keys() - {"id", "version", "kind", "platform", "unpack", "sha256", "size", "sources"}):
            raise ValueError("Official assets require multiple approved HTTPS sources and no local paths")


def same_artifact(entry, locations):
    """The release and API paths have different basenames but identify one file."""
    record = _ASSETS.get(entry.get("sha256"))
    if record is None or entry.get("size") != record[1]:
        return False
    return any(
        locations == [{"kind": "https", "url": release + record[0]}, {"kind": "https", "url": api + record[2]}]
        for release, api in _ENDPOINTS
    )


def _official(item, url):
    asset = _ASSETS.get(item.get("sha256"))
    if asset and item.get("size") == asset[1]:
        if any(url == release + asset[0] for release, _ in _ENDPOINTS):
            return asset[3], _RELEASE + asset[0]
        if any(url == api + asset[2] for _, api in _ENDPOINTS):
            return asset[3], _API + asset[2]
    return None


def open_response(client, item, url, headers):
    """Accept only the one GitHub redirect for the exact reviewed release attachment."""
    attachment, url = _official(item, url) or (None, url)
    if attachment and url.startswith(_API):
        headers = {**headers, "Accept": "application/octet-stream"}
    request = client.build_request("GET", url, headers=headers)
    response = client.send(request, stream=True, follow_redirects=False)
    if not attachment or not response.is_redirect:
        return response
    response.close()
    target = response.headers.get("location", "")
    parts = urlsplit(target)
    if (parts.scheme != "https" or parts.netloc != _CDN or parts.fragment
            or parts.path != "/github-production-release-asset/1409071179/" + attachment):
        raise AssetError("asset_url_rejected", "Unexpected official download redirect")
    request = client.build_request("GET", target, headers=headers)
    response = client.send(request, stream=True, follow_redirects=False)
    if response.is_redirect:
        response.close()
        raise AssetError("asset_url_rejected", "Unexpected additional download redirect")
    return response


@contextmanager
def stream(client, item, url, headers):
    if _official(item, url):
        response = open_response(client, item, url, headers)
        try:
            yield response
        finally:
            response.close()
    else:
        with client.stream("GET", url, headers=headers) as response:
            yield response
