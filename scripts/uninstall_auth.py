"""Verify an Operon root administrator before the Windows uninstaller runs.

The helper receives the password on stdin (never as an argv value) and exits:

* 0  verified active account with role ``owner`` or ``admin``
* 10 invalid username/password
* 11 account disabled
* 12 account locked
* 13 authenticated, but not a root administrator
* 2  verification could not be performed

It is shipped inside each release and called only by ``Operon-uninstall.exe``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _role_is_admin(role: object) -> bool:
    return str(role or "").strip() in ("owner", "admin")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify an Operon root administrator")
    parser.add_argument("--root", required=True)
    parser.add_argument("--username", required=True)
    args = parser.parse_args()

    password = sys.stdin.buffer.readline().decode("utf-8", "replace").rstrip("\r\n")
    release_root = Path(__file__).resolve().parent.parent
    if str(release_root) not in sys.path:
        sys.path.insert(0, str(release_root))

    try:
        from operon import paths
        from operon.accounts import Accounts, AccountsError
    except Exception as error:  # pragma: no cover - only a broken install reaches this
        print("uninstall-auth: cannot load account verifier: %s" % (error,), file=sys.stderr)
        return 2

    try:
        root = Path(args.root).expanduser().resolve()
        accounts = Accounts(paths.data_dir(root), paths.secrets_dir(root))
        account = accounts.verify_password(args.username, password)
    except AccountsError as error:
        code = 10
        if error.code == "account_disabled":
            code = 11
        elif error.code == "account_locked":
            code = 12
        print("uninstall-auth: %s: %s" % (error.code, str(error)), file=sys.stderr)
        return code
    except Exception as error:
        print("uninstall-auth: verification failed: %s" % (error,), file=sys.stderr)
        return 2

    if not _role_is_admin(account.get("role")):
        print("uninstall-auth: account is not a root administrator", file=sys.stderr)
        return 13
    # Deliberately do not echo the password or any credential material.
    print("uninstall-auth: verified %s (%s)" % (account.get("username"), account.get("role")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
