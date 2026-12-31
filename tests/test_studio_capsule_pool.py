"""Account-scoped frozen plans in Studio. See docs/protocol/capsule.md."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
STUDIO = ROOT / "src" / "web" / "v0" / "studio"
APP = (STUDIO / "app.js").read_text(encoding="utf-8")
HTML = (STUDIO / "index.html").read_text(encoding="utf-8")
CSS = (STUDIO / "style.css").read_text(encoding="utf-8")


def _function_prefix(name):
    """Return one top-level function definition, without neighboring functions."""
    match = re.search(r"(?m)^(?:async )?function " + re.escape(name) + r"\(", APP)
    assert match, name
    tail = APP[match.start() + 1:]
    nxt = re.search(r"\n(?:async )?function ", tail)
    return APP[match.start():match.start() + 1 + nxt.start()] if nxt else APP[match.start():]


def test_capsule_markup_is_local_only_and_keeps_searchable_picker():
    for old_id in (
        'id="capsule-build-target"', 'id="capsule-filter-root"', 'id="capsule-filter-owner"',
        'id="capsule-remote-pool"', 'id="remote-capsule-rows"', 'id="remote-capsule-detail"',
        'id="slot-target"', 'id="library-target"', 'id="asset-saved-target"',
        'id="asset-target"', 'id="asset-upload-target"', 'id="asset-file-rows"',
    ):
        assert old_id not in HTML, old_id
    assert 'id="capsule-graph-picker"' in HTML
    assert 'id="capsule-graph-search"' in HTML
    assert 'id="capsule-rows"' in HTML
    assert 'id="capsule-remote-pool"' not in HTML
    assert 'id="run-target"' not in HTML
    panel = HTML.split('id="page-capsules"', 1)[1].split("</section>", 1)[0]
    assert 'class="flow"' not in panel
    assert 'showHistoryWarning($("#capsule-graph-context")' in APP
    for phrase in ("只列出当前账户保存的修订", "选择可见的图", "在本根构建胶囊", "从本工作空间已保存的图构建胶囊",
                   "将核对哪些已登录的计算位置", "Build a capsule from a saved graph", "Choose a capsule to check"):
        assert phrase not in APP + panel


def test_capsule_picker_reads_only_local_graphs_and_filters():
    body = _function_prefix("renderCapsuleGraphPicker")
    for token in ('state.graphs', 'data-capsule-graph-choice', 'aria-pressed', 'input.value', 'row.revision', '从已保存的图修订打包'):
        assert token in body, token
    assert 'remote.' not in body
    assert 'runQuery("analysis.list")' in _function_prefix('loadCapsules')
    assert 'runQuery("analysis.show", {revision, graph_inputs:true})' in _function_prefix('chooseCapsuleGraph')
    assert 'data-capsule-graph-choice="${esc(row.revision)}"' in body
    assert '$("#capsule-local-inputs").checked, capsulePage.inputDigest)' in _function_prefix('buildCapsule')
    assert 'Build from a saved revision' in HTML
    files = _function_prefix("showCapsuleFiles")
    assert 'personalFiles($("#capsule-graph-files"), "graph", openPersonalGraph)' in files
    assert 'personalFiles($("#capsule-files"), "capsule"' in files
    assert 'showCapsuleFiles()' in _function_prefix("loadCapsulesPage")
    assert '"~/graphs" : "~/capsules"' in _function_prefix("personalFiles")
    assert 'analysis.submit' not in _function_prefix('openPersonalCapsule')


def test_admin_and_ordinary_accounts_both_use_personal_analysis_history():
    body = _function_prefix("renderCapsulePool")
    assert 'targetRootCanAdmin' not in body and 'remote.' not in body
    assert '仅显示你自己的胶囊和运行记录' in body and 'Only your capsules and runs' in body
    assert 'graphs.get(revision)' in body and 'runs.length' in body


def test_review_stays_on_current_service_without_delegated_execution():
    for token in (
        'remote.install', 'remote.build-capsule', 'remote.remove-capsule',
        'remote.deploy-plan', 'remote.deploy-assets', 'remote.uninstall-slot',
        'remote.uninstall-library', 'remote.inventory', 'remote.show',
    ):
        assert token not in APP, token
    run_body = _function_prefix("runCapsule")
    assert 'run-target' not in run_body and 'selectedRunTarget' not in APP
    assert 'runCapsuleInFlight' in run_body and 'openCapsuleReview(id)' in run_body
    assert 'hasCommand("analysis.submit")' in run_body
    assert 'runQuery("analysis.submit"' not in run_body
    review = _function_prefix("openCapsuleReview")
    assert 'await enterCanvas()' in review and 'if (!visible()) return' in review
    assert 'canvasRuns.open(() => visible() && current(), id, capsule.revision' in review
    entry = _function_prefix("enterCanvas")
    assert 'epoch === state.sessionEpoch' in entry and 'visit === state.routeEpoch' in entry
    assert 'capsule-build-target' not in APP
    assert not re.search(r'(?:runQuery|executeCommand)\("remote\.', APP)
    assert 'remote-capsule-rows' not in APP
    browse = _function_prefix("chooseServerInput")
    assert 'api("/api/files?"' in browse and 'params.set("personal","true")' in browse
    assert 'target:' not in browse and 'remote.' not in browse


def test_asset_plans_are_generated_by_admin_from_installed_identities_and_rechecked():
    managed = APP.split("const managedAssets = (() => {", 1)[1].split("})();", 1)[0]
    for expected in (
        'canManageAccounts() && hasCommand("asset.inventory")',
        'runQuery("analysis.discover")',
        'runQuery("asset.generate", {library:row.name, version:row.version, operators:selectedAssetOperators()})',
        'plan_id:item.plan_id, content_sha256:item.content_sha256',
        'runQuery("asset.deploy", {...fields(plan), confirm:action === "confirm"})',
        'result.content_sha256 !== plan.content_sha256 || result.plan_id !== plan.plan_id',
        'result.dry_run !== (action === "preview")',
    ):
        assert expected in managed
    for retired in ('openAssetPlanEditor(', 'uploadAssetPlanFromFile(', '/api/asset-plans/save',
                    'remote.deploy-plan', 'runQuery("asset.resolve"', 'runQuery("asset.add"'):
        assert retired not in APP
    for element in ("asset-upload-submit", "asset-resolve-capsule", "asset-plan-save"):
        assert f'id="{element}"' not in HTML


def test_remote_task_copy_no_longer_claims_all_accounts_or_fake_sharing():
    # Receipt labels must not use stale remote management families.
    for token in ('远端构建胶囊', '远端部署计划', '远端卸载槽位', '远端卸载算子库', 'Build remote capsule', 'Deploy plan to remote'):
        assert token not in APP, token
    assert '所有远端账户' not in HTML
    assert '所有账户的回执' not in HTML
    assert '目标根' not in HTML
    assert '旧根' not in HTML


def test_capsule_pool_never_deletes_a_different_store_and_verifies_by_frozen_id():
    render = _function_prefix("renderCapsulePool")
    assert 'data-capsule-remove' not in APP and 'runQuery("capsule.remove"' not in APP
    assert 'data-capsule-open=' in render and 'data-capsule=' in render
    body = _function_prefix("verifyCapsule")
    assert 'runQuery("analysis.preview", {capsule:id, expanded:true})' in body
    assert 'await verifyFrozenDocumentation(data)' in body
    assert 'data.capsule_id !== id' in body and 'data.revision !== row.revision' in body
    assert 'data.sent !== false' in body and 'detail !== capsulePage.detail' in body
