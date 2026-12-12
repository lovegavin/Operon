#!/usr/bin/env python3
"""Render the README catalog block from docs/release-manifest.json, or check it."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "docs" / "release-manifest.json"
README = ROOT / "README.md"
START = "<!-- release-catalog:start -->"
END = "<!-- release-catalog:end -->"
HEADER = ("| 产品 | 版本 | 产物 | sha256 | 大小 | 发行指针 |\n"
          "| --- | --- | --- | --- | --- | --- |")
LABELS = {"root": "根程序", "slot": "槽", "library": "算子库"}


def human(size):
    if size is None:
        return "待构建"
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.2f} GiB"


def catalog_rows():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    products = manifest["products"]
    rows = [HEADER]
    for a in products["root"]["artifacts"]:
        sha = a.get("sha256") or "待构建"
        rows.append(f"| {LABELS['root']} | {products['root']['version']} | `{a['file']}` | `{sha}` | {human(a.get('size'))} | `{a['pointer']}` |")
    for group, label in (("slots", "slot"), ("libraries", "library")):
        for a in products[group]:
            sha = a.get("sha256") or "待构建"
            rows.append(f"| {LABELS[label]} | {a['version']} | `{a['file']}` | `{sha}` | {human(a.get('size'))} | `{a['pointer']}` |")
    acc = manifest["acceptance"]
    rows.append("")
    rows.append(f"验收目标：{acc['operations']} 次操作 + {acc['preparation_records']} 条准备记录；"
                f"平台门禁 {acc['platform_gates']} 项（Windows / macOS / Linux）。")
    return "\n".join(rows)


def replace_block(text, block):
    start = text.index(START) + len(START)
    end = text.index(END)
    return text[:start] + "\n\n" + block + "\n\n" + text[end:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the README block drifts")
    args = parser.parse_args(argv)
    text = README.read_text(encoding="utf-8")
    rendered = replace_block(text, catalog_rows())
    if args.check:
        if rendered != text:
            print("README catalog block is stale; run scripts/render_release_readme.py", file=sys.stderr)
            return 1
        print("README catalog block matches docs/release-manifest.json")
        return 0
    README.write_text(rendered, encoding="utf-8")
    print("README catalog block updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
