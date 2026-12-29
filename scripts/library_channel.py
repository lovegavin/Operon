"""Append distributions and immutable keyword snapshots for docs/protocol/operator-library.md."""

import json
from pathlib import Path
import re
import tempfile

from operon.libraries import official
from scripts import library_tree

TAG = official.TAG
TITLE = "Operon 算子库 · Operator Libraries"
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


def current(release):
    """Resolve the active snapshot and reject a missing or ambiguous historical asset."""
    body = (release["body"] or "").replace("\r\n", "\n")
    if release["tag_name"] != TAG or body.count(HISTORY) != 1:
        raise ValueError("Unexpected cumulative release page")
    pins = MARKER.findall(body.split(HISTORY)[1])
    expected = {key for pin in pins for key in names(pin).values()}
    if not pins or len(expected) != len(pins) * len(SNAPSHOTS):
        raise ValueError("Missing or duplicate library snapshot")
    expected.update(official.tree_name(pin) for pin in pins)
    assets = {a["name"]: a for a in release["assets"]}
    if (len(assets) != len(release["assets"]) or {k for k in assets if not k.endswith(".whl")} != expected
            or any(a["state"] != "uploaded" or not re.fullmatch(r"sha256:[a-f0-9]{64}", a.get("digest") or "")
                   for a in assets.values())):
        raise ValueError("Incomplete cumulative release history")
    selected = {key: a for key, a in assets.items() if key.endswith(".whl")}
    selected.update({k: assets[v] for k, v in names(pins[0]).items()})
    return pins[0], selected


def page(repo, report, tree):
    root = f"https://github.com/{repo}/releases"
    header = [f"**[Studio 最新版 / Latest Studio]({root}/latest)**",
              f'{len(report["wheels"])} 个可安装版本 / installable versions · '
              f'{report["operator_plans"]} 个算子 / operators · '
              f'{report["form_info"]["active"]} 个 Form info 关键词 / keywords',
              "正式库已在 Studio 1.0.2 验证。历史归档保留原件，不纳入商店安装。  \n"
              "Verified with Studio 1.0.2. Archived originals are available for download only.",
              "## 文件树 · Files", library_tree.render(tree), HISTORY]
    for row in tree["history"]:
        pin = row["manifest"]
        files = names(pin)
        links = [(official.tree_name(pin), "文件树 / Tree"), (files["form-info.json"], "Form info"),
                 (files["inventory.json"], "清单 / Inventory"), (files[SUMS], "SHA-256")]
        metadata = " · ".join(f"[{text}]({root}/download/{TAG}/{name})" for name, text in links)
        header.extend([f'<!-- operon-set:{pin} -->\n### {row["date"]} UTC',
                       library_tree.label(row["change"]), " · ".join(row["added"]),
                       metadata + f' · [源码 / Source](https://github.com/{repo}/commit/{row["commit"]})'])
    if tree["archive_history"]:
        rows = [f'- {event["date"]} · ' + " · ".join(event["added"]) for event in tree["archive_history"]]
        header.extend(["<details><summary>历史收录记录 / Archive history</summary>", "\n".join(rows), "</details>"])
    return "\n\n".join(header).strip()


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
    body = page(client.repo, report, tree)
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
        staged = {name: folder / name for name in report["wheels"]}
        tree_file = Path(tmp) / official.tree_name(pin)
        tree_file.write_bytes(json.dumps(tree, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode())
        staged[tree_file.name] = tree_file
        for source, name in names(pin).items():
            if name in expected:
                raise ValueError("Refusing to overwrite an earlier snapshot")
            staged[name] = Path(tmp) / name
            data = (folder / source).read_bytes()
            staged[name].write_bytes(checksums(data, pin) if source == SUMS else data)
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
    if fresh["body"] != release["body"] or fresh["draft"] != release["draft"]:
        raise ValueError("The release changed during upload")
    verify_latest()
    status, _, raw = client.request("PATCH", address, payload=dict(payload, draft=False))
    published = client.json(status, raw, (200,))
    verify_assets(published)
    if (published["draft"] or published["prerelease"] or published["body"].replace("\r\n", "\n") != body
            or current(published)[0] != pin):
        raise ValueError("Incorrect public library page")
    verify_latest()
    return dict(tag=TAG, release=release["id"], manifest=pin, latest=latest, assets=expected)
