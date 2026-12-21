#!/usr/bin/env python3
"""Build the bundled reference slot package (python-1.0.0.opslot)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from operon.slots.package import build_slot_package


def main() -> int:
    source = ROOT / "slots" / "python"
    out = ROOT / ".release" / "python-1.0.0.opslot"
    out.parent.mkdir(parents=True, exist_ok=True)
    report = build_slot_package(source, out=out, force=True)
    print(f"built {report['path']} name={report['name']} version={report['version']} payload_digest={report['digest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
