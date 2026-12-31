"""Shared-mode dependency requirements must name the distribution, not the module."""

from operonsi.library_install import _shared_dependency_specs


def _d(ident, imports, deps, mode="shared"):
    return {
        "id": ident,
        "execution": {"mode": mode},
        "dependency_imports": imports,
        "dependencies": deps,
    }


def test_alias_resolves_distribution_names():
    specs = _shared_dependency_specs([
        _d("umap", ["umap"], ["umap-learn>=0.5"]),
        _d("rna", ["RNA"], ["ViennaRNA>=2.6"]),
        _d("bio", ["Bio"], ["biopython>=1.80"]),
        _d("esm", ["esm"], ["fair-esm>=2.0"]),
        _d("bed", ["bed_reader"], ["bed-reader>=1.3"]),
    ])
    assert specs["umap"] == "umap-learn>=0.5"
    assert specs["RNA"] == "ViennaRNA>=2.6"
    assert specs["Bio"] == "biopython>=1.80"
    assert specs["esm"] == "fair-esm>=2.0"
    assert specs["bed_reader"] == "bed-reader>=1.3"


def test_exact_and_module_fallback():
    specs = _shared_dependency_specs([
        _d("torchop", ["torch"], []),
        _d("sam", ["pysam"], ["pysam>=0.22"]),
    ])
    assert specs["torch"] == "torch"
    assert specs["pysam"] == "pysam>=0.22"


def test_alias_without_pinned_dependency():
    specs = _shared_dependency_specs([_d("umap2", ["umap"], [])])
    assert specs["umap"] == "umap-learn"


def test_skips_and_non_shared():
    specs = _shared_dependency_specs([
        _d("np", ["numpy"], []),
        _d("local", ["umap"], ["umap-learn>=0.5"], mode="isolated"),
    ])
    assert specs == {}
