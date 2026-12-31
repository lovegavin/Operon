"""Root removal authorization under docs/protocol/identity.md."""
from importlib.util import find_spec
from pathlib import Path

import pytest

from operonsi.authorization import AuthorizationError, allows_capability, require_admin

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("role,owner", [("admin", True), ("admin", False), ("user", False), ("owner", True)])
def test_no_application_identity_can_authorize_removal(role, owner):
    account = {"username": "person", "role": role, "is_owner": owner, "status": "active"}
    assert not allows_capability(account, "root.uninstall")
    with pytest.raises(AuthorizationError):
        require_admin(account, "root.uninstall")


def test_password_based_uninstall_helpers_retired():
    assert find_spec("operonsi.uninstall_auth") is None
    assert not (ROOT / "scripts/uninstall_auth.py").exists()
    assert "uninstall_auth.py" not in (ROOT / "scripts/package_release.py").read_text(encoding="utf-8")
    for folder in (ROOT / "scripts/windows_setup", ROOT / "installer"):
        for path in folder.iterdir():
            if path.suffix in {".cs", ".csproj", ".nsi"}:
                text = path.read_text(encoding="utf-8-sig")
                assert all(word not in text for word in (
                    "OwnerVerification", "uninstall_auth", "--verify-uninstall", "OPERONSI_UNINSTALL_PASSWORD"
                )), path


def test_retired_windows_uninstallers_cannot_start_a_removal_worker():
    legacy = (ROOT / "scripts/windows_setup/Uninstaller.cs").read_text(encoding="utf-8")
    assert "return 8;" in legacy and "uninstall.cmd" in legacy
    assert all(call not in legacy for call in ("Process.Start", ".Delete(", "runas"))
    setup = (ROOT / "installer/Program.cs").read_text(encoding="utf-8")
    assert setup.index('"--uninstall-worker"') < setup.index("return 8;") < setup.index("InstallFiles.EmbeddedSpec()")
    assert "engine.Uninstall(" not in setup and "ConfirmForceUninstall" not in setup
    engine = (ROOT / "installer/InstallEngine.cs").read_text(encoding="utf-8")
    assert "RemoveRootExceptWorkspace" not in engine and "UninstallManagedOnly" not in engine
    refusal = engine.split("internal InstallResult Uninstall(", 1)[1].split(";", 1)[0]
    assert "throw new InvalidDataException" in refusal and "uninstall.cmd" in refusal


def test_windows_installer_only_opens_local_removal_menu():
    setup = ROOT / "scripts/windows_setup"
    code = (setup / "StudioSetup.nsi").read_text(encoding="utf-8-sig").split("Function un.onInit")[1]
    assert code.index("Call un.CheckPath") < code.index("IfSilent cancelled") < code.index("ExecWait")
    assert 'CheckLocalFile "uninstall.cmd"' in code
    assert r'"$SYSDIR\cmd.exe" /D /V:OFF /C .\uninstall.cmd' in code
    assert "SetErrorLevel 8" in code
    for retired in ("Delete", "RMDir", "RemoveFiles", "--verify-uninstall", "OwnerVerification"):
        assert retired not in code
    assert "--verify-uninstall" not in (setup / "StudioLauncher.cs").read_text(encoding="utf-8-sig")
    builder = (ROOT / "scripts/build_studio_setup.py").read_text(encoding="utf-8-sig")
    assert "OwnerVerification" not in builder and "payload.nsh" not in builder
