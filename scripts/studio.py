"""Retired Studio launch entry. See docs/protocol/remote-connection.md."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.getenv("OPERONSI_STUDIO_PORT", "8765")))
    parser.add_argument("--profile-dir", type=Path, help="Shared profile; relative paths are anchored to the user home")
    parser.add_argument("--workspace", type=Path, help="Explicit isolated workspace (disables legacy import)")
    parser.add_argument("--data-dir", type=Path, help="With --workspace only: data directory inside that workspace")
    parser.add_argument("--resolve-profile", action="store_true", help="Print resolved paths without starting or writing data")
    parser.add_argument("--frontend", type=Path, default=ROOT / "frontend/dist")
    args = parser.parse_args()
    if not args.resolve_profile:
        parser.error("Use the service URL or start the root locally with host serve.")
    from src.web.profile import resolve_profile
    options = dict(profile_dir=args.profile_dir, workspace=args.workspace, data_dir=args.data_dir)
    try:
        profile = resolve_profile(ROOT, **options)
    except ValueError as error:
        parser.error(str(error))
    import json
    print(json.dumps(profile.as_dict(), ensure_ascii=False))


if __name__ == "__main__":
    main()
