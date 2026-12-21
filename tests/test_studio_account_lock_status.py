"""Studio account list must show the transient lock flag, not only status.

account.list keeps ``status='active'`` when an account is temporarily locked
(the row also carries ``locked=True``). The status column and row actions
must both follow that effective state until an owner unlocks the account.

The effective state is computed for every row, before the manager-only action
branch: ordinary accounts (and manager-denied callers) still need the label.
"""

from pathlib import Path


APP = Path(__file__).resolve().parents[1] / "src" / "web" / "v0" / "studio" / "app.js"


def _account_row_renderer(source: str) -> str:
    start = source.index('$("#account-rows").innerHTML = state.accounts.map((row) => {')
    end = source.index('}).join("");', start)
    return source[start:end]


def test_locked_flag_overrides_active_status_for_every_account_row() -> None:
    source = APP.read_text(encoding="utf-8")
    renderer = _account_row_renderer(source)
    before_manager = renderer.split("if (manager) {", 1)[0]

    assert 'const stateName = String(row.status || "").toLowerCase();' in before_manager
    assert 'const displayState = row.locked ? "locked" : stateName;' in before_manager
    assert '<td>${esc(accountStatusLabel(displayState))}</td>' in renderer
    assert 'if (!row.locked && stateName === "disabled") buttons.push' in renderer
    assert 'else if (!row.locked && stateName === "active") buttons.push' in renderer


def test_status_translations_cover_effective_locked_state() -> None:
    source = APP.read_text(encoding="utf-8")

    assert 'locked: L("已锁定", "Locked")' in source
