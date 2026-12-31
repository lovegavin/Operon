"""Audit public tabular and sparse files using docs/protocol/{operator,form-info}.md."""

from fractions import Fraction
from io import StringIO
import json
import os

import numpy as np
import pandas as pd
import pytest

from field_classification import published
from field_controls import digest
from field_observations import ID, MASS, PREDICTORS, observations
from field_reference import Case, form
from operonsi import analysis
from scripts import build_matrix_library as matrix
from test_official_form_formats import _node


def forest_regions():
    from test_table_observations import SOURCES, _input, _reference
    from test_tables_validation_evidence import MAPPING

    case = Case("forest_regions")
    source = SOURCES["forest"]
    case.raw["csv"] = _input("forest")
    mapping = pd.read_csv(MAPPING, dtype=str)
    assert dict(zip(mapping.code, mapping.region)) == source["region_names"]
    data = pd.read_csv(StringIO(case.raw["csv"]), dtype=str).rename(columns={"region": "code"})
    frame = data.merge(mapping, on="code", validate="many_to_one", how="left")
    assert frame.iso3.is_unique and not frame.region.isna().any() and len(frame) == 213
    rows = []
    for label, group in frame.groupby("region", sort=True):
        total = sum(Fraction(v) for v in group.forest_percent)
        rows.append((label, len(group), total, total/len(group)))
    assert rows == _reference(source, "forest_percent")
    groups = [dict(group=k, count=n, sum=float(total), mean=float(mean)) for k, n, total, mean in rows]
    features = ["count", "sum", "mean"]
    expected = form(pd.DataFrame(groups).set_index("group"), features, [])
    expected["data"] = [[row[k] for k in features] for row in groups]
    graph = analysis._region_graph("region", "forest_percent")
    case.graph["inputs"] = graph["inputs"]
    case.details = dict(source=source, mapping=digest(MAPPING), codes=sorted(data.code.unique()),
                        scope="Unweighted forest percent per matched economy. Groups omit ISO3 and region codes. "
                              "The numeric CSV also omits the region names retained only as sample labels.")
    case.add("regions", graph["nodes"][0], "pandas many-to-one M49 join and fractions.Fraction",
             expected, groups)
    case.expected["regions"]["log_port"] = "groups"
    case.write("regions")
    return case


def reordered_scores():
    from sklearn.preprocessing import StandardScaler
    from scipy.stats import zscore

    case = Case("reordered_scores")
    _, source, _, annotations, case.details = observations("penguins")
    fields = [*PREDICTORS, MASS]
    data = source.dropna(subset=fields).reset_index(drop=True)
    case.details.update(excluded=source.loc[~source[ID].isin(data[ID]), ID].tolist(),
                        scope="Reverse both axes of one branch. Compare the difference after binary32 rounding.")
    case.read("traits", data, fields, annotations)
    values = data[fields].to_numpy()
    n, p = values.shape
    left, right = data.copy(), data.copy()
    left[fields] = StandardScaler().fit_transform(values).astype("float32").astype(float)
    right[fields] = zscore(values, axis=0, ddof=1).astype("float32").astype(float)
    case.add("scaled", _node("scale_features", "traits.form", dim="sample"),
             "sklearn.preprocessing.StandardScaler rounded to float32", form(left, fields, annotations, representation="scaled"),
             dict(dim="sample", max_value=None, shape=[n, p], n_missing_in=0, n_values_clipped=0))
    case.add("scores", _node("zscore", "traits.form", dim="sample"),
             "scipy.stats.zscore(ddof=1) rounded to float32", form(right, fields, annotations, transform="zscore"),
             dict(n_samples=n, n_features=p, dim="sample"))
    reordered = right.iloc[::-1]
    select = published(matrix, "matrix.select", dict(form="scores.form"), sample_key=ID,
                       samples=json.dumps(reordered[ID].tolist()), features=json.dumps(fields[::-1]))
    case.add("reordered", select, "pandas reverse both axes", form(reordered, fields[::-1], annotations,
             transform="zscore"), dict(input_shape=[n, p], output_shape=[n, p]))
    delta = left.copy()
    joined = left.set_index(ID)[fields].sub(reordered.set_index(ID)[fields[::-1]])
    delta[fields] = joined.loc[left[ID], fields].to_numpy()
    node = published(matrix, "matrix.score_difference", dict(left="scaled.form", right="reordered.form"),
                     sample_key=ID, left_state="scaled", right_state="zscore")
    case.add("difference", node, "pandas.DataFrame.sub aligned by observation ID and feature",
             form(delta, fields, annotations, transform="score_difference"),
             dict(samples=n, features=p, samples_reordered=True, features_reordered=True, missing=0))
    case.write("difference")
    return case


def sparse_matrix():
    from scripts.prepare_spatial_observations import MATRIX, SOURCES
    from test_matrix_market import CASES, WRITE
    from test_matrix_market_exchange import NAMES, _prepare

    if not os.getenv("OPERONSI_SPATIAL_INPUTS"):
        pytest.skip("Set OPERONSI_SPATIAL_INPUTS to the reviewed DLPFC 151673 data")
    case = Case("sparse_matrix")
    counts, case.raw, design, decoded = _prepare()
    case.details = dict(source=design, url=SOURCES[MATRIX], section="151673", reference_versions=design["versions"],
                        scope="Five complete columns of the original HDF5 matrix. Reorder and select 32 features. "
                              "Full sample totals remain attached to selected counts. No spatial experiment credit.")
    case.graph["inputs"] = {k: dict(type="text", file=v) for k, v in NAMES.items()}
    codes = [row[0] for row in decoded["barcodes"]]
    genes = [row[0] for row in decoded["features"]]
    data = pd.DataFrame(decoded["samples_by_features"], index=codes, columns=genes)
    totals = data.sum(axis=1)
    assert totals.tolist() == design["totals"]

    def expected(frame, *, cpm=False):
        keys = frame.index.tolist()
        properties = dict(transform="cpm") if cpm else dict(representation="counts")
        return dict(dims=["sample", "feature"], data=frame.to_numpy().tolist(),
                    labels=dict(sample={key: i for i, key in enumerate(keys)},
                                feature={key: i for i, key in enumerate(frame.columns)}),
                    axis_info={"sample": ["barcode", "total"]},
                    info=dict(missing_code=None, barcode=keys, total=totals.loc[keys].tolist(), **properties))

    reader = published(matrix, "matrix.read_mtx", {k: "input." + k for k in NAMES}, **CASES[0])
    case.add("raw", reader, "scipy.io.mmread, pandas TSV and h5py source columns", expected(data))
    subset = data.loc[design["selected"], design["features"]]
    assert np.array_equal(subset.to_numpy(), counts.loc[subset.index, subset.columns].to_numpy())
    assert (subset.sum(axis=1) < totals.reindex(subset.index)).all()
    select = published(matrix, "matrix.select", dict(form="raw.form"), **WRITE,
                       features=json.dumps(design["features"]), samples=json.dumps(design["selected"]))
    case.add("selected", select, "pandas.DataFrame.loc by barcode and feature", expected(subset),
             dict(input_shape=list(data.shape), output_shape=list(subset.shape)))
    normalized = subset.mul(1_000_000).div(totals, axis=0).loc[subset.index]
    case.add("converted", published(matrix, "matrix.cpm", dict(form="selected.form"), **WRITE),
             "pandas.DataFrame.div against full sample totals", expected(normalized, cpm=True),
             dict(samples=len(codes), features=subset.shape[1], min_total=int(totals.min()), max_total=int(totals.max())))
    writer = published(matrix, "matrix.to_mtx", dict(form="selected.form"), **WRITE)
    case.graph["nodes"].append(dict(writer, id="to_mtx"))
    case.graph["outputs"].update({k: "to_mtx." + k for k in NAMES})
    case.write("converted")
    return case


def matrix_reread(outputs, source):
    from test_matrix_market import _reference

    decoded = _reference(outputs)
    assert decoded["samples_by_features"] == source["data"]
    assert decoded["barcodes"] == [[v] for v in source["info"]["barcode"]]
    labels = source["labels"]["feature"]
    assert decoded["features"] == [[v] for v in sorted(labels, key=labels.get)]
    return dict(reference="scipy.io.mmread and pandas.read_csv", conclusion="pass", max_abs=0, max_relative=0,
                sample_annotations=["barcode"], annotation_cells=len(decoded["barcodes"]),
                not_encoded=["total", "representation", "missing_code"], sample_axis_labels_serialized=True,
                rows=len(decoded["barcodes"]), features=len(decoded["features"]))
