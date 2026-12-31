"""entry_file_pin keeps pinned seed files and generated asset plans coherent.

The generated-plan constants below were captured from the untouched worktree
before the seed regeneration.  They deliberately pin the narrow projection:
only the declared operator files and the four affected union slots change.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

from operonsi.assets.canonical import canonical_bytes
from operonsi.assets.errors import AssetError
from operonsi.assets.plan import _resource_entry, validate_plan

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "library" / "seed"
STEPS = SEED / "src" / "task" / "step" / "steps"
RESOURCE_FILE = STEPS / "resources.json"
UNION_FILE = SEED / "asset-plan.json"

VALID_DIGEST = "a" * 64
VALID_URL = "https://example.invalid/demo.bin"

PINNED_FILES = {
    "colabfold": (
        "colabfold-1.6.3-py3-none-any.whl",
        "https://files.pythonhosted.org/packages/3f/bb/915b13ad2b9e8cd31e07f980d7b0095ef9d801ff510a9c2fe60299220258/colabfold-1.6.3-py3-none-any.whl",
        84890,
        "0f632a456c29d72600cb3f578b6585c1b25d1ab60ca95a463dd3a76b793347a4",
    ),
    "prodigal": (
        "prodigal.linux",
        "https://github.com/hyattpd/Prodigal/releases/download/v2.6.3/prodigal.linux",
        13599280,
        "80a3d7acb08ba9f63dde6b6ef4e95ec356128ac355f36960ea722f381150f246",
    ),
    "alphafold2_code": (
        "v2.3.1.tar.gz",
        "https://github.com/google-deepmind/alphafold/archive/refs/tags/v2.3.1.tar.gz",
        16455925,
        "1161b2609fa896b16399b900ec2b813e5a0b363fe4e2b26bd826953ba234736a",
    ),
}

EXPECTED_ENTRY_BASENAMES = {
    "alphafold2": [
        "UniRef30_2023_02_hhsuite.tar.gz",
        "alphafold_params_2022-12-06.tar",
        "bfd-first_non_consensus_sequences.fasta.gz",
        "mgy_clusters.fa.gz",
        "pdb70_from_mmcif_latest.tar.gz",
        "pdb_seqres.txt.gz",
        "uniprot_sprot.fasta.gz",
        "uniref90.fasta.gz",
    ],
    "alphafold2_code": ["v2.3.1.tar.gz"],
    "amrfinder": ["AMR.LIB", "AMRProt-mutation.tsv", "AMRProt.fa", "AMR_CDS.fa", "version.txt"],
    "antifold": ["model.pt"],
    "antismash": ["Resfams.hmm.gz", "TIGRFam.hmm.gz", "mite_1.3.tar.xz"],
    "boltz": ["boltz1_conf.ckpt", "ccd.pkl"],
    "ccd": ["components.cif"],
    "colabfold": ["colabfold-1.6.3-py3-none-any.whl"],
    "colabfold_msa": ["colabfold_envdb_202108.tar.gz", "uniref30_2302.tar.gz"],
    "esm2": ["esm2_t6_8M_UR50D-contact-regression.pt", "esm2_t6_8M_UR50D.pt"],
    "esmfold": ["esmfold_3B_v1.pt"],
    "ligandmpnn": ["ligandmpnn_v_32_010_25.pt"],
    "openfold": ["finetuning_2.pt"],
    "pfam": ["Pfam-A.hmm.gz"],
    "prodigal": ["prodigal.linux"],
    "proteinmpnn": ["protein_mpnn_run.py", "v_48_020.pt"],
    "rfam": ["Rfam.cm.gz"],
    "rfdiffusion": ["Base_ckpt.pt", "Complex_beta_ckpt.pt"],
    "vina": ["vina_1.2.5_linux_x86_64"],
    "weights-model-2052170b": ["model.pt"],
}

CHANGED_OPERATOR_PLANS = {
    "alphafold2_batch_predict.asset-plan.json": "b35a7cc3b354948948c6582db42c065216b0015ed958f13f2244fcadf77c6471",
    "alphafold2_msa_search.asset-plan.json": "4ba25f5db922cfe37001c9d7756c225580f6d2dd7f4562d20da745c22751b6e7",
    "alphafold2_predict.asset-plan.json": "59ac886c320df80bb60bafc31978bb9518bcb193d70b7b3a29e9d5715bb2d9b2",
    "alphafold2_rank_models.asset-plan.json": "540239a031c5cdc78d230f13cc67a07d08212c39134313a25c0434f6161ad3d0",
    "antismash_bgc.asset-plan.json": "d3514fa021140febdad1df60a259e0b85ff1a668b4a229effc6282cc89023f4b",
    "colabfold_predict.asset-plan.json": "9427fd0db89d9e6479bea48f97494113ca889dcf91ba388769ee775c397751df",
    "prodigal_genes.asset-plan.json": "5a9a4fed0b74b006b434a187718765103b94f34f0c6a8e73c491181b2f543a10",
    "structure_dssp_segments.asset-plan.json": "9d1139913e5c40cba0ff8cb951a13165b7f6d5118e0f82d5f388dd854dea8840",
}

# sha256(name + b"\0" + bytes + b"\0") over the 1071 other operator files.
UNCHANGED_OPERATOR_PLAN_AGGREGATE = (
    "783792503e7313df4893124c8f81d5ad720e1dc82ec34ab608ca26e17ab60b5f"
)


def _resource(**overrides):
    resource = {
        "id": "demo",
        "entry_file_pin": True,
        "downloads": [
            {"url": VALID_URL, "bytes": 123, "sha256": VALID_DIGEST},
        ],
    }
    resource.update(overrides)
    return resource


def _pinned_download(**overrides):
    download = {"url": VALID_URL, "bytes": 123, "sha256": VALID_DIGEST}
    download.update(overrides)
    return download


def _seed_resources():
    document = json.loads(RESOURCE_FILE.read_text(encoding="utf-8"))
    return {item["id"]: item for item in document["resources"]}


def _source_basenames(entry):
    names = set()
    for source in entry.get("sources", []):
        names.add(urlparse(source["url"]).path.rstrip("/").rsplit("/", 1)[-1])
    return sorted(names)


def test_pinned_single_http_source_copies_exact_identity():
    resource = _resource()
    entry = _resource_entry(resource)

    assert entry["size"] == 123
    assert type(entry["size"]) is int
    assert entry["sha256"] == VALID_DIGEST
    assert entry["sources"] == [
        {"kind": "http", "url": VALID_URL, "size": 123, "sha256": VALID_DIGEST}
    ]
    assert "entry_file_pin" not in entry
    assert "requires" not in entry
    assert set(entry) == {
        "id", "version", "kind", "platform", "unpack", "sources", "size", "sha256"
    }


def test_pinned_accepts_deduplicated_sources():
    duplicate = _pinned_download()
    entry = _resource_entry(_resource(downloads=[duplicate, dict(duplicate)]))
    assert entry["size"] == 123
    assert len(entry["sources"]) == 1

    repeated_in_list = _pinned_download(url=[VALID_URL, VALID_URL])
    entry = _resource_entry(_resource(downloads=[repeated_in_list]))
    assert entry["size"] == 123
    assert len(entry["sources"]) == 1


def test_unflagged_single_http_source_is_not_promoted_and_keeps_requires():
    git_url = "https://example.invalid/demo.git"
    resource = {
        "id": "demo",
        "downloads": [
            _pinned_download(),
            {"git": {"url": git_url, "branch": "main"}},
        ],
    }
    entry = _resource_entry(resource)

    assert "size" not in entry
    assert "sha256" not in entry
    assert entry["sources"][0]["size"] == 123
    assert entry["sources"][0]["sha256"] == VALID_DIGEST
    assert entry["requires"] == [{"kind": "git", "url": git_url}]


def test_unflagged_legacy_output_is_unchanged_golden():
    """This is the old permissive shape; only pins opt into the new checks."""

    resource = {
        "id": "legacy",
        "url": "https://example.invalid/page",
        "downloads": [
            {
                "url": [
                    "https://example.invalid/a.tar",
                    "https://example.invalid/a.tar",
                    "ftp://ignored.invalid/x",
                ],
                "bytes": True,
                "sha256": "ABC",
            },
            {"url": "https://example.invalid/b.bin", "bytes": 5, "sha256": "b" * 64},
            {
                "git": {"url": "https://example.invalid/repo.git"},
                "branch": "main",
                "after": [{"command": ["make"]}],
            },
        ],
    }
    entry = _resource_entry(resource)
    assert entry == {
        "id": "legacy",
        "version": entry["version"],
        "kind": "resource",
        "platform": "any",
        "unpack": "none",
        "sources": [
            {
                "kind": "http",
                "url": "https://example.invalid/a.tar",
                "size": True,
                "sha256": "ABC",
            },
            {
                "kind": "http",
                "url": "https://example.invalid/b.bin",
                "size": 5,
                "sha256": "b" * 64,
            },
        ],
        "requires": [{"kind": "git", "url": "https://example.invalid/repo.git"}],
    }
    assert entry["sources"][0]["size"] is True


@pytest.mark.parametrize(
    ("downloads", "page"),
    [
        ([_pinned_download(url=["https://a.invalid/x", "https://b.invalid/y"])], None),
        [
            {"url": "https://a.invalid/x", "bytes": 1, "sha256": "a" * 64},
            {"url": "https://b.invalid/y", "bytes": 2, "sha256": "b" * 64},
        ],
        ([_pinned_download(), {"git": {"url": "https://example.invalid/repo.git"}}], None),
        ([{"git": {"url": "https://example.invalid/repo.git"}}], "https://example.invalid/page"),
        ([], "https://example.invalid/page"),
        ([], None),
    ],
    ids=["url-list-two-sources", "two-downloads", "git-requirement",
         "git-page-only", "page-only-fallback", "no-source"],
)
def test_entry_file_pin_rejects_invalid_source_shapes(downloads, page):
    resource = _resource(downloads=downloads)
    if page is not None:
        resource["url"] = page
    with pytest.raises(AssetError, match="entry_file_pin"):
        _resource_entry(resource)


@pytest.mark.parametrize(
    "download",
    [
        {"url": VALID_URL, "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": None, "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": True, "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": False, "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": -1, "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": 1.0, "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": "1", "sha256": VALID_DIGEST},
        {"url": VALID_URL, "bytes": [], "sha256": VALID_DIGEST},
    ],
    ids=["missing", "null", "true", "false", "negative", "float", "string", "list"],
)
def test_entry_file_pin_rejects_invalid_sizes(download):
    with pytest.raises(AssetError, match="entry_file_pin"):
        _resource_entry(_resource(downloads=[download]))


@pytest.mark.parametrize(
    "sha256",
    [
        None,
        "A" * 64,
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "a" * 62 + "é",
        123,
    ],
    ids=["null", "uppercase", "short", "long", "nonhex", "non-ascii", "non-string"],
)
def test_entry_file_pin_rejects_invalid_digests(sha256):
    download = _pinned_download()
    if sha256 is None:
        del download["sha256"]
    else:
        download["sha256"] = sha256
    with pytest.raises(AssetError, match="entry_file_pin|sha256"):
        _resource_entry(_resource(downloads=[download]))


@pytest.mark.parametrize("flag", [False, None, 1, "true", []])
def test_entry_file_pin_must_be_literal_true(flag):
    resource = _resource()
    resource["entry_file_pin"] = flag
    with pytest.raises(AssetError, match="entry_file_pin"):
        _resource_entry(resource)


def test_seed_has_exactly_three_truthful_pinned_artifacts():
    resources = _seed_resources()
    assert len(resources) == 20
    assert {key for key, value in resources.items() if "entry_file_pin" in value} == set(PINNED_FILES)

    for resource_id, (filename, url, size, sha256) in PINNED_FILES.items():
        resource = resources[resource_id]
        assert resource["entry_file_pin"] is True
        assert resource["files"] == [filename]
        assert resource["expected_files"] == [filename]
        assert "link_only" not in resource
        assert len(resource["downloads"]) == 1
        download = resource["downloads"][0]
        assert download["url"] == url
        assert download["bytes"] == size
        assert type(download["bytes"]) is int
        assert download["sha256"] == sha256
        assert "git" not in download
        assert "after" not in download
        assert len(resource["units"]) == 1
        unit = resource["units"][0]
        assert unit["bytes"] == size
        assert unit["url"] == url
        assert unit["files"] == [filename]

        record_text = json.dumps(resource, ensure_ascii=False)
        for stale in (
            "colabfold/batch.py", "run_alphafold.py", "Makefile",
            "link_only", "placeholder",
        ):
            assert stale not in record_text


def test_alphafold2_multifile_bytes_and_sources_are_consistent():
    resource = _seed_resources()["alphafold2"]
    assert "entry_file_pin" not in resource
    assert resource["bytes"] == 220699090013
    assert resource["bytes"] == sum(unit["bytes"] for unit in resource["units"])
    assert resource["bytes"] == sum(resource["component_bytes"].values())
    assert resource["bytes"] == sum(
        download.get("bytes", 0) for download in resource["downloads"]
    )
    assert resource["component_bytes"]["pdb_seqres"] == 69077590

    seqres = next(
        download for download in resource["downloads"]
        if download.get("path") == "pdb_seqres/pdb_seqres.txt"
    )
    assert seqres["bytes"] == 69077590
    assert seqres["sha256"] == "169b626a45aaa58736c25785efe9b20764b2711edbfcb6f66449398c008f43fd"
    unit = next(unit for unit in resource["units"] if unit["name"] == "pdb_seqres")
    assert unit["bytes"] == 69077590

    entry = _resource_entry(resource)
    assert "size" not in entry
    assert "sha256" not in entry
    assert "entry_file_pin" not in entry
    assert len(entry["sources"]) == 8
    assert sum(source.get("size", 0) for source in entry["sources"]) == 220699090013
    seqres_source = next(
        source for source in entry["sources"]
        if source["url"].endswith("/pdb_seqres.txt.gz")
    )
    assert seqres_source["size"] == 69077590
    assert seqres_source["sha256"] == seqres["sha256"]


def _verify_archived_plan(document):
    # Preserve the historical digest assertion independently of current admission.
    body = {k: v for k, v in document.items() if k not in ("plan_id", "created_at")}
    assert hashlib.sha256(canonical_bytes(body)).hexdigest() == document["plan_id"]
    with pytest.raises(AssetError) as denied:
        validate_plan(document)
    assert denied.value.code == "asset_plan_read_only"


def test_seed_generated_union_has_only_four_affected_entries():
    union = json.loads(UNION_FILE.read_text(encoding="utf-8"))
    _verify_archived_plan(union)
    assert union["plan_id"] == "686bf54506adb08e79d0081013da899849826fb1ae6b0f0986dcc7d35939d88a"
    assert union["bytes_total"] == 30140095
    assert union["bytes_total"] == sum(entry.get("size", 0) for entry in union["entries"])
    assert len(union["entries"]) == 20
    assert len(union["operators"]) == 1079
    assert all("entry_file_pin" not in entry for entry in union["entries"])

    changed = {
        "ccd": "fa326f11e74a->071e55b85ba5",
        "alphafold2": "af0a17b840d8->d2cfeaefd358",
        "alphafold2_code": "33dc2c21e9fb->98abf13a871e",
        "colabfold": "3156d69df1d0->e5fa2db2097b",
        "prodigal": "529b40aa28bb->06bf2ac949a0",
    }
    entries = {entry["id"]: entry for entry in union["entries"]}
    for entry_id, transition in changed.items():
        old_version, new_version = transition.split("->")
        assert entries[entry_id]["version"] == new_version
        assert old_version != new_version

    assert sorted(entry_id for entry_id, entry in entries.items() if "size" in entry) == [
        "alphafold2_code", "colabfold", "prodigal"
    ]
    for entry_id in ("alphafold2_code", "colabfold", "prodigal"):
        filename, _url, size, sha256 = PINNED_FILES[entry_id]
        assert entries[entry_id]["size"] == size
        assert entries[entry_id]["sha256"] == sha256
        assert entries[entry_id]["sources"] == [
            {"kind": "http", "url": _url, "size": size, "sha256": sha256}
        ]
        assert filename in _source_basenames(entries[entry_id])
    assert "size" not in entries["alphafold2"]
    assert "sha256" not in entries["alphafold2"]
    assert entries["ccd"]["version"] == "071e55b85ba5"
    assert entries["ccd"]["sources"] == [{
        "kind": "http",
        "url": "https://files.wwpdb.org/pub/pdb/data/monomers/components.cif",
        "size": 530201466,
        "sha256": "5de4eac252d7c75ee031de4ebb116dcb8ead033187314e8e25f6604e0ae18311",
    }]
    assert "size" not in entries["ccd"]

    refs = union["operators"]
    expected_ref_changes = {
        "alphafold2_batch_predict": ["alphafold2@any@d2cfeaefd358"],
        "alphafold2_msa_search": ["alphafold2@any@d2cfeaefd358"],
        "alphafold2_predict": [
            "alphafold2@any@d2cfeaefd358",
            "alphafold2_code@any@98abf13a871e",
        ],
        "alphafold2_rank_models": ["alphafold2@any@d2cfeaefd358"],
        "antismash_bgc": [
            "antismash@any@51449414b9bd",
            "pfam@any@40e769cf78f2",
            "prodigal@any@06bf2ac949a0",
        ],
        "colabfold_predict": [
            "alphafold2@any@d2cfeaefd358",
            "colabfold@any@e5fa2db2097b",
            "colabfold_msa@any@b623711c391b",
        ],
        "prodigal_genes": ["prodigal@any@06bf2ac949a0"],
        "structure_dssp_segments": ["ccd@any@071e55b85ba5"],
    }
    for operator_id, refs_for_operator in expected_ref_changes.items():
        assert refs[operator_id] == refs_for_operator
    assert not any("@any@af0a17b840d8" in ref for refs_for_operator in refs.values()
                   for ref in refs_for_operator)
    assert not any("@any@33dc2c21e9fb" in ref for refs_for_operator in refs.values()
                   for ref in refs_for_operator)
    assert not any("@any@3156d69df1d0" in ref for refs_for_operator in refs.values()
                   for ref in refs_for_operator)
    assert not any("@any@529b40aa28bb" in ref for refs_for_operator in refs.values()
                   for ref in refs_for_operator)
    assert not any("@any@fa326f11e74a" in ref for refs_for_operator in refs.values()
                   for ref in refs_for_operator)


def test_seed_generated_union_preserves_38_required_source_filenames():
    union = json.loads(UNION_FILE.read_text(encoding="utf-8"))
    actual = {entry["id"]: _source_basenames(entry) for entry in union["entries"]}
    assert len(actual) == 20
    assert actual == EXPECTED_ENTRY_BASENAMES
    assert sum(len(names) for names in actual.values()) == 38
    assert len({name for names in actual.values() for name in names}) == 37
    assert "colabfold/batch.py" not in {name for names in actual.values() for name in names}
    assert "run_alphafold.py" not in {name for names in actual.values() for name in names}
    assert "Makefile" not in {name for names in actual.values() for name in names}


def test_generated_operator_plans_change_in_only_eight_files():
    names = sorted(path.name for path in STEPS.glob("*.asset-plan.json"))
    assert len(names) == 1079
    assert set(CHANGED_OPERATOR_PLANS) <= set(names)

    digest = hashlib.sha256()
    for name in names:
        if name in CHANGED_OPERATOR_PLANS:
            continue
        payload = (STEPS / name).read_bytes()
        _verify_archived_plan(json.loads(payload))
        digest.update(name.encode())
        digest.update(b"\0")
        digest.update(payload)
        digest.update(b"\0")
    assert digest.hexdigest() == UNCHANGED_OPERATOR_PLAN_AGGREGATE

    for name, plan_id in CHANGED_OPERATOR_PLANS.items():
        document = json.loads((STEPS / name).read_text(encoding="utf-8"))
        assert document["plan_id"] == plan_id
        _verify_archived_plan(document)
