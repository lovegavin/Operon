"""Check live session changes under docs/protocol/identity.md and security.md."""

from pathlib import Path

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_i18n_switch_runtime import I18N


SECURITY = I18N + Path(__file__).with_name("studio_i18n_logout_security_runtime.mjs").read_text(encoding="utf-8")


@pytest.mark.parametrize(("live_studio", "kind"), [
    (SECURITY + f'\nawait personalCredentials("{kind}");', kind) for kind in ("api", "mcp")
], ids=["api", "mcp"], indirect=["live_studio"])
def test_studio_i18n_logout_security_runtime(live_studio, kind):
    observed = live_studio[0].get(timeout=90)
    assert observed == {"kind": kind, "account": "alice", "active": True}, observed


@pytest.mark.parametrize(("live_studio", "demote"), [
    (SECURITY + "\nawait retireAdminReplies(true);", True),
    (SECURITY + "\nawait retireAdminReplies(false);", False),
], ids=["demote", "switch-admin"], indirect=["live_studio"])
def test_late_profile_account_list_and_confirmed_password_reset_lose_authority(live_studio, demote):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=45) == {"probe": "promote"}
    owner, = accounts.list(only="owner")
    accounts.set_role(owner, "alice", "admin")
    resume.set()
    if demote:
        assert observations.get(timeout=45) == {"probe": "demote"}
        accounts.set_role(owner, "alice", "user")
        resume.set()
    result = observations.get(timeout=45)
    assert result == {"account": "alice" if demote else "owner", "demote": demote, "latePassword": False}, result
