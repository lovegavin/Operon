"""Render the reviewed operator descriptions at build time (docs/protocol/operator-library.md)."""

from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tomllib
import zipfile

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
    root = Path(os.environ.get("OPERONSI_TABLE_BUILD_ROOT", Path(__file__).resolve().parents[2]))
    if not (root / "operonsi/capsules/documentation.py").is_file():
        raise ValueError("Build from the OperonSI checkout or set OPERONSI_TABLE_BUILD_ROOT to its root")
    sys.path.insert(0, str(root))
    from operonsi.assets.official import check_plan
    from operonsi.table_wheel import reviewed_descriptions

    files = operator_files()
    for name, raw in files.items():
        if name.endswith("/asset-plan.json"):
            check_plan(json.loads(raw))
    return reviewed_descriptions(files, version)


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


def normalize_wheel(path):
    # Keep the backend's own WHEEL header and all operator bytes. Only the distribution
    # metadata is written in host text mode by setuptools.
    with zipfile.ZipFile(path) as archive:
        members = {item.filename: archive.read(item) for item in archive.infolist()}
        if len(members) != len(archive.infolist()):
            raise ValueError("Duplicate table wheel member")
    metadata, = (key for key in members if key.endswith(".dist-info/METADATA"))
    record = metadata.removesuffix("METADATA") + "RECORD"
    with io.TextIOWrapper(io.BytesIO(members[metadata]), encoding="utf-8", newline=None) as stream:
        members[metadata] = stream.read().encode("utf-8")
    rows = io.StringIO()
    writer = csv.writer(rows, lineterminator="\n")
    for key, data in members.items():
        if key != record:
            digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode("ascii")
            writer.writerow([key, "sha256=" + digest, len(data)])
    writer.writerow([record, "", ""])
    members[record] = rows.getvalue().encode("utf-8")

    # Match the original tables 1.3.0 archive when no build epoch is supplied.
    epoch = max(315532800, int(os.environ.get("SOURCE_DATE_EPOCH", "1735689600")))
    timestamp = time.gmtime(epoch)[:6]
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        out = Path(folder) / path.name
        with zipfile.ZipFile(out, "x") as archive:
            for name, data in members.items():
                info = zipfile.ZipInfo(name, timestamp)
                info.create_system = 3
                info.external_attr = (0o100664 if name == record else 0o100644) << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        out.replace(path)


# Keep generated Markdown and stale files from previous builds out of the source tree.
with tempfile.TemporaryDirectory() as staging:
    distribution = setup(cmdclass={"build_py": TableBuild, "sdist": SourceDistribution},
                         options={"build": {"build_base": staging}})
    for command, _, filename in distribution.dist_files:
        if command == "bdist_wheel":
            normalize_wheel(Path(filename))
