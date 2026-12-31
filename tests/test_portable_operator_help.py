"""Portable operator help and declared identities under docs/protocol/operator.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile

import httpx
import pytest

from operonsi import _form_info
from operonsi.libraries.package import canonical_json_bytes, wheel_filename
from scripts import build_matrix_library as matrix, build_official_library as seed, build_spatial_library as spatial
from scripts import build_statistics_library as stats
from scripts.build_operator_runtime import runtime_declaration
from scripts import build_classification_library as classification, build_partition_library as partition
from scripts import build_influence_library as influence
from scripts import build_agreement_library as agreement
from scripts import build_calibration_library as calibration
from scripts import build_grayscale_library as grayscale
from scripts import build_similarity_library as similarity
from scripts import build_partial_library as partial
from scripts import build_probability_library as probability
from scripts import build_posthoc_library as posthoc
from scripts import build_binomial_library as binomial
from scripts import build_alignment_library as alignment
from scripts import build_annotation_library as annotation
from scripts import build_glm_library as glm
from scripts import build_forecast_library as forecast
from scripts import build_association_library as association
from scripts import build_diagnostics_library as diagnostics
from scripts import build_twosample_library as twosample
from test_codex_library_graph_live import RELEASE, _application, _change
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import _login, _release_sums
from test_codex_queue_live import _select
from test_codex_sync_recovery_live import _tables
from test_portable_reader_inventory import _identity
from test_supplied_library_live import _execute


def _digest(value):
    return sha256(canonical_json_bytes(value)).hexdigest()


def _install(app):
    folder = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).resolve().parent
    sums = _release_sums(folder)
    wheels, pins = {}, {}
    libraries = [seed.LIBRARY, spatial.LIBRARY]
    counts = {"operonsi-seed": 14, "operonsi-spatial": 6, "tables": 4}
    versions = [(dict(stats.LIBRARY, version=v), len(methods)) for v, methods in stats.MEMBERS.items()]
    for library, number in [(matrix.LIBRARY, 5), (partition.LIBRARY, 8), (classification.LIBRARY, 7),
                            (influence.LIBRARY, 8), (twosample.LIBRARY, 4), (association.LIBRARY, 5),
                            (diagnostics.LIBRARY, 4), (agreement.LIBRARY, 5), (calibration.LIBRARY, 3),
                            (grayscale.LIBRARY, 1), (similarity.LIBRARY, 1), (partial.LIBRARY, 1),
                            (probability.LIBRARY, 3), (posthoc.LIBRARY, 2), (binomial.LIBRARY, 1),
                            (alignment.LIBRARY, 1), (annotation.LIBRARY, 1), (glm.LIBRARY, 4),
                            (forecast.LIBRARY, 5), *versions]:
        wheel = wheel_filename(library["name"], library["version"])
        if wheel in sums or (folder / wheel).exists():
            assert library["name"] not in counts
            libraries.append(library)
            counts[library["name"]] = number
    for library in libraries:
        name, version = library["name"], library["version"]
        wheel = folder / wheel_filename(name, version)
        proof = seed.inspect_wheel(wheel, index=None)
        assert proof["sha256"] == sums[wheel.name]
        installed = _change(app, "install", "--file", str(wheel))
        assert (installed["name"], installed["version"], installed["digest"]) == (name, version, proof["sha256"])
        wheels[wheel.name] = proof["sha256"]
        pins[name, version] = proof["operators"]

    tables = folder / f"operonsi_table_library-{RELEASE}-py3-none-any.whl"
    _tables(app, "install")
    wheels[tables.name] = sums[tables.name]
    pins["tables", RELEASE] = {}
    with ZipFile(tables) as bundle:
        for path in bundle.namelist():
            if path.endswith("/operator.json"):
                meta = json.loads(bundle.read(path))
                assert _identity(meta)[:2] == ("tables", RELEASE)
                source = bundle.read(path.removesuffix("json") + "py")
                pins["tables", RELEASE][meta["operator_id"]] = [_digest(meta), sha256(source).hexdigest()]
    assert {name: len(rows) for (name, _), rows in pins.items()} == counts
    return wheels, pins


def _review(app, web, operator, analysis, pins):
    terms = _form_info.catalog()
    found_keys, rows, discovery = set(), [], {}
    for (library, version), expected in pins.items():
        # Scoped discovery omits the historical source index.
        filters = dict(library_id=library, library_version=version)
        result = app.call("analysis", "discover", "--library-id", library, "--library-version", version)
        assert result == _execute(web, "analysis.discover", **filters) == _payload(analysis("discover", **filters))
        assert result["form_info"] == terms and "official_catalog" not in result
        assert not result.get("ambiguous_operators") and not result.get("unsupported_operators")
        assert sorted(_identity(m) for m in result["operators"]) == sorted((library, version, k) for k in expected)
        discovery[library] = _digest(result)
        for meta, description in zip(result["operators"], result["operator_descriptions"], strict=True):
            name = meta["operator_id"]
            args = dict(library=library, library_version=version, operator_id=name)
            row = app.call("operator", "show", "--library", library, "--library-version", version, "--operator-id", name)
            http = _execute(web, "operator.show", **args)
            mcp = _payload(operator("show", **args))
            assert row == http == mcp
            assert _identity(row) == _identity(description) == _identity(meta)
            assert row["declaration"] == meta and row["parameters"] == meta["parameters"]
            assert row["form_counts"] == description["form_counts"] == {
                k: list(meta[k].values()).count("form") for k in ("inputs", "outputs")}
            assert _digest(meta) == expected[name][0]
            required = runtime_declaration()
            assert meta["python_runtime"] == required["python_runtime"]
            assert required["assets"][0] in meta["assets"] and required["environment"][0] in meta["environment"]
            keys = set()
            if "form" in (*meta["inputs"].values(), *meta["outputs"].values()):
                help_text = row["form_info"]
                assert help_text == description["form_info"] and help_text.keys() == {"zh", "en"}
                assert re.search(r"[\u4e00-\u9fff]", help_text["zh"]) and re.search("[A-Za-z]", help_text["en"])
                keys, english = (set(re.findall(r"(?<![A-Za-z_])info\.([a-z][a-z0-9_]*)", help_text[lang]))
                                 for lang in ("zh", "en"))
                assert keys == english and "missing_code" in keys and keys <= terms.keys()
                found_keys.update(keys)
            else:
                assert "form_info" not in row and "form_info" not in description
            rows.append(dict(detail=row, keywords=sorted(keys), metadata_sha256=expected[name][0],
                             source_sha256=expected[name][1], sha256=dict(cli=_digest(row), http=_digest(http),
                                                                          codex_mcp=_digest(mcp))))
    assert len(rows) == sum(map(len, pins.values())) and all(r["keywords"] for r in rows)
    assert found_keys == terms.keys()
    return dict(operators=rows, discovery_sha256=discovery, form_info=terms, form_info_sha256=_digest(terms))


@native_client
@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE"), reason="Requires the portable archive and wheels")
def test_portable_operator_help_on_all_interfaces(tmp_path, record_property):
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    wheels, pins = _install(app)
    with app.serve() as owner, httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as alice:
        _login(owner, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        build = owner.get("/api/status").raise_for_status().json()["product"]["build"]
        if expected := os.getenv("OPERONSI_TEST_CANVAS_BUILD"):
            assert build == int(expected)
        config, key = _select(app.call, owner, "operator.show,analysis.discover")
        try:
            with (_codex(config, tmp_path / "operator", family="operator") as (tools, operator),
                  _codex(config, tmp_path / "analysis") as (other, analysis)):
                assert set(tools) == set(other) == {"operator__show", "analysis__discover"}
                proof = _review(app, alice, operator, analysis, pins)
        finally:
            app.call("mcp-token", "revoke", key)
        assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401
    app.call("logout")
    record_property("operator_help", json.dumps(dict(
        acceptance=False, build=build, package=app.proof, wheels=wheels, **proof), ensure_ascii=False))
