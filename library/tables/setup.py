"""Render the reviewed operator descriptions at build time (docs/protocol/operator-library.md)."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist


def descriptions(version):
    # An exported source distribution can build offline from the same checked inputs.
    cache = Path("_descriptions.json")
    if cache.is_file() and Path("PKG-INFO").is_file():
        snapshot = json.loads(cache.read_bytes())
        if snapshot["version"] != version or snapshot["files"] != input_digests():
            raise ValueError("Table source distribution does not match the reviewed files")
        return snapshot["descriptions"]
    root = Path(os.environ.get("OPERON_TABLE_BUILD_ROOT", Path(__file__).resolve().parents[2]))
    if not (root / "operon/capsules/documentation.py").is_file():
        raise ValueError("Build from the Operon checkout or set OPERON_TABLE_BUILD_ROOT to its root")
    sys.path.insert(0, str(root))
    from operon.table_wheel import reviewed_descriptions

    return reviewed_descriptions(operator_files(), version)


def operator_files():
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    patterns = project["tool"]["setuptools"]["package-data"]["library.tables"]
    return {path.as_posix(): path.read_bytes() for pattern in patterns for path in Path().glob(pattern)}


def input_digests():
    return {path: sha256(data).hexdigest() for path, data in operator_files().items()}


class SourceDistribution(sdist):
    def make_release_tree(self, base_dir, files):
        super().make_release_tree(base_dir, files)
        version = self.distribution.get_version()
        snapshot = {"version": version, "descriptions": descriptions(version), "files": input_digests()}
        (Path(base_dir) / "_descriptions.json").write_bytes(json.dumps(snapshot, sort_keys=True).encode())


class TableBuild(build_py):
    def find_package_modules(self, package, package_dir):
        # The package root holds only build machinery. Operators are explicit package data.
        return []

    def run(self):
        super().run()
        destination = Path(self.build_lib) / "library/tables"
        rendered = descriptions(self.distribution.get_version())
        if rendered.keys() != {path.parent.name for path in destination.glob("*/operator.json")}:
            raise ValueError("Mismatched operator descriptions")
        for name, text in rendered.items():
            (destination / name / "operator.md").write_bytes(text.encode("utf-8"))


# Keep generated Markdown and stale files from previous builds out of the source tree.
with tempfile.TemporaryDirectory() as staging:
    setup(cmdclass={"build_py": TableBuild, "sdist": SourceDistribution},
          options={"build": {"build_base": staging}})
