"""Live checks of installed files and docs/protocol/asset-plan.md deployment reviews."""

from hashlib import sha256
import json

import pytest

from operonsi.assets import blob_store, inspection
from runtime_assets import install
from sales_library import FILES, _install
from test_studio_analysis_live import live_studio, studio_chrome


def _check(request):
    root = request.getfixturevalue("tmp_path")
    digests = {
        version: _install(root, "https://example.invalid", version=version, union=True)["digest"]
        for version in ("1.0.0", "1.1.0")
    }
    assert len(set(digests.values())) == 2
    return SCENARIO.replace("RELEASE_DIGESTS", json.dumps(digests))


SCENARIO = r"""
  const win = doc.defaultView, digests = RELEASE_DIGESTS;
  await workspacePage("assets");
  check(!doc.querySelector("#verify-assets-btn, #library-check") &&
    doc.getElementById("asset-authoring").hidden, "no legacy picker or personal plan authoring");

  // Whole-release verification remains a read-only HTTP operation.
  async function verify(version, digest = digests[version]) {
    const response = await win.fetch("/api/asset-files/verify", {
      method:"POST", redirect:"error",
      headers:{"Content-Type":"application/json", Authorization:"Bearer " + win.sessionStorage.getItem("operonsi.token")},
      body:JSON.stringify({library:"sample-sales", version, digest}),
    });
    return {status:response.status, data:await response.json()};
  }
  const stale = await verify("1.0.0", digests["1.1.0"]);
  check(stale.status >= 400 && stale.status < 500 && stale.data.error.code === "library_digest_mismatch" &&
    !stale.data.entries, "cannot combine another release with the first digest");
  for (const phase of ["empty", "runtime", "installed", "corrupt"]) {
    const {status, data} = await verify("1.0.0");
    check(status === 200 && data.ok && data.schema === "library-asset-check/1" &&
      data.library === "sample-sales" && data.version === "1.0.0" && data.digest === digests[data.version] &&
      data.operator_count === 3 && data.entry_count === 4 && data.entries.length === 4, "exact release " + phase);
    await observe({probe:phase, verified:data.verified_count,
      files:Object.fromEntries(data.entries.map(row => [row.id, row.state]))});
  }
  const {status, data} = await verify("1.1.0");
  check(status === 200 && data.ok && data.version === "1.1.0" && data.digest === digests["1.1.0"] &&
    data.entries.find(row => row.id === "prices").state === "changed", "second release checked separately");
  await observe({verified:data.verified_count, rejected:stale.data.error.code});
"""


@pytest.mark.parametrize("live_studio", [_check], indirect=True, ids=["installed-files"])
def test_all_files_include_reused_runtime_and_detect_corruption(live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    data = tmp_path / "data"
    evidence = []
    missing = dict.fromkeys([*FILES, "runtime"], "missing")
    verified = dict.fromkeys(missing, "verified")
    for stage, files in [
        ("empty", missing),
        ("runtime", {**missing, "runtime": "verified"}),
        ("installed", verified),
        ("corrupt", {**verified, "prices": "changed"}),
    ]:
        report = observations.get(timeout=45)
        assert report == {"probe": stage, "files": files, "verified": list(files.values()).count("verified")}, report
        evidence.append(report)
        if stage == "empty":
            install(data)
        elif stage == "runtime":
            for name, payload in FILES.items():
                path = tmp_path / (name + ".csv")
                path.write_bytes(payload)
                blob_store.add_asset(data, str(path))
        elif stage == "installed":
            blob = data / "assets/blobs" / sha256(FILES["prices"]).hexdigest()
            blob.write_bytes(FILES["prices"].replace(b"34", b"35"))
        resume.set()
    assert observations.get(timeout=45) == {"verified": 3, "rejected": "library_digest_mismatch"}
    assert inspection.saved_records(data) == ({}, False)
    assert not (data / "downloads").exists()
    record_property("whole_release", json.dumps(evidence, ensure_ascii=False))


def _reviews(request):
    root = request.getfixturevalue("tmp_path")
    for version in ("1.0.0", "1.1.0"):
        _install(root, "https://example.invalid", version=version, union=True, measured=True)
    return REVIEWS


REVIEWS = r"""
  const win = doc.defaultView, id = name => doc.getElementById("asset-" + name);
  const picker = id("plan-library"), authoring = id("authoring"), rows = id("saved-rows");
  const generate = id("resolve-library"), confirm = id("plan-run"), previews = [];
  const review = version => [...rows.children].find(row => row.textContent.includes(version))?.querySelector("button");
  const choose = async version => {
    const key = "sample-sales@" + version;
    await wait("available " + key, () => !authoring.inert && [...picker.options].some(o => o.value === key));
    picker.value = key;
    picker.dispatchEvent(new win.Event("change", {bubbles:true}));
    const box = id("operators").querySelector('input[value="empty"]');
    check(box?.getClientRects().length && !box.checked && generate.disabled, "fresh version selection");
    box.click();
    generate.click();
    await wait("generated " + key, () => !generate.disabled);
    check(review(version) && !id("status").classList.contains("error"), "managed plan " + version);
  };
  // Hold completed, unmodified preview replies until the view or account changes.
  const send = win.fetch.bind(win);
  let gate;
  win.fetch = async (url, options) => {
    const request = url === "/api/execute" && JSON.parse(options.body);
    const response = await send(url, options);
    if (request.command !== "asset.deploy") return response;
    const data = await response.clone().json();
    check(request.args.confirm === false && response.ok && data.ok && data.result.dry_run &&
      data.result.plan_id === request.args.plan_id, "preview only");
    previews.push(request.args.plan_id);
    const held = gate;
    if (held) {
      gate = null;
      await new Promise(resolve => { held.resume = resolve; });
      const read = response.json.bind(response);
      response.json = async () => {
        try { return await read(); }
        finally { held.consumed = true; }
      };
    }
    return response;
  };
  async function hold(version) {
    const held = gate = {};
    review(version).click();
    await wait("pending " + version, () => held.resume);
    check(authoring.inert && rows.inert && confirm.disabled && id("deployment").hidden,
      "pending preview blocks another action");
    return async () => {
      held.resume();
      await wait("consumed " + version, () => held.consumed);
      await new Promise(resolve => win.requestAnimationFrame(resolve));
    };
  }
  await logout();
  await login("Owner", true);
  await workspacePage("assets");
  await choose("1.0.0");
  const releaseFirst = await hold("1.0.0");
  await workspacePage("libraries");
  await workspacePage("assets");
  await choose("1.1.0");
  review("1.1.0").click();
  await wait("new preview", () => !confirm.disabled);
  const path = id("preview-path").textContent;
  check(path === "@root/asset-plans/" + previews[1] + ".json" && id("preview-items").childElementCount === 1,
    "one runtime in an exact shared plan");
  await releaseFirst();
  check(!confirm.disabled && !id("deployment").hidden && id("preview-path").textContent === path &&
    id("preview-title").textContent.includes("1.1.0"), "old preview cannot displace newer version");
  const releaseSecond = await hold("1.1.0");
  await logout();
  await login("Bob", true);
  await workspacePage("assets");
  await releaseSecond();
  check(authoring.hidden && id("inventory").hidden && !rows.childElementCount && !picker.options.length &&
    id("deployment").hidden && confirm.disabled && !id("preview-path").textContent &&
    !id("preview-title").textContent && !id("preview-items").childElementCount, "cleared on account change");
  await observe({previews, isolated:true});
"""


@pytest.mark.parametrize("live_studio", [_reviews], indirect=True, ids=["review-isolation"])
def test_late_preview_cannot_replace_new_version_or_reappear_for_next_account(live_studio, tmp_path, record_property):
    result = live_studio[0].get(timeout=60)
    assert result.get("isolated"), result
    plans, incomplete = inspection.saved_records(tmp_path / "data")
    assert not incomplete and len(plans) == 2
    ids = {doc["source"]["library_version"]: key for key, (_, doc) in plans.items()}
    assert result["previews"] == [ids["1.0.0"], ids["1.1.0"], ids["1.1.0"]]
    assert not (tmp_path / "data/downloads").exists()
    record_property("managed_previews", json.dumps(result))
