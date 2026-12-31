"""Live administrator review and deployment via the shared Studio pickers."""

import json

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from runtime_assets import install
from test_managed_capsules import package
from test_studio_analysis_live import live_studio, studio_chrome


def setup_root(request):
    root = request.getfixturevalue("tmp_path")
    accounts = Accounts(root / "data", root / "secrets")
    owner = analysis.Workspace(accounts.data_root, accounts.list(only="owner")[0], root=root)
    user = analysis.Workspace(accounts.data_root, accounts.list(only="alice")[0], root=root)
    install(owner.data)
    capsule, _, _ = package(owner, user)
    shared = owner.data / "root-workspace"
    (shared / "root-packages" / "invalid.zip").write_bytes(b"invalid")
    for directory in ("root-packages", "capsules", "operator-packages"):
        (shared / directory / "unrelated.csv").write_bytes(b"demo")
    return json.dumps(capsule)


def scenario(request):
    return EXERCISE.replace("CAPSULE_ID", setup_root(request)).replace("TABLE_RELEASE", analysis._TABLE_VERSION)


EXERCISE = r"""
  const q = selector => doc.querySelector(selector);
  const visit = async page => {
    doc.defaultView.location.hash = "#/" + page;
    await wait(page, () => !q("#page-" + page).hidden);
  };
  const pick = async (button, folder, suffix) => {
    q(button).click();
    const modal = "#server-input-picker[open]";
    await wait("open " + folder, () => q(modal + " .asset-file-name"));
    const address = q(modal + " [data-address]").value;
    check(address.replace(/\/$/,"") === "@root/" + folder, "incorrect selection " + address);
    const entries = [...doc.querySelectorAll(modal + " .asset-file-name")];
    check(entries.length === 1 && entries[0].textContent.endsWith(suffix), "unexpected file list");
    entries[0].click();
    await wait("selected " + folder, () => !q(modal));
  };
  await visit("assets");
  check(q("#asset-authoring").hidden && q("#asset-inventory").hidden, "ordinary asset access");
  await visit("libraries");
  check(q("#library-installer").hidden, "ordinary installer access");
  await logout();
  await login("Owner", "canvas");
  await visit("libraries");
  await wait("administrative actions", () => !q("#library-installer").hidden);
  await pick("#library-adopt-browse","capsules",".opcapsule");
  await wait("review capsule", () => !q("#library-adopt").disabled);
  check(q("#library-adopt-name").value === CAPSULE_ID && q("#library-install").disabled, "unconfirmed installation");
  check(q("#library-origin").textContent.startsWith("@root/capsules/"), "missing capsule source");
  const ids = [...doc.querySelectorAll("#library-reviewed-operators li")].map(item => item.textContent);
  q("#library-adopt-name").value = "bad_name";
  q("#library-adopt-name").dispatchEvent(new Event("input"));
  q("#library-adopt").click();
  await wait("retry collection name", () => q("#library-status").classList.contains("error"));
  check(!q("#library-adopt-name").disabled && q("#library-install").disabled &&
    q("#library-origin").textContent.startsWith("@root/capsules/"), "lost selected source on invalid name");
  q("#library-adopt-name").value = "reviewed";
  q("#library-adopt-name").dispatchEvent(new Event("input"));
  q("#library-adopt").click();
  await wait("extract and review", () => !q("#library-detail").hidden && !q("#library-install").disabled);
  check(q("#library-detail").textContent.includes(q("#library-file").value) &&
        q("#library-file").value.endsWith(".whl") &&
        q("#library-detail").textContent.includes(q("#library-sha256").textContent) &&
        q("#library-review-note").textContent.includes(CAPSULE_ID), "extracted wheel not selected");
  check(!q("#library-rows").textContent.includes("reviewed"), "extraction cannot install");
  await pick("#library-browse","operator-packages",".whl");
  await wait("review wheel", () => !q("#library-install").disabled);
  const digest = q("#library-sha256").textContent;
  check(q("#library-origin").textContent.startsWith("@root/operator-packages/"), "missing wheel source");
  q("#library-install").click();
  await wait("install", () => q("#library-rows").textContent.includes("reviewed"));
  await visit("assets");
  await wait("operator selector", () => q('[data-asset-operator][value="table.group"]'));
  const picker = q("#asset-plan-library"), sources = q("#asset-collections"), filter = q("#asset-operator-filter");
  const original = "tables@TABLE_RELEASE";
  const refresh = async () => {
    q("#asset-saved-refresh").click();
    await wait("plans and operators", () => !q("#asset-saved-refresh").disabled);
    check(!q("#asset-status").classList.contains("error"), q("#asset-status").textContent);
  };
  check(picker.value === original && q("#asset-library-label").textContent.includes("原始算子库"),
        "original release lost on adoption");
  check(!sources.hidden && sources.querySelectorAll("summary").length === 1 &&
        sources.querySelector("summary").textContent.includes("安装集合 reviewed@1.0.0 · 胶囊子集 · 本组 3 个算子"),
        "unverified or misleading collection " + sources.textContent);
  check(sources.textContent.includes("table.group") && !sources.textContent.includes(CAPSULE_ID),
        "wrong operator or private capsule in source");
  q('[data-asset-operator][value="table.group"]').click();
  filter.value = "reviewed@1.0.0";
  filter.dispatchEvent(new Event("input"));
  check(doc.querySelectorAll("#asset-operators label:not([hidden])").length === 3, "collection coverage");
  q("#asset-operators-toggle").click();
  await observe({probe:"install"});
  await refresh();
  const selected = () => [...doc.querySelectorAll("[data-asset-operator]:checked")].map(box => box.value);
  check(picker.value === original && selected().join() === "table.group" &&
        filter.value === "reviewed@1.0.0" && q("#asset-operators").hidden, "selection reset after refresh");
  check(sources.querySelectorAll("summary").length === 2 && sources.textContent.includes("second@1.0.0") &&
        doc.querySelectorAll('[data-asset-operator][value="table.group"]').length === 1, "multiple installations");
  const lang = q("#lang");
  lang.value = "en";
  lang.dispatchEvent(new Event("change", {bubbles:true}));
  check(sources.textContent.includes("Installed collection reviewed@1.0.0 · Capsule subset · 3 operators") &&
        q("#asset-library-label").textContent === "Original library and version", "installation translation");
  q("#asset-resolve-library").click();
  await wait("issued plan", () => q("[data-review-plan]"));
  q("[data-review-plan]").click();
  await wait("preview", () => !q("#asset-plan-run").disabled);
  await refresh();
  check(q("#asset-deployment").hidden && q("#asset-plan-run").disabled &&
        !q("#asset-preview-digest").textContent, "refresh left a stale deployment confirmation");
  q("[data-review-plan]").click();
  await wait("fresh preview", () => !q("#asset-plan-run").disabled);
  const plan = q("#asset-preview-path").textContent;
  check(plan.startsWith("@root/asset-plans/") && !q("#asset-upload-submit") &&
        !q("#asset-resolve-capsule") && !q("#asset-plan-save"), "managed asset storage");
  q("#asset-plan-run").click();
  await wait("deployment", () => q("#asset-deployment").hidden && !q("#asset-saved-refresh").disabled);
  check(!q("#asset-status").classList.contains("error"), "deployment failed");
  picker.value = "prices@2.0.0";
  picker.dispatchEvent(new Event("change"));
  check(filter.value === "" && !selected().length, "previous collection filter or selection left behind");
  check(sources.textContent.includes("Installed collection prices@2.0.0") &&
        !sources.textContent.includes("Capsule subset") && !selected().length, "unrelated original library");
  q('[data-asset-operator][value="prices.count"]').click();
  await observe({probe:"uninstall"});
  await refresh();
  check(picker.value === "" && picker.querySelector('option[value="' + original + '"]') && sources.hidden &&
        !selected().length && q("#asset-resolve-library").disabled, "refresh switched library");
  await refresh();
  check(picker.value === "" && !q("[data-asset-operator]"), "refresh silently switched an empty selection");
  picker.value = original;
  picker.dispatchEvent(new Event("change"));
  check(!sources.hidden && !selected().length, "choose new original release");
  await visit("update");
  await pick("#studio-import","root-packages",".zip");
  await wait("invalid package", () => q("#studio-release-status").dataset.state === "unverified_release");
  check(q("#studio-install").hidden, "must not install invalid root package");
  await logout();
  check(!q("#asset-preview-path").textContent && !sources.textContent && !q("#library-file").value &&
        !q("#library-review").textContent.includes(digest), "stale review after sign out");
  await observe({ids,digest,plan});
"""


@pytest.mark.parametrize("live_studio", [scenario], indirect=True, ids=["shared-maintenance"])
def test_managed_studio(live_studio):
    from library_fixtures import counting_wheel
    from operonsi.libraries import adoption, install_library, uninstall_library
    from test_fixed_library_package import make_package

    observations, resume, accounts, _ = live_studio
    probe = observations.get(timeout=65)
    assert probe == {"probe": "install"}, probe
    data = accounts.data_root
    admin = analysis.Workspace(data, accounts.list(only="owner")[0], root=data.parent)
    try:
        path = "@root/capsules/submitted.opcapsule"
        digest = adoption.adopt(admin, path, accounts)["sha256"]
        wheel = adoption.adopt(admin, path, accounts, name="second", sha256=digest)
        adoption.apply(admin, wheel["file"], wheel["wheel_sha256"], accounts)
        install_library(data, counting_wheel(make_package(data.parent)[0]))
        ref = dict(library_id="tables", library_version=analysis._TABLE_VERSION, operator_id="table.group")
        lookup = analysis.discover(data=data, **ref)
        assert lookup["operator_collections"] == [{**ref, "collections": [
            {"name": name, "version": "1.0.0", "subset": True} for name in ("reviewed", "second")
        ]}]
        assert "operator_collections" not in analysis.discover(data=data, bindings=True, **ref)
        assert lookup["operators"] == analysis.discover(**ref)["operators"]
    finally:
        resume.set()
    probe = observations.get(timeout=65)
    assert probe == {"probe": "uninstall"}, probe
    try:
        uninstall_library(data, "prices", "2.0.0")
    finally:
        resume.set()
    result = observations.get(timeout=65)
    assert "error" not in result, result
    assert len(result["ids"]) == 3
    assert len(result["digest"].split()[-1]) == 64
    plan = data / "root-workspace" / result["plan"].split("/", 1)[1]
    source = json.loads(plan.read_bytes())["source"]
    assert source["library_id"] == "tables" and source["library_version"] == analysis._TABLE_VERSION
    assert [item["operator_id"] for item in source["implementations"].values()] == ["table.group"]
    assert (accounts.data_root / "libraries" / "reviewed" / "1.0.0").is_dir()


def default_collection(request):
    return DEFAULT_COLLECTION.replace("CAPSULE_ID", setup_root(request))


DEFAULT_COLLECTION = r"""
  const q = selector => doc.querySelector(selector);
  const win = doc.defaultView, send = win.fetch.bind(win), calls = [];
  win.fetch = (url, options) => {
    if (url === "/api/execute") {
      const id = JSON.parse(options.body).command;
      if (id.startsWith("library.")) calls.push(id);
    }
    return send(url, options);
  };
  await logout();
  await login("Owner", "canvas");
  await workspacePage("libraries");
  await wait("admin", () => !q("#library-adopt-browse").disabled);
  const extract = async () => {
    q("#library-adopt-browse").click();
    const modal = "#server-input-picker[open]";
    const file = () => q(modal + " .asset-file-name");
    await wait("capsule", () => file() && q(modal + " time")?.dateTime);
    q(modal + " [data-sort-time]").click();
    await wait("sort shared folder", () => q(modal + " [data-sort-time]").textContent.includes("↓"));
    file().click();
    await wait("default name", () => !q("#library-adopt").disabled);
    check(q("#library-adopt-name").value === CAPSULE_ID && CAPSULE_ID.length === 68, "default name");
    q("#library-adopt").click();
  };
  await extract();
  await wait("wheel selected", () => !q("#library-install").disabled);
  check(!q("#library-rows").textContent.includes(CAPSULE_ID) && !calls.includes("library.apply"),
        "extraction installed an operator");
  const wheel = q("#library-file").value;
  check(wheel.endsWith(".whl") && q("#library-review-note").textContent.includes(CAPSULE_ID), "wheel origin");
  q("#library-install").click();
  await wait("installed", () => q("#library-rows").textContent.includes(CAPSULE_ID) &&
        !q("#library-adopt-browse").disabled);
  await extract();
  await wait("duplicate", () => q("#library-status").classList.contains("error"));
  check(!q("#library-adopt-name").disabled && q("#library-install").disabled, "retry collection name");
  await observe({calls, wheel});
"""


@pytest.mark.parametrize("live_studio", [default_collection], indirect=True, ids=["default-collection"])
def test_extracted_collection_needs_only_a_separate_install_click(live_studio):
    result = live_studio[0].get(timeout=70)
    assert "error" not in result, result
    assert result["calls"] == ["library.adopt", "library.adopt", "library.review", "library.apply",
                               "library.adopt", "library.adopt"]
    assert result["wheel"].startswith("@root/operator-packages/")


def submission(request):
    return RUN.replace("CAPSULE_ID", setup_root(request))


RUN = r"""
  const q = selector => doc.querySelector(selector);
  const visit = async page => {
    doc.defaultView.location.hash = "#/" + page;
    await wait(page, () => !q("#page-" + page).hidden);
  };
  await visit("capsules");
  await wait("personal capsule", () => q('#run-capsule option[value="' + CAPSULE_ID + '"]'));
  const selectCapsule = q("#run-capsule");
  selectCapsule.value = CAPSULE_ID;
  selectCapsule.dispatchEvent(new Event("change"));
  check(!q("#run-target") && !q("#run-capsule-start").disabled, "run on this root");
  q("#run-capsule-start").click();
  try {
    await wait("preview", () => q("#canvas-confirm-submit") && !q("#canvas-confirm-submit").disabled);
  } catch (error) {
    throw Error([error, doc.defaultView.location.hash, q("#canvas-result")?.textContent,
      q("#canvas-review-note")?.textContent, q("#page-canvas").inert, q("#run-hint").textContent].join(" / "));
  }
  check(!q("#canvas-target") && q("#canvas-target-summary").textContent.includes("alice"), "no delegation");
  q("#canvas-confirm-submit").click();
  await wait("accepted", () => q("#canvas-receipt").dataset.run ||
    q("#canvas-receipt .error-text"));
  check(!q("#canvas-receipt .error-text"), q("#canvas-receipt").innerText);
  const run = q("#canvas-receipt").dataset.run;
  await logout();
  await observe({probe:true,run});
  await login("Alice", "canvas");
  await wait("restored", () => q('#canvas-job-list [data-run="' + run + '"]'));
  q('#canvas-job-list [data-run="' + run + '"]').click();
  await wait("verified", () => q("#canvas-receipt").dataset.state === "succeeded" ||
    q("#canvas-receipt .error-text"));
  check(!q("#canvas-receipt .error-text"), q("#canvas-receipt").innerText);
  await visit("receipts");
  const receipt = '[data-view-run="' + run + '"]';
  await wait("receipt", () => q(receipt) || q("#personal-run-message").textContent);
  check(q(receipt), q("#personal-run-message").textContent);
  const win = doc.defaultView, send = win.fetch.bind(win);
  let release;
  win.fetch = async (url, options) => {
    const reply = await send(url, options);
    if (url === "/api/execute" && JSON.parse(options.body).command === "workspace.receipt" && !release) {
      await reply.clone().json();
      await new Promise(done => { release = done; });
    }
    return reply;
  };
  const original = q(receipt);
  original.click();
  await wait("receipt in flight", () => release && original.disabled);
  await visit("preferences");
  await visit("receipts");
  release();
  await wait("old request settled", () => !original.disabled);
  check(!q("#page-receipts").hidden && q("#page-canvas").hidden, "discard late receipt");
  win.fetch = send;
  q(receipt).click();
  await wait("verified details", () => !q("#page-canvas").hidden && q("#canvas-extract") &&
      q("#canvas-close-job") === doc.activeElement);
  check(q("#canvas-receipt").dataset.run === run, "wrong run");
  q("#canvas-extract").click();
  const chart = q('#canvas-extract-files input[value="chart"]');
  const report = q('#canvas-extract-files input[value="report"]');
  check(chart.checked && report.checked, "final writers");
  chart.click();
  report.click();
  check(q("#canvas-extract-save").disabled, "empty selection");
  report.click();
  const chooseFolder = async () => {
    const accept = ".personal-picker[open] [data-accept]";
    await wait("personal directory", () => q(accept) && !q(accept).disabled);
    check(q(".personal-picker code").textContent === "~/data/", "personal scope");
    q(accept).click();
  };
  q("#canvas-extract-save").click();
  await chooseFolder();
  await wait("extraction", () => q("#canvas-extracted p") ||
    (q("#canvas-review-note").textContent && !q("#canvas-extract-save").disabled));
  check(q("#canvas-extracted p")?.textContent.startsWith("~/data/report.txt"), q("#canvas-review-note").textContent);
  q("#canvas-extract-save").click();
  await chooseFolder();
  await wait("no overwrite", () => !q("#canvas-extract-save").disabled &&
    /同名文件|already exists/.test(q("#canvas-review-note").textContent));
  q("#canvas-close-review").click();
  q("#canvas-export").click();
  q("#canvas-save-record").click();
  await chooseFolder();
  await wait("saved record", () => q("#canvas-downloads").textContent.includes(run + ".json"));
  q("#canvas-close-review").click();
  q('#canvas-output-cards [data-output="chart"]').click();
  await wait("preview writer", () => q("#canvas-prepare-output"));
  check(!q("#canvas-downloads a") && !q("#canvas-prepare-output").disabled, "preview must not download");
  q("#canvas-close-review").click();
  await logout();
  check(!q("#personal-run-rows").textContent && !q("#canvas-receipt").textContent, "receipt leaked after logout");
  await login("Bob", "canvas");
  await visit("receipts");
  await wait("empty personal list", () => q("#personal-run-message").textContent);
  check(!q(receipt) && !q("#canvas-job-list [data-run]"), "cross-account run");
  await observe({run});
"""


@pytest.mark.parametrize("live_studio", [submission], indirect=True, ids=["personal-run"])
def test_run_survives_disconnect(live_studio):
    import time
    from operonsi.file_browse import workspace_root
    from operonsi.transfer_usage import usage

    observations, resume, accounts, _ = live_studio
    probe = observations.get(timeout=55)
    assert probe.get("probe"), probe
    alice = analysis.Workspace(accounts.data_root, accounts.list(only="alice")[0], root=accounts.data_root.parent)
    home = workspace_root(alice)
    receipt = home / "receipts" / (probe["run"] + ".json")
    try:
        until = time.monotonic() + 30
        while (state := json.loads(receipt.read_bytes()))["state"] in ("queued", "started") and time.monotonic() < until:
            time.sleep(0.1)
        assert state["state"] == "succeeded", state
        assert state["completed"] == state["total"] == 3
    finally:
        resume.set()
    result = observations.get(timeout=55)
    assert result == {"run": probe["run"]}, result
    saved = json.loads((home / "data" / receipt.name).read_bytes())
    assert saved["record"]["run_id"] == probe["run"]
    assert (home / "data/report.txt").read_bytes() == saved["record"]["result"]["report"].encode()
    assert not (home / "data/chart.svg").exists()
    assert usage(alice)["downloaded_bytes"] == 0


def select_personal(request, *, late_login=False):
    from operonsi.file_browse import workspace_root

    root = request.getfixturevalue("tmp_path")
    capsule = setup_root(request)
    accounts = Accounts(root / "data", root / "secrets")
    bob = analysis.Workspace(accounts.data_root, accounts.list(only="bob")[0], root=root)
    local = workspace_root(bob) / "capsules"
    (local / "input.opcapsule").write_bytes((accounts.data_root / "root-workspace/capsules/submitted.opcapsule").read_bytes())
    (local / "skip.csv").write_bytes(b"data")
    return PERSONAL.replace("CAPSULE_ID", capsule).replace("LATE_LOGIN", json.dumps(late_login))


def select_during_login(request):
    return select_personal(request, late_login=True)


PERSONAL = r"""
  const q = selector => doc.querySelector(selector);
  const lateLogin = LATE_LOGIN;
  await logout();
  const win = doc.defaultView, send = win.fetch.bind(win);
  let receipts, discovery, tasksDone = false, opening = false, discoveries = 0;
  if (lateLogin) {
    win.fetch = async (url, args) => {
      const reply = await send(url, args);
      if (String(url).startsWith("/api/receipts?") && !receipts) {
        await new Promise(release => { receipts = release; });
      } else if (String(url).startsWith("/api/tasks?") && receipts) {
        tasksDone = true;
      } else if (opening && url === "/api/execute" && JSON.parse(args.body).command === "analysis.discover") {
        if (++discoveries === 1) await new Promise(release => { discovery = release; });
      }
      return reply;
    };
  }
  await login("Bob", "canvas");
  if (lateLogin) await wait("held login receipts", () => receipts && !q("#page-canvas").inert);
  doc.defaultView.location.hash = "#/capsules";
  await wait("capsules", () => !q("#page-capsules").hidden && !q("#run-personal-capsule").disabled);
  opening = true;
  q("#run-personal-capsule").click();
  if (lateLogin) {
    await wait("held canvas load", () => discovery);
    receipts();
    await wait("login task refresh", () => tasksDone);
    discovery();
  }
  const modal = "#server-input-picker[open]";
  const names = () => [...doc.querySelectorAll(modal + " .asset-file-name")];
  await wait("picker", () => names().length && q(modal + " [data-address]").value.startsWith("~/"));
  if (lateLogin) {
    check(discoveries === 1, "login restarted canvas loading");
    win.fetch = send;
  }
  check(q(modal + " [data-workspaces]").hidden, "shared folder offered for a run");
  const folder = names().find(button => button.textContent === "capsules/");
  if (folder) folder.click();
  await wait("personal workspace", () => names().some(button => button.textContent === "input.opcapsule"));
  check(names().length === 1, "folder extension filter");
  names()[0].click();
  await wait("input", () => !q(modal) && !q("#canvas-read-file").disabled);
  check(q("#canvas-transfer-file").value === "~/capsules/input.opcapsule", "not a personal file");
  q("#canvas-read-file").click();
  await wait("inspect", () => q("#canvas-import-plan") && !q("#canvas-import-plan").disabled);
  check(!q("#canvas-confirm-submit"), "import was not confirmed");
  q("#canvas-import-plan").click();
  await wait("review", () => q("#canvas-confirm-submit") && !q("#canvas-confirm-submit").disabled);
  check(q("#canvas-target-summary").textContent.includes("bob"), "wrong identity");
  check(!q("#canvas-receipt").dataset.run, "opened file started a task");
  await observe({capsule:CAPSULE_ID});
"""


@pytest.mark.parametrize("live_studio", [select_personal, select_during_login], indirect=True,
                         ids=["personal-file", "late-login-receipts"])
def test_personal_file_filters_and_requires_a_separate_run_confirmation(live_studio):
    observations, _, accounts, _ = live_studio
    result = observations.get(timeout=65)
    assert "error" not in result, result
    bob = analysis.Workspace(accounts.data_root, accounts.list(only="bob")[0], root=accounts.data_root.parent)
    capsule = bob.capsules / result["capsule"]
    assert (capsule / "plan.json").is_file() and not (capsule / "runs").exists()
