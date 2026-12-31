"""The single directory policy used by Python launchers and the desktop host.

Resolution is read-only. Relative profile overrides are anchored to the user's
home, never cwd or the executable directory. The default remains independent of checkout and executable location.
"""
from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class StudioProfile:
    profile_dir: Path | None
    workspace: Path
    data_dir: Path
    profile_id: str | None = None

    def as_dict(self):
        return {"profile_dir": str(self.profile_dir) if self.profile_dir else None,
                "workspace": str(self.workspace), "data_dir": str(self.data_dir),
                "registry": str(self.data_dir / "workflows/registry.json")}


def resolve_profile(code_root, *, profile_dir=None, workspace=None, data_dir=None,
                    environ=None, home=None):
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    code_root, home = Path(code_root).resolve(), home.resolve()

    # Setup-created installations own their profile. This marker contains only
    # a product name and random identity, never a developer path or migrated registry.
    from operonsi.installation import home_root, isolated_root, profile_id, profile_namespace, workspace_root
    installation = isolated_root(code_root)
    if installation is not None:
        base = home_root(installation) or home
        identity = profile_id(installation)
        profile = base / profile_namespace(installation) / 'profiles' / identity
        owned_workspace = workspace_root(installation) or (profile / 'workspace')
        data = owned_workspace / '.studio'
        if ((workspace is not None and Path(workspace).resolve() != owned_workspace.resolve()) or
                (data_dir is not None and Path(data_dir).resolve() != data.resolve()) or
                (profile_dir is not None and Path(profile_dir).resolve() != profile.resolve())):
            raise ValueError('This installation uses its own profile. Import workflows into the new profile instead of attaching an old registry.')
        return StudioProfile(profile, owned_workspace, data, identity)

    def expand(value, base):
        text = os.path.expandvars(str(value))
        if text == "~":
            return home
        if text.startswith(("~/", "~\\")):
            text = str(home / text[2:])
        return (base / text).resolve()

    override = profile_dir or env.get("OPERONSI_STUDIO_HOME")
    workspace_data = data_dir or env.get("OPERONSI_STUDIO_DATA")
    if workspace is not None:
        if profile_dir is not None:
            raise ValueError("--workspace 与 --profile-dir 不能同时使用。")
        root = expand(workspace, code_root)
        data = expand(workspace_data or ".studio", root)
        if not data.is_relative_to(root):
            raise ValueError("--data-dir 必须位于 --workspace 内。")
        return StudioProfile(None, root, data)
    if workspace_data is not None:
        raise ValueError("OPERONSI_STUDIO_DATA / --data-dir requires --workspace; use OPERONSI_STUDIO_HOME / --profile-dir for a shared profile.")
    profile = expand(override or ".operonsi/studio", home)
    return StudioProfile(profile, profile / "workspace", profile / "workspace/.studio")



def upload_limit_from_env():
    """Optional explicit limit shared by both launchers; unset/zero is unlimited."""
    raw = os.environ.get("OPERONSI_STUDIO_MAX_UPLOAD_MB", "0")
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("OPERONSI_STUDIO_MAX_UPLOAD_MB must be a non-negative integer (MiB)") from exc
    if value < 0:
        raise ValueError("OPERONSI_STUDIO_MAX_UPLOAD_MB must be a non-negative integer (MiB)")
    return value * 1024**2 if value else None


def resolve_frontend(code_root, frontend=None):
    """The directory that actually serves the built studio.

    A packaged install keeps the bundle in ``frontend/`` (the build copies
    ``frontend/dist`` there); a development checkout keeps the Vite output in
    ``frontend/dist`` next to the unbundled ``frontend/index.html``.  Accept a
    directory only when it carries both the entry page and the hashed assets, so
    an unbundled source tree is never mistaken for a servable bundle.
    """
    candidates = []
    if frontend is not None:
        candidates.append(Path(frontend))
    candidates.append(Path(code_root) / 'frontend/dist')
    candidates.append(Path(code_root) / 'frontend')
    for candidate in candidates:
        if (candidate / 'index.html').is_file() and (candidate / 'assets').is_dir():
            return candidate.resolve()
    if frontend is not None:
        return Path(frontend).resolve()
    return (Path(code_root) / 'frontend/dist').resolve()

def make_settings(code_root, frontend=None, *, desktop=False, profile_dir=None,
                  workspace=None, data_dir=None, allow_remote=False):
    from .access import load_allowed_origins
    from .service import Settings
    profile = resolve_profile(code_root, profile_dir=profile_dir, workspace=workspace, data_dir=data_dir)
    profile.data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(profile.data_dir / "matplotlib")
    from operonsi.installation import library_root as _library_root
    return Settings(profile.workspace, profile.data_dir, resolve_frontend(code_root, frontend),
                    library_root=_library_root(code_root),
                    max_upload=upload_limit_from_env(),
                    code_root=Path(code_root).resolve(), desktop=desktop, profile=profile.as_dict(),
                    builtin_routes=True, manifest_only_registry=True,
                    allowed_origins=load_allowed_origins(profile.data_dir),
                    allow_remote=allow_remote)
