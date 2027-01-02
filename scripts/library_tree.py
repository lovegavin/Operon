"""Render the release and its installable files from one tree (docs/protocol/operator-library.md)."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from operonsi.libraries import official


def _text(zh, en):
    return dict(zh=zh, en=en)


LEGACY_IDS = {
    "operonsi-library-main": _text("主库", "Main library"),
    "operonsi-library": _text("独立库", "Independent library"),
    "operonsi-library-fork1": _text("分支库", "Fork"),
    "OperonSI-Library": _text("跨平台分发包", "Platform packages"),
    "operonsi_builtin_library": _text("内置库", "Built-in library"),
    "BioPipe-Library": _text("早期跨平台包", "Earlier platform packages"),
    "biopipe_builtin_library": _text("早期内置库", "Earlier built-in library"),
}
GROUPS = [
    (_text("数据读写与整理", "Data preparation"), {
        "operonsi-seed": _text("基础读写与转换", "Input, output and transforms"),
        "operonsi-ranked": _text("RNK 得分表读取", "RNK score table input"),
        "operonsi-newick": _text("Newick 树读取", "Newick tree input"),
        "operonsi-tabular": _text("数值表写出", "Numeric table export"),
        "operonsi-matrix": _text("矩阵运算", "Matrix operations"),
        "operonsi-alignment": _text("数据对齐", "Data alignment"),
        "operonsi-annotation": _text("注释展开", "Annotation expansion"),
        "operonsi-partition": _text("数据划分", "Partitioning"),
    }),
    (_text("统计与推断", "Statistics and inference"), {
        "operonsi-statistics": _text("统计分析", "Statistics"),
        "operonsi-association": _text("关联分析", "Association"),
        "operonsi-variance-comparison": _text("独立样本方差比检验", "Independent variance ratio test"),
        "operonsi-twosample": _text("双样本检验", "Two-sample tests"),
        "operonsi-agreement": _text("一致性检验", "Agreement tests"),
        "operonsi-ratings": _text("名义评分一致性", "Nominal rating agreement"),
        "operonsi-ordered-proportions": _text("有序分组比例检验", "Trend in proportions"),
        "operonsi-stratified": _text("分层列联表分析", "Stratified contingency tables"),
        "operonsi-multivariate": _text("多元统计检验", "Multivariate tests"),
        "operonsi-group-means": _text("两组多元均值检验", "Two-sample multivariate mean tests"),
        "operonsi-manova": _text("单因素多元方差分析", "One-way MANOVA"),
        "operonsi-concordance": _text("Harrell 一致性指数", "Harrell concordance index"),
        "operonsi-local-level": _text("局部水平模型滤波和平滑", "Local level filtering and smoothing"),
        "operonsi-granger": _text("格兰杰预测检验", "Granger predictability tests"),
        "operonsi-vector-autoregression": _text("向量自回归", "Vector autoregression"),
        "operonsi-competing-risks": _text("竞争风险累计发生率", "Cumulative incidence for competing risks"),
        "operonsi-restricted-mean": _text("限制平均生存时间", "Restricted mean survival time"),
        "operonsi-event-history": _text("事件史分析", "Event history"),
        "operonsi-factorability": _text("因子分析适用性检验", "Factorability diagnostics"),
        "operonsi-item-analysis": _text("题项分析", "Item analysis"),
        "operonsi-binomial": _text("二项区间", "Binomial intervals"),
        "operonsi-bivariate": _text("双变量统计", "Bivariate statistics"),
        "operonsi-partial": _text("偏相关", "Partial correlation"),
        "operonsi-posthoc": _text("事后检验", "Post-hoc tests"),
        "operonsi-probability": _text("概率与多重校正", "Probability and multiple testing"),
        "operonsi-analysis": _text("比较与推断", "Comparison and inference"),
    }),
    (_text("建模与评估", "Modeling and evaluation"), {
        "operonsi-classification": _text("分类评估", "Classification"),
        "operonsi-influence": _text("影响诊断", "Influence diagnostics"),
        "operonsi-calibration": _text("模型校准", "Model calibration"),
        "operonsi-linearity": _text("回归线性检验", "Regression linearity tests"),
        "operonsi-structural-breaks": _text("回归结构突变检验", "Regression break tests"),
        "operonsi-variance-stability": _text("回归方差稳定性检验", "Regression variance stability tests"),
        "operonsi-diagnostics": _text("回归诊断", "Regression diagnostics"),
        "operonsi-glm": _text("广义线性模型", "Generalized linear models"),
        "operonsi-forecast": _text("预测与时间序列", "Forecasting and time series"),
        "operonsi-similarity": _text("样本相似性", "Sample similarity"),
        "operonsi-modeling": _text("模型诊断与预测", "Model diagnostics and forecasting"),
    }),
    (_text("空间与图像", "Spatial and image analysis"), {
        "operonsi-spatial": _text("空间数据处理", "Spatial data processing"),
        "operonsi-grayscale": _text("灰度图像分割", "Grayscale segmentation"),
    }),
    (_text("早期格式归档", "Legacy formats"), LEGACY_IDS),
]
LEGACY = re.compile(
    r"([A-Za-z0-9_-]+?)-v?([0-9]+(?:\.[0-9]+){2,3})"
    r"(?:-py3-none-any\.whl|(?:-Windows|-Linux)?\.(?:operonsi|biopipe)-library\.zip|-source\.zip)"
)
ARCHIVE = _text("历史原件", "Original archive")
MAINTENANCE = _text("每项资产提供多个官方下载源，移除本地路径", "Multiple official sources per asset, local paths removed")
ADDITION = _text("新增正式版本", "New release")


def _archives(client):
    """Keep distinct historical bytes. Prefer a stable original to a preview mirror."""
    artifacts = {}
    page = 1
    while True:
        rows = client.get(f"/repos/{client.repo}/releases?per_page=100&page={page}")[0]
        for release in rows:
            tag = release["tag_name"]
            if release["draft"] or tag == official.TAG:
                continue
            for asset in release["assets"]:
                name = asset["name"]
                if "library" not in name.lower() or not name.endswith((".whl", ".zip")):
                    continue
                # Historical packages keep their original identity outside the current store.
                if name.startswith(("operon_table_library-", "operonsi_table_library-",
                                    "operon_library-", "operonsi_library-operonsi-tables-")):
                    continue
                if official.WHEEL.fullmatch(name):
                    key = official.identity(name)
                else:
                    match = LEGACY.fullmatch(name)
                    if not match:
                        raise ValueError("Unclassified library asset " + name)
                    key = match.groups()
                if (asset["state"] != "uploaded" or not re.fullmatch(r"sha256:[a-f0-9]{64}", asset["digest"])
                        or asset["browser_download_url"] != f"{official.RELEASES}/download/{tag}/{name}"
                        or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._+-]*", tag)):
                    raise ValueError("Invalid original release attachment")
                date = release["published_at"][:10]
                item = dict(tag=tag, name=name, date=date, size=asset["size"],
                            sha256=asset["digest"][7:], preview=release["prerelease"])
                rank = item["preview"], date, tag
                k = name, item["sha256"]
                if k not in artifacts or rank < artifacts[k][0]:
                    artifacts[k] = rank, key, item
        if len(rows) < 100:
            break
        page += 1
    return [(key, file) for _, key, file in sorted(artifacts.values(), key=lambda x: (x[0], x[1], x[2]['name']))]


def _prior_tree(client, previous, pin):
    name = official.tree_name(pin)
    asset, = [a for a in previous["assets"] if a["name"] == name]
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        client.download_digest(asset, path)
        raw = path.read_bytes()
    if "sha256:" + sha256(raw).hexdigest() != asset["digest"]:
        raise ValueError("Previous tree changed")
    tree = json.loads(raw)
    if (tree["manifest_sha256"] != pin or [h["manifest"] for h in tree["history"]] !=
            official.MARKER.findall(previous["body"].replace("\r\n", "\n"))):
        raise ValueError("Previous tree does not match the release log")
    return tree


def build(client, folder, report, pin, commit, previous=None):
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Expected an exact source commit")
    versions, history, prior = {}, [], {}

    def insert(key, item, change):
        identifier, version = key
        if item["tag"] == official.TAG and official.identity(item["name"]) != key:
            raise ValueError("Invalid official package identity")
        releases = versions.setdefault(identifier, {})
        if version in releases and item["tag"] == official.TAG:
            raise ValueError("A library version cannot be republished")
        row = releases.setdefault(version, dict(version=version, date=item["date"], change=change, files=[]))
        row["date"] = min(row["date"], item["date"])
        row["files"].append(item)

    if previous is None:
        for key, item in _archives(client):
            insert(key, item, ARCHIVE)
    else:
        tree = _prior_tree(client, previous, report["previous_manifest_sha256"])
        history = tree["history"]
        for group in tree["groups"]:
            for library in group["libraries"]:
                for row in library["versions"]:
                    for item in row["files"]:
                        insert((library["id"], row["version"]), item, row["change"])
                        if item["tag"] == official.TAG:
                            prior[item["name"]] = item["sha256"]
    if prior != report["retained"] or not prior.items() < report["wheels"].items():
        raise ValueError("Missing or changed prior tree entries")
    date = datetime.now(timezone.utc).date().isoformat()
    added = []
    change = MAINTENANCE if "maintenance" in report else ADDITION
    for name in sorted(report["wheels"].keys() - prior.keys()):
        key = official.identity(name)
        added.append(" ".join(key))
        insert(key, dict(name=name, date=date, preview=False, tag=official.TAG, size=(folder / name).stat().st_size,
                         sha256=report["wheels"][name]), change)
    groups = []
    for title, mapping in GROUPS:
        libraries = []
        for key, label in mapping.items():
            if key in versions:
                ordered = sorted(versions.pop(key).values(),
                                 key=lambda r: (r["date"], tuple(map(int, r["version"].split(".")))), reverse=True)
                libraries.append(dict(id=key, title=label, versions=ordered))
        if libraries:
            groups.append(dict(title=title, archive=mapping is LEGACY_IDS, libraries=libraries))
    if versions:
        raise ValueError("Unclassified library IDs " + repr(sorted(versions)))
    history.insert(0, dict(date=date, change=change, added=added, manifest=pin, commit=commit))
    dates = {}
    for group in groups:
        for library in group["libraries"]:
            for row in library["versions"]:
                if all(item["tag"] != official.TAG for item in row["files"]):
                    dates.setdefault(row["date"], []).append(library["id"] + " " + row["version"])
    archived = [dict(date=date, change=ARCHIVE, added=dates[date]) for date in sorted(dates, reverse=True)]
    return dict(manifest_sha256=pin, groups=groups, history=history, archive_history=archived)


def label(text):
    return text["zh"] + " / " + text["en"]


def render(tree, documents):
    lines = []
    for group in tree["groups"]:
        lines += ["<details>", "<summary>📁 " + label(group["title"]) + "</summary>", ""]
        for library in group["libraries"]:
            lines += [f'<details><summary>📁 <code>{library["id"]}</code> · {label(library["title"])}</summary>', ""]
            link = library["changelog"]
            lines += [f'📄 [CHANGELOG.md]({link}) · 更新日志 / Change log', ""]
            if not group["archive"]:
                text = documents[link.rsplit("/", 1)[1]].decode()
                entries = text.split("\n## ")[1:]
                lines += ["<details><summary>展开阅读 / Read changes</summary>", ""]
                for entry in entries[:4]:
                    # The version rows below already link every file. Keep long evidence tables in the download.
                    excerpt = entry.split("\n- [", 1)[0].split("\n| ", 1)[0].strip()
                    lines += ["#### " + excerpt, ""]
                lines += ["</details>", ""]
            for row in library["versions"]:
                names = []
                for item in row["files"]:
                    name, tag = item["name"], item["tag"]
                    title = name if not group["archive"] else (
                        "WHL" if name.endswith(".whl") else "Linux" if "-Linux." in name else
                        "Windows" if "-Windows." in name else "Source" if "-source." in name else "ZIP")
                    if item["preview"]:
                        title += " (preview)"
                    if sum(i["name"] == name for i in row["files"]) > 1:
                        title += " " + item["sha256"][:8]
                    names.append(f"[{title}]({official.RELEASES}/download/{tag}/{name})")
                archived = all(f["tag"] != official.TAG for f in row["files"])
                suffix = " · 归档 / Archive" if archived and not group["archive"] else ""
                lines.append(f'- **{row["version"]}** · {row["date"]}{suffix} → ' + " · ".join(names))
            lines += ["", "</details>", ""]
        lines += ["</details>", ""]
    return "\n".join(lines).rstrip()
