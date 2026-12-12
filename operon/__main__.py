import os
import shutil
import sys
from pathlib import Path


def _clear_bytecode():
    """Drop stale bytecode left behind by an older installation."""
    root = Path(__file__).resolve().parent.parent
    for base in (root / "operon", root / "src", root / "operon_sdk",
                 root / "runtime" / "python" / "Lib" / "site-packages" / "operon_builtin_library"):
        if not base.is_dir():
            continue
        # rglob raises when a concurrent start removes a cache directory
        # between scandir and rmtree, so walk without aborting on OSError.
        for dirpath, dirnames, _ in os.walk(base, onerror=lambda error: None):
            if "__pycache__" in dirnames:
                dirnames.remove("__pycache__")
                shutil.rmtree(Path(dirpath) / "__pycache__", ignore_errors=True)


_clear_bytecode()

from .entry import main

if __name__ == "__main__":
    # ``python -m operon`` must propagate the command status (for example
    # ``selfcheck`` exits 2 when the installation is broken); the console
    # script wrapper already does this through setuptools.
    raise SystemExit(main())
