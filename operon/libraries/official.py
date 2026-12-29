"""Read the official distribution tree for docs/protocol/operator-library.md."""

from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import httpx

from ..github_release import DEFAULT_REPOSITORY
from .manifest import LibraryError

TAG = "operator-libraries"
RELEASES = f"https://github.com/{DEFAULT_REPOSITORY}/releases"
PAGE = f"{RELEASES}/tag/{TAG}"
API = f"https://api.github.com/repos/{DEFAULT_REPOSITORY}/releases/tags/{TAG}"
DOWNLOAD = f"{RELEASES}/download/{TAG}/"
MARKER = re.compile(r"^<!-- operon-set:([a-f0-9]{64}) -->$", re.MULTILINE)
WHEEL = re.compile(r"(?:operon_library-([a-z][a-z0-9-]{0,63})|operon_table_library)"
                   r"-([0-9]+\.[0-9]+\.[0-9]+)-py3-none-any\.whl")
MAX_TREE = 8 * 1024 * 1024
MAX_WHEEL = 64 * 1024 * 1024


# Markdown references are deliberately separate from installable files.
LOG_MARKER = re.compile(r"^<!-- operon-logs:([a-f0-9]{64}) (\{[^\n]*\}) -->$", re.MULTILINE)
LOG_BASES = {"CHANGELOG", "release", "form-info"}


def log_name(key, digest):
    if (key not in LOG_BASES and not re.fullmatch(r"CHANGELOG-[A-Za-z0-9_-]{1,80}", key)
            or not re.fullmatch("[a-f0-9]{64}", digest)):
        raise ValueError("Invalid log file")
    return f"{key}-{digest[:16]}.md"


def log_index(body, pins, assets):
    rows = LOG_MARKER.findall(body)
    if (body.count("<!-- operon-logs:") != len(rows)
            or rows and [pin for pin, _ in rows] != pins):
        raise ValueError("Incomplete release log index")
    result = {}
    for pin, raw in rows:
        hashes = json.loads(raw)
        if not isinstance(hashes, dict) or not LOG_BASES <= hashes.keys():
            raise ValueError("Incomplete release logs")
        for key, digest in hashes.items():
            name = log_name(key, digest)
            item = assets.get(name)
            if (not item or item["state"] != "uploaded" or item["digest"] != "sha256:" + digest
                    or item["browser_download_url"] != DOWNLOAD + name):
                raise ValueError("Incomplete or altered release log")
        result[pin] = hashes
    return result


def attach_logs(tree, index):
    """Map verified release notes to their folders, never to a package selection."""
    if not index:
        return
    by_id = {}
    for row in tree["history"]:
        batch = index[row["manifest"]]
        row["logs"] = {k: DOWNLOAD + log_name(k, batch[k]) for k in sorted(LOG_BASES)}
        for key, digest in batch.items():
            if key not in LOG_BASES:
                by_id.setdefault(key.removeprefix("CHANGELOG-"), DOWNLOAD + log_name(key, digest))
    for group in tree["groups"]:
        for library in group["libraries"]:
            library["changelog"] = by_id.pop(library["id"])
    if by_id:
        raise ValueError("Unexpected library log")


def tree_name(pin):
    return f"tree-{pin[:16]}.json"


def identity(filename):
    match = WHEEL.fullmatch(filename)
    if not match:
        raise ValueError("Unexpected official package filename")
    return match[1] or "tables", match[2]


def _get(url, limit):
    """No account tokens, forwarded cookies or redirects outside this repository's release assets."""
    headers = {"User-Agent": "Operon-Studio", "Accept-Encoding": "identity", "Cache-Control": "no-cache"}
    try:
        with httpx.Client(timeout=45, headers=headers, follow_redirects=False) as client:
            for attempt in range(2):
                with client.stream("GET", url) as response:
                    if response.is_redirect and not attempt and url.startswith(DOWNLOAD):
                        url = response.headers["location"]
                        parts = urlsplit(url)
                        if (parts.scheme != "https" or parts.netloc != "release-assets.githubusercontent.com"
                                or not re.fullmatch(r"/github-production-release-asset/1409071179/[a-f0-9-]+",
                                                    parts.path) or parts.fragment):
                            raise ValueError("Unexpected release attachment redirect")
                        continue
                    response.raise_for_status()
                    data = bytearray()
                    for block in response.iter_bytes(65536):
                        if len(data) + len(block) > limit:
                            raise ValueError("Official file exceeds its size limit")
                        data.extend(block)
                    return bytes(data)
    except httpx.HTTPError:
        raise LibraryError("library_offline", "Unable to retrieve the official release. Retry later.") from None


def _checked(name, size, digest):
    raw = _get(DOWNLOAD + name, size)
    if len(raw) != size or sha256(raw).hexdigest() != digest:
        raise LibraryError("library_digest_mismatch", "Official download failed verification")
    return raw


def _parse(release):
    if (release["tag_name"] != TAG or release["draft"] is not False or release["prerelease"] is not False
            or release["html_url"] != PAGE):
        raise ValueError("Unexpected library release")
    pins = MARKER.findall(release["body"].replace("\r\n", "\n"))
    if not pins or len(pins) != len(set(pins)):
        raise ValueError("Missing or ambiguous library release")
    assets = {item["name"]: item for item in release["assets"]}
    if len(assets) != len(release["assets"]):
        raise ValueError("Ambiguous release attachment")

    def attachment(name, limit):
        item = assets[name]
        size = item["size"]
        if (item["state"] != "uploaded" or type(size) is not int or not 0 < size <= limit
                or not re.fullmatch("sha256:[a-f0-9]{64}", item["digest"])
                or item["browser_download_url"] != DOWNLOAD + name):
            raise ValueError("Invalid release attachment")
        return size, item["digest"][7:]

    for pin in pins:
        for base, ext in (("tree", "json"), ("form-info", "json"), ("inventory", "json"), ("SHA256SUMS", "txt")):
            attachment(f"{base}-{pin[:16]}.{ext}", MAX_TREE)
    name = tree_name(pins[0])
    tree = json.loads(_checked(name, *attachment(name, MAX_TREE)))
    if tree["manifest_sha256"] != pins[0] or [h["manifest"] for h in tree["history"]] != pins:
        raise ValueError("Incorrect file tree")
    def text_pair(label):
        if not all(isinstance(label[lang], str) and label[lang].strip() for lang in ("en", "zh")):
            raise ValueError("Missing file tree label")

    for event in tree["history"] + tree["archive_history"]:
        event.pop("logs", None)
        text_pair(event["change"])
        if not isinstance(event["added"], list) or not all(isinstance(s, str) for s in event["added"]):
            raise ValueError("Invalid update history")
    seen, packages = set(), set()
    for group in tree["groups"]:
        text_pair(group["title"])
        for library in group["libraries"]:
            library.pop("changelog", None)
            text_pair(library["title"])
            for version in library["versions"]:
                text_pair(version["change"])
                key = library["id"], version["version"]
                if key in seen or not version["files"]:
                    raise ValueError("Duplicate library version or missing files")
                seen.add(key)
                for item in version["files"]:
                    tag, filename = item["tag"], item["name"]
                    if (not all(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._+-]*", s) for s in (tag, filename, *key))
                            or not re.fullmatch("[a-f0-9]{64}", item["sha256"])
                            or type(item["size"]) is not int or item["size"] <= 0):
                        raise ValueError("Invalid release link")
                    item["url"] = f"{RELEASES}/download/{tag}/{filename}"
                    item.pop("install", None)
                    if tag != TAG:
                        continue
                    if (identity(filename) != key or filename in packages or item["preview"] is not False
                            or attachment(filename, MAX_WHEEL) != (item["size"], item["sha256"])):
                        raise ValueError("Library identity or digest differs from release")
                    packages.add(filename)
                    item["install"] = item["url"] + "#sha256=" + item["sha256"]
    if not packages or packages != {k for k in assets if k.endswith(".whl")}:
        raise ValueError("Incomplete official library tree")
    # Only verified documentation links are displayed. Documents are not install prerequisites.
    body = release["body"].replace("\r\n", "\n")
    try:
        attach_logs(tree, log_index(body, pins, assets))
    except (KeyError, TypeError, ValueError, RecursionError):
        for row in tree["history"]:
            row.pop("logs", None)
        for group in tree["groups"]:
            for library in group["libraries"]:
                library.pop("changelog", None)
    return tree


def catalog():
    try:
        return _parse(json.loads(_get(API, MAX_TREE)))
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        raise LibraryError("library_catalog_invalid", "Cannot verify the official release tree") from None


def install(root, selection):
    """Resolve a pinned tree leaf again after approval. The caller cannot choose a network destination."""
    from .installer import install_library

    if (not isinstance(selection, str) or not selection.startswith(DOWNLOAD)
            or not re.fullmatch(WHEEL.pattern + r"#sha256=[0-9a-f]{64}", selection[len(DOWNLOAD):])):
        raise LibraryError("library_selection_invalid", "Select a pinned official file")
    entries = (item for group in catalog()["groups"] for library in group["libraries"]
               for version in library["versions"] for item in version["files"])
    item = next((f for f in entries if f.get("install") == selection), None)
    if item is None:
        raise LibraryError("library_selection_invalid", "Select a verified file from the official tree")
    with TemporaryDirectory(prefix="operon-library-") as tmp:
        file = Path(tmp) / item["name"]
        try:
            file.write_bytes(_checked(file.name, item["size"], item["sha256"]))
        except (ValueError, KeyError):
            raise LibraryError("library_download_invalid", "Invalid release attachment") from None
        return install_library(root, file, expected_sha256=item["sha256"])
