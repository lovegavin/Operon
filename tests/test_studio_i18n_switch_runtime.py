"""Exercise live language changes under docs/protocol/identity.md."""

from pathlib import Path

import pytest

from operonsi.version import PRODUCT
from test_studio_analysis_live import live_studio, studio_chrome


I18N = Path(__file__).with_name("studio_i18n_switch_runtime.mjs").read_text(encoding="utf-8")


@pytest.mark.parametrize("live_studio", [I18N + "\nawait switchProfile();"], indirect=True, ids=["profile"])
def test_studio_language_switch_rerenders_cached_snapshots_without_mixed_language(live_studio):
    result = live_studio[0].get(timeout=60)
    assert result == {"profile": "alice", "recovered": True, "revoked": True, "configsCleared": True}, result


@pytest.mark.parametrize("live_studio", [I18N + "\nawait switchStatus();"], indirect=True, ids=["status"])
def test_status_and_receipts_follow_current_locale_during_network_failures(live_studio):
    result = live_studio[0].get(timeout=60)
    assert result == {"version": PRODUCT, "recovered": True, "language": "zh"}, result


@pytest.mark.parametrize("live_studio", [I18N + "\nawait switchAccounts();"], indirect=True, ids=["accounts"])
def test_owner_prompts_and_new_user_rows_follow_the_account_language(live_studio):
    observations, _, accounts, _ = live_studio
    result = observations.get(timeout=60)
    assert result == {"created": ["new-en", "new-zh"]}, result
    for name in result["created"]:
        row, = accounts.list(only=name)
        assert row["role"] == "user" and not row.get("is_owner")
