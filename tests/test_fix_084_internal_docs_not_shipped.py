"""FIX-084: internal evidence directories must not ship in the release.

``docs/verification`` and ``docs/coverage`` record the development host's
absolute paths (datasets, interpreters, install roots). The portability audit
rejects them, but the packaging step copied ``docs`` wholesale and only dropped
``verification``, so any ``docs/coverage`` document failed the build with
``Developer paths in release``. Both directories are excluded now.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import package_release  # noqa: E402


def test_internal_evidence_directories_are_not_shipped():
    assert package_release._ignore_docs(None, ["verification", "coverage", "quickstart.md"]) == {
        "verification",
        "coverage",
    }


def test_product_documentation_stays():
    assert package_release._ignore_docs(
        None, ["quickstart.md", "OPERONSI_3_TEST_ACCEPTANCE.md", "rebranding.md"]
    ) == set()


def test_excluded_names_are_the_internal_ones():
    assert package_release.DOC_EXCLUDED == ("verification", "coverage")
