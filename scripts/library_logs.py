"""Generate release attachments outside the repository from signed Form info and verified wheels."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from operonsi.capsules import documentation
from operonsi.libraries import official
from scripts import library_tree
from scripts.verify_operator_assets import operators


def _codes(values):
    return ", ".join(f"`{v}`" for v in sorted(values)) or "—"


def _file(item):
    url = f"{official.RELEASES}/download/{item['tag']}/{item['name']}"
    preview = " · 预发行 / Preview" if item["preview"] else ""
    return (f"- [{item['name']}]({url}){preview} · {item['size']} B · {item['date']}  \n"
            f"  SHA-256 `{item['sha256']}`")


def _read(client, assets, name):
    asset = assets[name]
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        client.download_digest(asset, path)
        raw = path.read_bytes()
    if len(raw) != asset["size"] or asset["digest"] != "sha256:" + sha256(raw).hexdigest():
        raise ValueError("Changed earlier snapshot " + name)
    return raw.decode("utf-8")


def _record(meta, parts):
    validation = json.loads(parts.get("validation.json", b"{}"))
    cases = validation.get("cases", [])
    plan = json.loads(parts.get("asset-plan.json", b"{}"))
    actions = {}
    for line in parts.get("operator.md", b"").decode().splitlines():
        for action, title in documentation._ACTIONS.items():
            if line.startswith("- " + title + " — "):
                actions[action] = documentation._mentioned(line)
    return dict(source=sha256(parts["operator.py"]).hexdigest(), runtime=meta.get("python_runtime"),
                assets=meta["assets"], inputs=meta["inputs"], outputs=meta["outputs"],
                parameters=meta["parameters"], actions=actions,
                plans=[(x["id"], x.get("sources")) for x in plan.get("entries", [])],
                cases=len(cases), passed=sum(c["conclusion"] == "pass" for c in cases),
                refs=sorted({c["reference"]["implementation"] + " " + c["reference"]["version"] for c in cases}))


def _archive(path, item):
    """Read immutable prior distributions as data only. Never execute or install them."""
    if path.stat().st_size != item["size"] or sha256(path.read_bytes()).hexdigest() != item["sha256"]:
        raise ValueError("Archive differs from release tree")
    result = {}
    with ZipFile(path) as z:
        members = z.namelist()
        if len(members) != len(set(members)) or sum(f.file_size for f in z.infolist()) > official.MAX_WHEEL:
            raise ValueError("Invalid archive")
        for name in members:
            if not name.endswith("/operator.json"):
                continue
            folder = name.removesuffix("operator.json")
            meta = json.loads(z.read(name))
            if (meta["library_id"], meta["library_version"]) != official.identity(path.name):
                raise ValueError("Archive identity mismatch")
            files = {p: z.read(folder + p) for p in ("operator.py", "validation.json", "asset-plan.json")
                     if folder + p in members}
            if meta["operator_id"] in result:
                raise ValueError("Duplicate archived operator")
            result[meta["operator_id"]] = _record(meta, files)
        if not result:
            manifest, = [p for p in members if p.endswith("/library.json")]
            for op in json.loads(z.read(manifest))["operators"]:
                entry = op["entry"].rsplit(".", 1)[0].replace(".", "/") + ".py"
                result[op["id"]] = _record(op, {"operator.py": z.read(manifest.removesuffix("library.json") + entry)})
    return result


def _delta(current, earlier):
    if not earlier:
        return ["- 收录算子 / Operators included — " + _codes(current)]
    common = current.keys() & earlier.keys()
    rows = [("新增 / Added", current.keys() - earlier.keys()), ("移除 / Removed", earlier.keys() - current.keys())]
    for label, fields in [
        ("入口源码变化 / Entry source changed", ("source",)),
        ("端口或参数变化 / Ports or parameters changed", ("inputs", "outputs", "parameters")),
        ("运行时或资产声明变化 / Runtime or assets changed", ("runtime", "assets")),
        ("资产来源变化 / Asset sources changed", ("plans",)),
    ]:
        rows.append((label, {op for op in common if any(current[op][k] != earlier[op][k] for k in fields)}))
    changes = ["- " + label + " — " + _codes(names) for label, names in rows if names]
    if common == current.keys() == earlier.keys() and all(current[k]["source"] == earlier[k]["source"] for k in common):
        changes.append("- 算子清单及入口源码一致 / Same operator set and entry sources")
    return changes


def _stats(records):
    return (f"{len(records)} 个算子 / operators · "
            f"{sum(r['passed'] for r in records.values())}/{sum(r['cases'] for r in records.values())} "
            "项对照通过 / comparisons passed" if any(r["cases"] for r in records.values())
            else f"{len(records)} 个算子 / operators · 未随包提供独立验证记录 / No per-operator validation files")


def _sections(lib, batch, data, prior, report):
    rows = lib["versions"]
    previous = None
    sections = []
    for row in reversed(rows):
        key = lib["id"], row["version"]
        if prior and " ".join(key) not in batch["added"]:
            previous = data.get(key)
            continue
        section = [f"## {row['version']} · {row['date']} UTC", "", library_tree.label(row["change"]), ""]
        record = data.get(key)
        if record:
            section += [_stats(record), "", *_delta(record, previous)]
            runtimes = {r["runtime"]["version"] for r in record.values() if r["runtime"]}
            extra = {asset["mount"] for r in record.values() for asset in r["assets"]
                     if asset["id"] != (r["runtime"] or {}).get("asset") and "mount" in asset}
            if runtimes:
                section.append("- Python — " + _codes(runtimes))
            if extra:
                section.append("- 额外依赖和资源 / Other dependencies and resources — " + _codes(extra))
            if any(f["tag"] == official.TAG for f in row["files"]):
                if "maintenance" in report:
                    section.append("- 在 Windows 和 Linux 上重新执行 / Re-executed on Windows and Linux")
                section += ["", "| 算子 / Operator | 通过 / Cases passed | 对照实现 / Reference |",
                            "| --- | --- | --- |"]
                for op, rec in sorted(record.items()):
                    section.append(f"| `{op}` | {rec['passed']}/{rec['cases']} | {_codes(rec['refs'])} |")
            section.append("")
        section.extend(_file(item) for item in row["files"])
        sections.append("\n".join(section))
        previous = record
    return "\n\n".join(reversed(sections))


def _keyword_delta(snapshot, old):
    active, retired = snapshot["active"], snapshot["retired"]
    if old is None:
        return [f"首份随库快照 / First bundled snapshot · {len(active)} 有效 / active · {len(retired)} 废弃 / retired"]
    before = old["active"]
    changes = [("新增 / Added", active.keys() - before.keys()),
               ("定义更新 / Definitions updated", {k for k in active.keys() & before.keys() if active[k] != before[k]}),
               ("废弃 / Retired", retired.keys() - old["retired"].keys())]
    return [label + " — " + _codes(keys) for label, keys in changes if keys] or ["无变更 / No changes"]


def _keyword_text(snapshot, changes, current, batch):
    lines = ["# Form info · 关键字维护 / Keyword register", "", f"{batch['date']} UTC · `{batch['manifest']}`", "",
             *("- " + row for row in changes), "",
             "`-` 表示整份 Form 的属性，命名轴表示逐位置绑定。划线条目已废弃，保留原定义。  ",
             "`-` applies to the entire Form. A named axis binds by position. Struck keys retain their retired definitions.",
             "", documentation._HEADER, documentation._DIVIDER]
    for section in ("active", "retired"):
        for key, row in sorted(snapshot[section].items()):
            display = f"`{key}`" if section == "active" else f"~~`{key}`~~"
            lines.append(f"| {display} | {row['axis'] or '-'} | {row['en']} | {row['zh']} |")
    lines += ["", "## 算子关联 / Operator references", "",
              "按随包算子说明中明确标注的动作列出。仅举例或透传的字段不计入。  ",
              "Only documented actions are indexed. Examples and arbitrary pass-through fields are excluded."]
    links = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for (lib, version), records in current.items():
        for op, record in records.items():
            for action, fields in record["actions"].items():
                for key in fields:
                    links[key][action][lib + "@" + version].add(op)
    for key in sorted(snapshot["active"]):
        if not links[key]:
            raise ValueError("Missing usage for active keyword " + key)
        lines += ["", f"### `{key}`", ""]
        for action, groups in sorted(links[key].items()):
            lines.append("- **" + documentation._ACTIONS[action] + "**")
            for group, ops in sorted(groups.items()):
                lines.append(f"  - `{group}` — " + _codes(ops))
    lines += ["", f"[来源 / Source](https://github.com/{official.DEFAULT_REPOSITORY}/blob/{batch['commit']}/"
              f"docs/protocol/form-info.md) · SHA-256 `{snapshot['sha256']}`"]
    return "\n".join(lines)


def prepare(client, folder, report, tree, previous=None, *, archives=None):
    """Keep earlier bytes, prefix new entries only to logs whose libraries changed."""
    batch = tree["history"][0]
    pin = batch["manifest"]
    assets = {a["name"]: a for a in previous["assets"]} if previous else {}
    previous_pins = [row["manifest"] for row in tree["history"][1:]]
    index = {}
    old = None
    if previous_pins:
        index = official.log_index(previous["body"].replace("\r\n", "\n"), previous_pins, assets)
        if not index:
            raise ValueError("Publish the prior release logs before appending a library")
        old = json.loads(_read(client, assets, f"form-info-{previous_pins[0][:16]}.json"))
    snapshot = json.loads((folder / "form-info.json").read_bytes())
    changes = _keyword_delta(snapshot, old)
    data, files, hashes = {}, {}, {}

    def put(key, text):
        raw = (text.strip() + "\n").encode()
        digest = hashes[key] = sha256(raw).hexdigest()
        name = official.log_name(key, digest)
        files[name] = raw
        return official.DOWNLOAD + name

    def prefix(key, heading, entry):
        for group in index.values():
            if key in group:
                saved = _read(client, assets, official.log_name(key, group[key]))
                if not saved.startswith(heading + "\n\n"):
                    raise ValueError("Unexpected prior log heading")
                entry += "\n\n" + saved[len(heading) + 2:]
                break
        return put(key, heading + "\n\n" + entry)

    for name in sorted(report["wheels"]):
        key = official.identity(name)
        records = data[key] = {}
        for meta, parts in operators(folder / name):
            op = meta["operator_id"]
            if key != (meta["library_id"], meta["library_version"]) or op in records:
                raise ValueError("Unexpected operator in release log")
            records[op] = _record(meta, parts)
        if not records:
            raise ValueError("Empty operator distribution")
    if sum(map(len, data.values())) != report["operator_plans"]:
        raise ValueError("Log totals differ from inventory")
    keyword_text = _keyword_text(snapshot, changes, data, batch)
    keyword_url = put("form-info", keyword_text)
    added = {tuple(pair.split()) for pair in batch["added"]}
    if not added or added != {official.identity(k) for k in report["wheels"].keys() - report["retained"].keys()}:
        raise ValueError("Log additions differ from inventory")
    rows = []
    for group in tree["groups"]:
        for lib in group["libraries"]:
            lib_id = lib["id"]
            updates = [r for r in lib["versions"] if (lib_id, r["version"]) in added]
            if index and not updates:
                if not group["archive"]:
                    key = "CHANGELOG-" + lib_id
                    digest = next(record[key] for record in index.values() if key in record)
                    name = official.log_name(key, digest)
                    files[name] = _read(client, assets, name).encode()
                continue
            if archives is not None and not group["archive"]:
                for row in lib["versions"]:
                    for item in row["files"]:
                        if item["tag"] != official.TAG:
                            name = item["name"]
                            if official.identity(name) != (lib_id, row["version"]):
                                raise ValueError("Wrong historical package")
                            data[lib_id, row["version"]] = _archive(archives / name, item)
            heading = f"# `{lib_id}` · " + library_tree.label(lib["title"])
            url = prefix("CHANGELOG-" + lib_id, heading, _sections(lib, batch, data, index, report))
            for row in updates:
                name, = [item["name"] for item in row["files"] if item["tag"] == official.TAG]
                prior = [official.identity(k)[1] for k, rec in report.get("superseded", {}).items()
                         if rec["replacement"] == name]
                transition = " → ".join([*prior, row["version"]])
                stats = _stats(data[lib_id, row["version"]])
                rows.append(f"| [`{lib_id}`]({url}) | {transition} | {stats} |")
    summary = [library_tree.label(batch["change"]), "",
               "| 算子库日志 / Library log | 版本 / Version | 随包验证 / Bundled evidence |", "| --- | --- | --- |",
               *rows, "", f"[关键字维护 / Form info]({keyword_url}) · " + " · ".join(changes)]
    if "maintenance" in report:
        summary += ["", "本次仅更新资产获取方式，算子实现与声明的环境要求保持一致。  ",
                    "Only asset acquisition changed. Implementations and environment requirements are unchanged."]
        for system, facts in sorted(report["maintenance"]["systems"].items()):
            summary.append(f"- {system} · {facts['operators']} 个算子 / operators · "
                           f"{facts['cases']} 项对照 / comparisons · {facts['calls']} 次调用 / calls")
    summary += ["", f"[发行清单 / Inventory]({official.DOWNLOAD}inventory-{pin[:16]}.json) · "
                f"[源码 / Source](https://github.com/{official.DEFAULT_REPOSITORY}/commit/{batch['commit']})"]
    overview = "\n".join(summary)
    heading = f"{batch['date']} UTC · `{pin[:16]}`"
    url = put("release", "# " + heading + "\n\n" + overview)
    entry = f"## [{heading}]({url})\n\n" + overview
    if not index and tree["archive_history"]:
        entry += "\n\n## 历史收录 / Archived releases\n\n" + "\n".join(
            f"- {h['date']} · " + _codes(h["added"]) for h in tree["archive_history"])
    prefix("CHANGELOG", "# OperonSI · 算子库累计日志 / Library history", entry)
    return {pin: hashes, **index}, files, overview, keyword_text.split("\n## ")[0]
