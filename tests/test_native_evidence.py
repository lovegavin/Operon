"""The recorded native evidence must be reproducible from the committed tree.

The Windows writer reads the installer sources with UTF-8 BOM stripping
(``File.ReadAllText``); the Linux gate must hash the same bytes.  A BOM on
``InstallEngine.cs`` once made a green Windows run look stale here.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]


def _digest():
    digest = hashlib.sha256()
    for item in sorted((ROOT / "installer").glob("*.cs")) + sorted((ROOT / "installer").glob("*.csproj")):
        digest.update(item.name.encode())
        digest.update(item.read_text(encoding="utf-8-sig").replace("\r\n", "\n").encode())
    return digest.hexdigest()


def test_native_evidence_matches_the_committed_sources():
    record = ROOT / "tests" / "native_setup" / "last-run.json"
    data = json.loads(record.read_text(encoding="utf-8"))
    assert data["output"] == "PASS: 106 native installer checks"
    assert data["installer_sha256"] == _digest()
