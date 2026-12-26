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
    assert 'id="run-target"' in HTML


def test_capsule_picker_reads_only_local_graphs_and_filters():
    body = _function_prefix("renderCapsuleGraphPicker")
    for token in ('state.graphs', 'data-capsule-graph-choice', 'aria-pressed', 'input.value', '本根'):
        assert token in body, token
    assert 'remote.' not in body
    assert 'runQuery("analysis.list")' in _function_prefix('loadCapsules')
    assert 'runQuery("analysis.show", {revision})' in _function_prefix('chooseCapsuleGraph')
    assert 'data-capsule-graph-choice="${esc(row.revision)}"' in body
    assert 'freezeStudioGraph(revision, raw)' in _function_prefix('buildCapsule')
    assert 'Search visible graphs on this root' in HTML
    assert '搜索本根可见图' in APP


def test_admin_and_ordinary_accounts_both_use_personal_analysis_history():
    body = _function_prefix("renderCapsulePool")
    assert 'targetRootCanAdmin' not in body and 'remote.' not in body
    assert '只列出当前账户' in body and 'Only this account' in body
    assert 'graphs.get(revision)' in body and 'runs.length' in body


def test_remote_management_is_removed_but_execution_selector_remains():
    for token in (
        'remote.install', 'remote.build-capsule', 'remote.remove-capsule',
        'remote.deploy-plan', 'remote.deploy-assets', 'remote.uninstall-slot',
        'remote.uninstall-library', 'remote.inventory', 'remote.show',
    ):
        assert token not in APP, token
    run_body = _function_prefix("runCapsule")
    assert 'run-target' in run_body and 'selectedRunTarget()?.local' in run_body
    assert 'runCapsuleInFlight' in run_body and 'openCapsuleAnalysis(id, true)' in run_body
    assert 'remote.run' not in run_body and 'run.run' not in run_body
    assert 'row.local === true' in _function_prefix('canRunAt')
    assert 'capsule-build-target' not in APP
    # The remote connection page survives; management targets do not.
    assert 'remote.list' in APP and 'remote.add' in APP
    assert 'remote-capsule-rows' not in APP
    assert '/api/asset-files' not in APP
    assert 'data-asset-resource-browse' not in APP


def test_asset_plan_can_manage_and_upload_are_local_and_permission_aware():
    open_body = _function_prefix("openAssetPlanEditor")
    assert 'plan.can_manage' in open_body
    assert 'assetPlanRowCanManage' in open_body
    assert 'targetRootCanAdmin("local")' in open_body
    upload_body = _function_prefix("uploadAssetPlanFromFile")
    assert '/api/asset-plans/save' in upload_body
    assert 'assetSavedTarget' not in upload_body
    assert 'asset-upload-target' not in upload_body
    deploy_body = _function_prefix("submitAssetDeploy")
    assert 'targetRootCanAdmin("local")' in deploy_body
    assert 'remote.deploy-plan' not in deploy_body
    assert 'remote.deploy-plan' not in APP
    assert 'targetRootCanAdmin("local")' in _function_prefix("runSavedAssetPlan")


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
