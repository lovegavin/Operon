"""Gateway downloads, with separate verified data for docs/protocol/asset-library.md."""

import hashlib
from html import escape
import os
from pathlib import Path
import re
import stat
from typing import Any

from operon.analysis_files import _open, _regular
from operon.bytecode import io_path

_DOWNLOAD_NAME = re.compile(
    r"operon-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-(?:(?P<portable>portable)-|(?P<build>[0-9]+)-)?"
    r"(?P<package>(?P<platform>windows|linux|macos)(?:-[a-z0-9_]+)*\.(?:zip|tgz|exe|tar\.gz))",
    re.ASCII | re.IGNORECASE,
)
_DOWNLOAD_WHEEL = re.compile(
    r"operon_(?P<wheel>table_library|studio)-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-py3-none-any\.whl"
)

# Only this public data file may be served. The server need not have the
# operator installed. Tests compare these pins with its approved declaration.
REGION_FILE = "m49-regions.csv"
REGION_SIZE = 68
REGION_DIGEST = "c6ddcd90c728bc0c7a4996df9c3d4ff21242b8666c772f878db39fbe2f624fc1"


def region_file(directory: Path) -> bytes | None:
    """Return the checked bytes so the response never has to reopen the path."""
    path = io_path(directory / REGION_FILE)
    try:
        before = path.lstat()
        if not _regular(before) or before.st_size != REGION_SIZE:
            return None
        with os.fdopen(_open(path, None, folder=False), "rb") as handle:
            info = os.fstat(handle.fileno())
            if not _regular(info) or not os.path.samestat(before, info):
                return None
            content = handle.read(REGION_SIZE + 1)
            if len(content) != REGION_SIZE or hashlib.sha256(content).hexdigest() != REGION_DIGEST:
                return None
            current = path.lstat()
            if not _regular(current) or not os.path.samestat(info, current):
                return None
            return content
    except OSError:
        return None


def package(path: Path):
    if len(path.name) > 128:
        return None
    match = _DOWNLOAD_NAME.fullmatch(path.name) or _DOWNLOAD_WHEEL.fullmatch(path.name)
    if not match:
        return None
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return None
    fields = match.groupdict()
    version = tuple(int(n) for n in fields["version"].split("."))
    platform = fields.get("platform", "any").lower()
    family = fields.get("wheel") or fields["package"].lower()
    return version, int(fields.get("build") or 0), platform, family, bool(fields.get("portable"))


def index(directory: Path) -> list[dict[str, Any]]:
    packages = [(path, meta) for path in sorted(directory.iterdir()) if (meta := package(path))]
    latest_version = {}
    latest_build = {}
    for _, (version, build, _platform, family, portable) in packages:
        # Each CPU, installer format and independent wheel can ship at its own pace.
        latest_version[family] = max(latest_version.get(family, ()), version)
        key = family, version, portable
        latest_build[key] = max(latest_build.get(key, 0), build)
    rows = []
    for path, (version, build, platform, family, portable) in packages:
        if version != latest_version[family] or build != latest_build[family, version, portable]:
            continue
        try:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                size = os.fstat(stream.fileno()).st_size
        except FileNotFoundError:
            continue
        rows.append({"name": path.name, "platform": platform, "sha256": digest,
                     "bytes": size, "build": build})
    if region_file(directory) is not None:
        rows.append({"name": REGION_FILE, "platform": "any", "sha256": REGION_DIGEST,
                     "bytes": REGION_SIZE, "build": 0})
    return rows


def _title(row, zh):
    name = row["name"]
    if name == REGION_FILE:
        return "M49 大区对照表" if zh else "M49 region lookup"
    if name.startswith("operon_table_library-"):
        return "表格算子库" if zh else "Table operator library"
    if name.startswith("operon_studio-"):
        return "Studio 应用包" if zh else "Studio Python wheel"
    platform = {"windows": "Windows", "linux": "Linux", "macos": "macOS"}[row["platform"]]
    if "-portable-" in name.lower():
        return platform + (" 解压版" if zh else " portable")
    if name.lower().endswith(".exe"):
        return platform + (" 安装程序" if zh else " installer")
    return platform + (" 安装包" if zh else " package")


def _file(row, zh):
    name = escape(row["name"])
    return (
        f'<li><div><h2>{_title(row, zh)}</h2>'
        f'<a download href="/downloads/{name}">{name}</a></div>'
        f'<strong>{row["bytes"]:,} B</strong>'
        f'<div class="hash">SHA-256 <code>{row["sha256"]}</code></div></li>'
    )


_STYLE = """
*{box-sizing:border-box}body{margin:0;color:#18324a;background:#f5f8fa;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:880px;margin:clamp(18px,5vw,60px) auto;padding:0 20px}
header{display:flex;justify-content:space-between;align-items:center;color:#166b64;font-weight:700}
h1,h2,p{margin:0}h1{margin:.5rem 0;font-size:clamp(24px,4vw,34px)}h2,strong{font-size:16px}
p,.hash{color:#50667a}
ul{list-style:none;padding:0;margin:24px 0;background:white;border:1px solid #d2dfe7;border-radius:12px}
li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 20px;padding:20px}
li+li{border-top:1px solid #dce5eb}strong{font-variant-numeric:tabular-nums;font-weight:500}
a{color:#086460;text-underline-offset:3px;display:inline-block;padding:5px 0}
a:hover,a:focus{color:#003b38}a,code{overflow-wrap:anywhere}
.hash{grid-column:1/-1;font-size:13px}code{font:13px/1.6 ui-monospace,monospace;user-select:all}
aside{padding:14px 18px;background:#e4f3f0;border-left:3px solid #217969}
@media(max-width:560px){li{grid-template-columns:1fr;padding:16px;gap:4px}strong{font-size:14px}}
@media(prefers-color-scheme:dark){
body{color:#e8edf5;background:#0e1218}header,a{color:#9bc6ff}a:hover,a:focus{color:#d5e7ff}
p,.hash{color:#b3c0d4}ul{background:#151b24;border-color:#354256}li+li{border-color:#354256}
aside{background:#172c30;border-color:#4ccf8f}}
"""


def page(rows, version, *, zh):
    if zh:
        language, title = "zh-CN", "试用下载"
        switch = '<a lang="en" href="?lang=en">English</a>'
        hint = "按操作系统和处理器选择应用。表格算子库需独立安装。下载后请核对 SHA-256。"
        empty = "当前没有可下载的文件。"
        guidance = ("仅 <code>table.m49_region</code> 需要 M49 大区对照表。"
                    "请让管理员在运行分析的主机上核对摘要，单独部署这份文件。")
    else:
        language, title = "en", "Trial downloads"
        switch = '<a lang="zh-CN" href="?lang=zh">中文</a>'
        hint = ("Choose the app for your operating system and CPU. Install the table library separately. "
                "Check each SHA-256 after download.")
        empty = "No files available."
        guidance = ("Only <code>table.m49_region</code> requires the M49 lookup. "
                    "Ask an administrator to verify and deploy it on the host running the analysis.")
    files = "".join(_file(row, zh) for row in rows) or f"<li>{empty}</li>"
    note = f"<aside>{guidance}</aside>" if any(row["name"] == REGION_FILE for row in rows) else ""
    return f"""<!doctype html>
<html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Operon · {title}</title><style>{_STYLE}</style></head>
<body><main><header>Operon {escape(version)}{switch}</header>
<h1>{title}</h1><p>{hint}</p>
<ul>{files}</ul>{note}</main></body></html>"""
