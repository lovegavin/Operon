"""Append distributions and immutable keyword snapshots for docs/protocol/operator-library.md."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile

from operonsi.libraries import official
from scripts import library_logs, library_tree

TAG = official.TAG
TITLE = "OperonSI 算子库 · Operator Libraries"
HISTORY = "## 更新记录 · History"
MARKER = official.MARKER
SUMS = "SHA256SUMS.txt"
SNAPSHOTS = ("form-info.json", "inventory.json", SUMS)


def names(pin):
    if not re.fullmatch(r"[0-9a-f]{64}", pin):
        raise ValueError("Invalid cumulative manifest digest")
    return {key: key.replace(".", "-" + pin[:16] + ".", 1) for key in SNAPSHOTS}


def checksums(data, pin, *, restore=False):
    for local, remote in names(pin).items():
        old, new = (remote, local) if restore else (local, remote)
        data = data.replace(f"  {old}\n".encode(), f"  {new}\n".encode())
    return data


def read_snapshot(release):
    """Read the original channel without making it eligible for append or maintenance."""
    from scripts.stage_library_set import ARCHIVE_PIN, SOURCE_UPGRADES

    body = (release["body"] or "").replace("\r\n", "\n")
    if "<!-- operon-set:" not in body:
        return current(release)
    assets = official.archived_assets(release)
    wheels = {name: a for name, a in assets.items() if name.endswith(".whl")}
    if official.ARCHIVE_PIN != ARCHIVE_PIN or wheels.keys() != set(SOURCE_UPGRADES.values()):
        raise ValueError("Changed historical library attachments")
    return ARCHIVE_PIN, {**wheels, **{k: assets[v] for k, v in names(ARCHIVE_PIN).items()}}


def current(release):
    """Resolve the active snapshot and reject a missing or ambiguous historical asset."""
    body = (release["body"] or "").replace("\r\n", "\n")
    if release["tag_name"] != TAG or body.count(HISTORY) != 1:
        raise ValueError("Unexpected cumulative release page")
    if "<!-- operon-set:" in body or "<!-- operon-logs:" in body:
        raise ValueError("Historical library channel is read-only")
    pins = MARKER.findall(body.split(HISTORY)[1])
    expected = {key for pin in pins for key in names(pin).values()}
    if not pins or len(pins) != body.count("<!-- operonsi-set:") or len(expected) != len(pins) * len(SNAPSHOTS):
        raise ValueError("Missing or duplicate library snapshot")
    expected.update(official.tree_name(pin) for pin in pins)
    assets = {a["name"]: a for a in release["assets"]}
    index = official.log_index(body, pins, assets)
    expected.update(official.log_name(k, v) for row in index.values() for k, v in row.items())
    if (len(assets) != len(release["assets"]) or {k for k in assets if not k.endswith(".whl")} != expected
            or any(a["state"] != "uploaded" or not re.fullmatch(r"sha256:[a-f0-9]{64}", a.get("digest") or "")
                   for a in assets.values())):
        raise ValueError("Incomplete cumulative release history")
    selected = {key: a for key, a in assets.items() if key.endswith(".whl")}
    if not selected:
        raise ValueError("Missing official package")
    for filename in selected:
        official.identity(filename)
    selected.update({k: assets[v] for k, v in names(pins[0]).items()})
    return pins[0], selected


def page(repo, report, tree, logs):
    index, documents_by_name, overview, keywords = logs
    tree = deepcopy(tree)
    official.attach_logs(tree, index)
    root = f"https://github.com/{repo}/releases"
    documents = tree["history"][0]["logs"]
    header = [
        f"**[Studio 最新版 / Latest Studio]({root}/latest)**",
        f'{len({official.identity(name)[0] for name in report["wheels"]})} 个算子库 / libraries · '
        f'{len(report["wheels"])} 个可安装版本 / installable versions · '
        f'{report["operator_plans"]} 个算子（含历史版本） / operators across versions · '
        f'{report["form_info"]["active"]} 个 Form info 关键字 / keywords',
        "算子库统一在本页独立发行。选择所需版本的 `.whl`，由管理员上传到根共享工作区的 "
        "`@root/operator-packages/`，核对后安装。旧版本继续保留。  \n"
        "Download individual library wheels here. An administrator uploads the chosen `.whl` to "
        "`@root/operator-packages/` for review and installation. Earlier versions remain available.",
        "## 文件树 · Files",
        "<details open>\n<summary>📁 发行日志 / Release logs</summary>",
        f"📄 [CHANGELOG.md]({documents['CHANGELOG']}) · 全库累计日志 / All releases  \n"
        f"📄 [form-info.md]({documents['form-info']}) · 关键字维护 / Keyword register",
        "<details><summary>本次变更 / Current changes</summary>", overview, "</details>",
        "<details><summary>关键字表 / Keyword table</summary>", keywords.replace("# ", "### ", 1), "</details>",
        "<details><summary>📁 历史发行记录 / Release history</summary>", HISTORY,
    ]
    for row in tree["history"]:
        pin = row["manifest"]
        origin = "仓库基线 / Repository base" if row.get("commit_role") == "repository_base_only" else "源码 / Source"
        files = names(pin)
        links = [(official.tree_name(pin), "tree.json"), (files["form-info.json"], "form-info.json"),
                 (files["inventory.json"], "inventory.json"), (files[SUMS], SUMS)]
        metadata = " · ".join(f"[{text}]({root}/download/{TAG}/{name})" for name, text in links)
        marker = json.dumps(index[pin], separators=(",", ":"), sort_keys=True)
        header.extend([f"<!-- operonsi-set:{pin} -->\n<!-- operonsi-logs:{pin} {marker} -->",
                       f'<details><summary>📁 {row["date"]} UTC · {pin[:8]}</summary>',
                       library_tree.label(row["change"]), " · ".join(row["added"]),
                       f'[CHANGELOG.md]({row["logs"]["release"]}) · [form-info.md]({row["logs"]["form-info"]})',
                       metadata + f' · [{origin}](https://github.com/{repo}/commit/{row["commit"]})',
                       "</details>"])
    header.extend(["</details>", "</details>", library_tree.render(tree, documents_by_name)])
    return "\n\n".join(header).strip()


def refresh_logs(client, folder, *, baseline, latest, archives):
    """Attach logs to the existing first set without replacing its tree, tag or packages."""
    from scripts import library_delivery as delivery

    if (client.repo != delivery.REPOSITORY or not delivery.APP_TAG.fullmatch(latest)
            or baseline["name"] != TITLE or baseline["draft"] or baseline["prerelease"]
            or "<!-- operonsi-logs:" in baseline["body"]):
        raise ValueError("Expected the original public release before log maintenance")
    pin, assets = current(baseline)
    report = json.loads((folder / "inventory.json").read_bytes())
    delivery.check_ready(report, folder)
    if delivery.staging._prior(folder, pin) != report["wheels"] or report["retained"]:
        raise ValueError("Changed initial publication")
    release = client.release_by_tag(TAG)
    if any(release[k] != baseline[k] for k in ("id", "tag_name", "name", "draft", "prerelease", "html_url")):
        raise ValueError("Changed public release")
    existing = {a["name"]: a for a in release["assets"]}
    if len(existing) != len(release["assets"]):
        raise ValueError("Duplicate public files")
    for asset in baseline["assets"]:
        actual = existing.get(asset["name"])
        if not actual or any(actual.get(k) != asset.get(k) for k in
                             ("id", "digest", "size", "state", "browser_download_url")):
            raise ValueError("Original attachment changed")
    if set(assets) != set(report["wheels"]) | set(SNAPSHOTS):
        raise ValueError("Unexpected original files")
    for k, asset in assets.items():
        data = (folder / k).read_bytes()
        if k == SUMS:
            data = checksums(data, pin)
        if "sha256:" + sha256(data).hexdigest() != asset["digest"]:
            raise ValueError("Snapshot differs from release")
    tree = library_tree._prior_tree(client, baseline, pin)
    logs = library_logs.prepare(client, folder, report, tree, archives=archives)
    body = page(client.repo, report, tree, logs)
    if (release["body"].replace("\r\n", "\n") not in (body, baseline["body"].replace("\r\n", "\n"))
            or existing.keys() - {a["name"] for a in baseline["assets"]} - logs[1].keys()):
        raise ValueError("Unexpected public changes during log maintenance")
    return _append(client, release, body, pin, latest, logs[1])


def publish(client, folder, commit, *, previous_pin, latest):
    """Upload each filename once. Advance the visible snapshot only after all digests agree."""
    from scripts import library_delivery as delivery

    base = "/repos/" + client.repo
    if client.repo != delivery.REPOSITORY or not delivery.APP_TAG.fullmatch(latest):
        raise ValueError("Unexpected repository or Latest target")
    pin = delivery.file_sha256(folder / SUMS)
    report = json.loads((folder / "inventory.json").read_bytes())
    delivery.check_ready(report, folder)
    if (report["previous_manifest_sha256"] != previous_pin
            or delivery.staging._prior(folder, pin) != report["wheels"]):
        raise ValueError("Changed publication inputs")
    if client.get(base + "/commits/main")[0]["sha"] != commit:
        raise ValueError("Source commit no longer matches main")
    previous = client.release_by_tag(TAG)
    if previous and (previous["draft"] or previous["prerelease"] or previous["name"] != TITLE):
        raise ValueError("Unexpected library release")
    if previous is None and (previous_pin != delivery.ANCHOR_PIN or
                             client.request("GET", base + "/git/ref/tags/" + TAG)[0] != 404):
        raise ValueError("Cannot create a second channel or bind a pre-existing tag")
    if previous:
        before, active = current(previous)
        prior = {k: a["digest"][7:] for k, a in active.items() if k.endswith(".whl")}
        if before != previous_pin or pin == before or prior != report["retained"]:
            raise ValueError("Changed previous library publication")
    tree = library_tree.build(client, folder, report, pin, commit, previous)
    logs = library_logs.prepare(client, folder, report, tree, previous)
    body = page(client.repo, report, tree, logs)
    files = dict(logs[1])
    files[official.tree_name(pin)] = json.dumps(tree, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    for source, name in names(pin).items():
        data = (folder / source).read_bytes()
        files[name] = checksums(data, pin) if source == SUMS else data
    return _append(client, previous, body, pin, latest, files, commit=commit,
                   wheels={name: folder / name for name in report["wheels"]})


def _append(client, previous, body, pin, latest, files, *, commit=None, wheels=None):
    from scripts import library_delivery as delivery

    base = "/repos/" + client.repo
    if len(body) > 124000:
        raise ValueError("Release tree exceeds the GitHub release body limit")
    payload = dict(name=TITLE, body=body, prerelease=False, make_latest="false")
    latest_path = base + "/releases/latest"

    def verify_latest():
        if client.get(latest_path)[0]["tag_name"] != latest:
            raise ValueError("Studio Latest changed")

    verify_latest()
    if previous is None:
        status, _, raw = client.request("POST", base + "/releases", payload=dict(
            payload, tag_name=TAG, target_commitish=commit, draft=True))
        release = client.json(status, raw, (201,))
        if not release["draft"] or release["assets"] or release["tag_name"] != TAG:
            raise ValueError("Unexpected library draft")
    else:
        release = previous
    address = base + "/releases/" + str(release["id"])
    expected = {a["name"]: a["digest"] for a in release["assets"]}
    with tempfile.TemporaryDirectory() as tmp:
        staged = {}
        for name, data in files.items():
            file = Path(tmp) / name
            file.write_bytes(data)
            staged[name] = file
        staged.update(wheels or {})
        if any(name in expected and expected[name] != "sha256:" + delivery.file_sha256(file)
               for name, file in staged.items()):
            raise ValueError("Conflicting release attachment")
        for name, file in staged.items():
            digest = "sha256:" + delivery.file_sha256(file)
            if name in expected:
                if digest != expected[name]:
                    raise ValueError("Conflicting release attachment")
                continue
            item = client.upload(release["id"], file, attempts=1)
            if item["state"] != "uploaded" or item.get("digest") != digest:
                raise ValueError("Unverified release attachment")
            expected[name] = digest

    def verify_assets(row):
        if (row["tag_name"] != TAG or row["id"] != release["id"] or len(row["assets"]) != len(expected)
                or {a["name"]: a["digest"] for a in row["assets"] if a["state"] == "uploaded"} != expected):
            raise ValueError("Incomplete or changed release attachments")

    fresh = client.get(address)[0]
    verify_assets(fresh)
    if any(fresh[k] != release[k] for k in ("body", "draft", "name", "prerelease")):
        raise ValueError("The release changed during upload")
    if current(dict(fresh, body=body))[0] != pin:
        raise ValueError("Changed release before publication")
    verify_latest()
    if not fresh["draft"] and fresh["body"].replace("\r\n", "\n") == body:
        published = fresh
    else:
        status, _, raw = client.request("PATCH", address, payload=dict(payload, draft=False))
        published = client.json(status, raw, (200,))
    verify_assets(published)
    if (published["draft"] or published["prerelease"] or published["body"].replace("\r\n", "\n") != body
            or current(published)[0] != pin):
        raise ValueError("Incorrect public library page")
    verify_latest()
    return dict(tag=TAG, release=release["id"], manifest=pin, latest=latest, assets=expected)
