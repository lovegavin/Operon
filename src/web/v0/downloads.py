"""Gateway downloads, with separate verified data for docs/protocol/asset-library.md."""

import hashlib
from html import escape
import os
from pathlib import Path
import re
import stat
from typing import Any

from operon import operator_runtime_asset
from operon.github_release import DEFAULT_REPOSITORY
from operon.table_data import REGION_DIGEST, REGION_FILE, REGION_SIZE, read_reference
from operon.table_wheel import release_bytes

_DOWNLOAD_NAME = re.compile(
    r"operon-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-(?:(?P<portable>portable)-|(?P<build>[0-9]+)-)?"
    r"(?P<package>(?P<platform>windows|linux)(?:-[a-z0-9_]+)*\.(?:zip|tgz|exe|tar\.gz))",
    re.ASCII | re.IGNORECASE,
)
_DOWNLOAD_SETUP = re.compile(
    r"operon-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-setup-(?P<package>(?P<platform>windows)-x86_64\.exe)",
    re.ASCII | re.IGNORECASE,
)
_DOWNLOAD_WHEEL = re.compile(
    r"operon_(?P<wheel>table_library|studio)-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-py3-none-any\.whl"
)


def region_file(directory: Path) -> bytes | None:
    try:
        return read_reference(directory / REGION_FILE)
    except OSError:
        return None


def table_library(path: Path) -> bytes | None:
    try:
        return release_bytes(path)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None


def package(path: Path):
    if len(path.name) > 128:
        return None
    match = (_DOWNLOAD_NAME.fullmatch(path.name) or _DOWNLOAD_SETUP.fullmatch(path.name)
             or _DOWNLOAD_WHEEL.fullmatch(path.name))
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
    if family in {"windows-x64-setup.exe", "windows-x86_64-setup.exe", "windows-x86_64.exe"}:
        family = "windows-x64-setup.exe"
    return version, int(fields.get("build") or 0), platform, family, bool(fields.get("portable"))


def index(directory: Path) -> list[dict[str, Any]]:
    packages, checked = [], {}
    for path in sorted(directory.iterdir()):
        meta = package(path)
        if meta is None:
            continue
        if meta[3] == "table_library":
            payload = table_library(path)
            if payload is None:
                continue
            checked[path] = hashlib.sha256(payload).hexdigest(), len(payload)
        packages.append((path, meta))
    latest_version = {}
    latest_build = {}
    # The published Windows installer has a stable filename. A legacy build
    # number must not shadow that file when both have the same product version.
    for path, (version, build, _platform, family, portable) in packages:
        # Each CPU, installer format and independent wheel can ship at its own pace.
        latest_version[family] = max(latest_version.get(family, ()), version)
        key = family, version, portable
        priority = (bool(_DOWNLOAD_SETUP.fullmatch(path.name)), build)
        latest_build[key] = max(latest_build.get(key, ()), priority)
    rows = []
    for path, (version, build, platform, family, portable) in packages:
        priority = (bool(_DOWNLOAD_SETUP.fullmatch(path.name)), build)
        if version != latest_version[family] or priority != latest_build[family, version, portable]:
            continue
        if path in checked:
            digest, size = checked[path]
        else:
            try:
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    size = os.fstat(stream.fileno()).st_size
            except FileNotFoundError:
                continue
        rows.append({"name": path.name, "platform": platform, "sha256": digest,
                     "bytes": size, "build": build})
    if operator_runtime_asset.download(directory) is not None:
        rows.append({"name": operator_runtime_asset.FILENAME, "platform": "any",
                     "sha256": operator_runtime_asset.SHA256, "bytes": operator_runtime_asset.SIZE, "build": 0})
    if region_file(directory) is not None:
        rows.append({"name": REGION_FILE, "platform": "any", "sha256": REGION_DIGEST,
                     "bytes": REGION_SIZE, "build": 0})
    return rows


def _title(row, zh):
    name = row["name"]
    if name == operator_runtime_asset.FILENAME:
        return "算子运行时 · CPython 3.12.16" if zh else "Operator runtime · CPython 3.12.16"
    if name == REGION_FILE:
        return "M49 大区对照表" if zh else "M49 region lookup"
    if name.startswith("operon_table_library-"):
        return "表格算子库" if zh else "Table operator library"
    if name.startswith("operon_studio-"):
        return "Studio 应用包" if zh else "Studio Python wheel"
    platform = {"windows": "Windows", "linux": "Linux"}[row["platform"]]
    if "-portable-" in name.lower():
        return platform + (" 解压版" if zh else " portable")
    if name.lower().endswith(".exe"):
        return platform + (" 安装程序" if zh else " installer")
    if row["platform"] == "windows" and name.lower().endswith("-windows-x86_64.zip"):
        return ("Windows 脚本安装包（需自备 Python 3.12+ 和 Studio 依赖）" if zh else
                "Windows script package (requires Python 3.12+ and Studio dependencies)")
    return platform + (" 安装包" if zh else " package")


def _file(row, zh):
    name = escape(row["name"])
    steps = ""
    if name == operator_runtime_asset.FILENAME:
        steps = ("<p>适用于 Windows 和 Linux x86-64。请管理员将原始 ZIP 放入执行端的个人工作空间，"
                 "再按算子库或胶囊的资产计划核验并部署。保留原文件名，无需解压。</p>" if zh else
                 "<p>For Windows and Linux x86-64. An administrator should place the original ZIP in their "
                 "workspace on the execution host, then verify and deploy it using the library or capsule "
                 "asset plan. Keep the original filename and leave the archive compressed.</p>")
    elif name.lower().endswith("-portable-windows-x86_64.zip"):
        steps = (r"<p>解压到可写目录，在 Operon 文件夹中用 PowerShell 运行 <code>.\studio.cmd</code>。"
                 r"另开一个 PowerShell 窗口，在同一文件夹用 <code>.\operon.cmd</code> 按登录页提示创建首个账户。"
                 r"需要表格算子时，用 <code>.\tables.cmd</code> 安装独立表库。</p>"
                 if zh else
                 r"<p>Extract the ZIP to a writable folder. In the Operon folder, run <code>.\studio.cmd</code> in PowerShell. "
                 r"Open a second PowerShell window there and follow the sign-in page using <code>.\operon.cmd</code> "
                 r"to create the first account. Use <code>.\tables.cmd</code> to install the separate table library if needed.</p>")
    elif name.lower().endswith("-portable-linux-x86_64.tar.gz"):
        steps = ("<p>解压到可写的 Linux 目录，进入 Operon 文件夹运行 <code>./studio</code>。"
                 "在同一文件夹另开终端，用 <code>./operon</code> 按登录页提示创建首个账户。"
                 "需要表格算子时，用 <code>./tables</code> 安装独立表库。</p>"
                 if zh else
                 "<p>Extract the archive to a writable Linux directory. Run <code>./studio</code> in the Operon folder. "
                 "Open a second terminal there and follow the sign-in page using <code>./operon</code> "
                 "to create the first account. Use <code>./tables</code> to install the separate table library if needed.</p>")
    return (
        f'<li><div><h2>{_title(row, zh)}</h2>'
        f'<a download href="/downloads/{name}">{name}</a>{steps}</div>'
        f'<strong>{row["bytes"]:,} B</strong>'
        f'<div class="hash">SHA-256 <code>{row["sha256"]}</code></div></li>'
    )


_STYLE = """
*{box-sizing:border-box}body{margin:0;color:#18324a;background:#f5f8fa;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:880px;margin:clamp(18px,5vw,60px) auto;padding:0 20px}
header{display:flex;justify-content:space-between;align-items:center;color:#166b64;font-weight:700}
h1,h2,p{margin:0}h1{margin:.5rem 0;font-size:clamp(24px,4vw,34px)}h2,strong{font-size:16px}
p,.hash{color:#50667a}
nav{display:flex;gap:8px 18px;flex-wrap:wrap;align-items:center;margin:14px 0 28px}
nav a:first-child{color:#fff;background:#086460;border-radius:7px;padding:8px 16px;text-decoration:none;font-weight:600}
nav a:first-child:hover{background:#004b49;text-decoration:underline}
nav a:focus-visible{outline:3px solid currentColor;outline-offset:3px}nav a:first-child:focus-visible{outline-color:#168d85}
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
        language, title = "zh-CN", "下载 Operon Studio"
        release, example = "获取最新正式版", "入门示例"
        local = "此服务器提供的文件"
        host = "服务器版本"
        switch = '<a lang="en" href="?lang=en">English</a>'
        hint = "按系统和处理器选择安装包。算子库和算子运行时需单独部署。下载后请核对 SHA-256。"
        empty = "此服务器当前没有提供下载文件。"
        guidance = ("仅 <code>table.m49_region</code> 需要 M49 大区对照表。"
                    "请让管理员在运行分析的主机上核对摘要，单独部署这份文件。")
    else:
        language, title = "en", "Download Operon Studio"
        release, example = "Get the latest release", "Quickstart example"
        local = "Files on this server"
        host = "Server version"
        switch = '<a lang="zh-CN" href="?lang=zh">中文</a>'
        hint = ("Choose the app for your operating system and CPU. Deploy operator libraries and the operator runtime separately. "
                "Check each SHA-256 after download.")
        empty = "This server has no files available for download."
        guidance = ("Only <code>table.m49_region</code> requires the M49 lookup. "
                    "Ask an administrator to verify and deploy it on the host running the analysis.")
    latest = f"https://github.com/{DEFAULT_REPOSITORY}/releases/latest"
    files = "".join(_file(row, zh) for row in rows) or f"<li>{empty}</li>"
    note = f"<aside>{guidance}</aside>" if any(row["name"] == REGION_FILE for row in rows) else ""
    return f"""<!doctype html>
<html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>{_STYLE}</style></head>
<body><main><header>{host} {escape(version)}{switch}</header>
<h1>{title}</h1>
<nav aria-label="{title}">
<a href="{latest}" rel="noreferrer">{release}</a>
<a href="{latest}/download/Operon-zh-CN.html" rel="noreferrer" lang="zh-CN" hreflang="zh-CN">中文教程</a>
<a href="{latest}/download/Operon-en.html" rel="noreferrer" lang="en" hreflang="en">English guide</a>
<a href="{latest}/download/Operon-Quickstart.zip" rel="noreferrer">{example}</a>
</nav>
<h2>{local}</h2><p>{hint}</p>
<ul>{files}</ul>{note}</main></body></html>"""
