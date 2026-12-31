"""Independent numeric and metadata expectations for docs/protocol/operator.md."""

import numpy as np
import pandas as pd

from field_observations import ID, MASS, PREDICTORS, observations, predictions, sequence
from scripts.build_studio_libraries import BUILDERS
from test_forecast_evidence import FIELDS, _split
from test_official_form_formats import _node


def declared(name, inputs, **params):
    library = "operonsi-" + name.split(".")[0]
    release, = [b.LIBRARY["version"] for b in BUILDERS if b.LIBRARY["name"] == library]
    return dict(operator=dict(library_id=library, library_version=release, operator_id=name),
                inputs=inputs, params=params)


def form(frame, fields, annotations, *, transpose=False, **properties):
    numbers = frame[fields].astype(float)
    if transpose:
        numbers = numbers.T
    values = numbers.astype(object).where(numbers.notna(), None).values.tolist()
    labels = dict(feature={k: i for i, k in enumerate(fields)}, sample={str(k): i for i, k in enumerate(frame.index)})
    dims = ["feature", "sample"] if transpose else ["sample", "feature"]
    return dict(dims=dims, labels=labels, axis_info={"sample": annotations} if annotations else {},
                data=values, info=dict(missing_code=None, **properties, **frame[annotations].to_dict("list")))


class Case:
    def __init__(self, name):
        self.graph = dict(graph_id=name, inputs={}, nodes=[], outputs={})
        self.raw, self.expected, self.details = {}, {}, {}

    def add(self, key, node, method, expected, summary=None, atol=0., rtol=0.):
        self.graph["nodes"].append(dict(node, id=key))
        self.expected[key] = dict(reference=method, atol=atol, rtol=rtol, form=expected, summary=summary)

    def read(self, key, frame, fields, annotations, *, counts=False):
        # Select columns by name; keep original text annotations even when numeric-looking.
        self.graph["inputs"][key] = dict(type="text", file=key + ".csv")
        self.raw[key] = frame.to_csv(index=False, lineterminator="\n")
        properties = dict(representation="counts") if counts else {}
        reader = _node("read_table", "input." + key, format="csv_header", **properties,
                       columns=",".join(fields), info_columns=",".join(annotations))
        self.add(key, reader, "pandas.read_csv and source projection", form(frame, fields, annotations, **properties))

    def write(self, key):
        name = "write_" + key
        self.graph["nodes"].append(dict(_node("to_csv", key + ".form"), id=name))
        self.graph["outputs"][key] = name + ".csv"


def _statistics(values):
    clean = values[np.isfinite(values)]
    low, q1, median, q3, high = np.percentile(clean, [0, 25, 50, 75, 100])
    return dict(min=float(low), max=float(high), mean=float(clean.mean()), std=float(clean.std()),
                q25=float(q1), q50=float(median), q75=float(q3))


def traits():
    from scipy.special import softmax
    from scipy.stats import rankdata, zscore
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import MinMaxScaler, RobustScaler, StandardScaler

    case = Case("penguin_traits")
    _, table, _, annotations, case.details = observations("penguins")
    fields = [*PREDICTORS, MASS]
    case.read("traits", table, fields, annotations)
    case.read("mass", table, [MASS], annotations)
    shape = dict(n_samples=len(table), n_features=len(fields))
    x = table[fields].to_numpy()
    complete = table.dropna(subset=fields)
    y = complete[fields].to_numpy()
    kept = complete.index.astype(str).tolist()
    removed = table[fields].isna().mean(axis=1)
    case.add("complete", _node("missing", "traits.form", dim="sample", threshold=0), "pandas.dropna",
             form(complete, fields, annotations),
             dict(dim="sample", threshold=0., n_before=len(table), n_after=len(complete),
                  n_removed=len(table)-len(complete), kept_labels=kept,
                  missing_rate_by_label=dict(zip(table.index.astype(str), removed, strict=True))))
    case.add("flip", _node("transpose", "complete.form"), "pandas.DataFrame.transpose",
             form(complete, fields, annotations, transpose=True),
             dict(input_dims=["sample", "feature"], output_dims=["feature", "sample"],
                  input_shape=list(y.shape), output_shape=list(y.T.shape)))
    ranked = complete.copy()
    ranked[fields] = rankdata(y, axis=0, method="average")
    case.add("ranked", _node("rank_transform", "flip.form", method="average", normal_score=False),
             "scipy.stats.rankdata", form(ranked, fields, annotations, transpose=True,
                                          transform="rank", method="average", normal_score=False),
             dict(n_samples=len(complete), n_features=len(fields), method="average", normal_score=False))

    def transformed(key, name, source, frame, data, method, params, summary, props, *, binary32=True):
        ref = frame.copy()
        ref[fields] = data
        case.add(key, _node(name, source + ".form", **params), method, form(ref, fields, annotations, **props),
                 summary, atol=1e-12, rtol=6.1e-8 if binary32 else 0.)

    median = SimpleImputer(strategy="median")
    filled = median.fit_transform(x)
    gaps = int(np.isnan(x).sum())
    transformed("filled", "impute", "traits", table, filled, "sklearn.impute.SimpleImputer",
                dict(dim="feature", method="median"),
                dict(dim="feature", method="median", n_total=x.size, n_imputed=gaps, n_missing_before=gaps,
                     min_scale=None, fill_value=None, per_feature_fill=dict(zip(fields, median.statistics_.tolist())),
                     all_missing_features=[]), dict(representation="impute"), binary32=False)
    scaled = StandardScaler().fit_transform(y)
    by_sample = dict(dim="sample")
    transformed("scaled", "scale_features", "complete", complete, scaled, "sklearn.preprocessing.StandardScaler",
                by_sample, dict(dim="sample", max_value=None, shape=list(y.shape), n_missing_in=0, n_values_clipped=0),
                dict(representation="scaled"))
    for name, values, method in [
        ("robust_scale", RobustScaler().fit_transform(filled), "sklearn.preprocessing.RobustScaler"),
        ("min_max_scale", MinMaxScaler().fit_transform(filled), "sklearn.preprocessing.MinMaxScaler"),
        ("zscore", zscore(filled, axis=0, ddof=1), "scipy.stats.zscore ddof=1"),
    ]:
        transformed(name, name, "filled", table, values, method, by_sample,
                    dict(shape, dim="sample"), dict(transform=name))
    bounds = dict(lower=5., upper=95.)
    transformed("winsor", "winsorize", "filled", table,
                np.clip(filled, *np.percentile(filled, [5., 95.], axis=0)), "numpy.percentile linear and clip",
                bounds, dict(shape, **bounds), dict(transform="winsorize", **bounds))
    transformed("weights", "softmax", "scaled", complete, softmax(scaled.astype("float32").astype(float), axis=0),
                "scipy.special.softmax on binary32 scores", by_sample,
                dict(dim="sample", n_samples=len(complete), n_features=len(fields)), dict(transform="softmax"))
    logged = np.log2(1 + x)
    transformed("logged", "log_transform", "traits", table, logged, "numpy.log2",
                dict(base="2", pseudocount=1.), dict(base=2., base_input="2", pseudocount=1., formula="log_2(x + 1)",
                n_valid=x.size-gaps, n_missing=gaps, before=_statistics(x), after=_statistics(logged.astype("float32").astype(float))),
                dict(representation="log_transform"))
    mass = case.expected["mass"]["form"]
    stats = {k: v for k, v in _statistics(x[:, -1]).items() if not k.startswith("q")}
    missing = int(np.isnan(x[:, -1]).sum())
    stats.update(n_valid=len(x)-missing, n_missing=missing)
    case.add("description", _node("describe", "mass.form"), "numpy population moments for mass in g",
             form(pd.DataFrame([stats], index=["global"]), list(stats), []),
             dict(shape=[len(table), 1], dims=mass["dims"], labels=mass["labels"], info=mass["info"],
                  axis_info=mass["axis_info"], **{"global": stats}), atol=1e-10)
    for key in ["logged", "scaled"]:
        case.write(key)
    return case


def _forecast(case, name, data, params, ids, rows, summary, method, inputs=None):
    features = FIELDS[name].split()
    source = data.reset_index().set_index(ID, verify_integrity=True)
    reference = pd.DataFrame(rows, columns=features, index=source.loc[ids, "index"].tolist())
    reference[ID] = ids
    spec = declared("forecast." + name, inputs or {"form": "samples.form"}, **params)
    case.add(name, spec, method, form(reference, features, [ID]),
             dict(parameters=params, output_ids=ids, **summary), atol=1e-9)
    case.write(name)
    return reference


def _rejoin(case, name, prediction, original, fields, annotations, how):
    # Reference indexes the original data, while the graph receives its right branch in reverse order.
    joined = prediction.join(original.set_index(ID), on=ID, validate="one_to_one")
    key = "matched_" + name
    inputs = dict(left=name + ".form", right="reverse.form")
    params = dict(left_key=ID, right_key=ID, how=how)
    features = FIELDS[name].split() + fields
    expected = form(joined, features, annotations)
    case.add(key, declared("alignment.join", inputs, **params), "pandas.DataFrame.join by observation ID", expected,
             dict(how=how, matched=len(joined), left_only=0, right_only=len(original)-len(joined),
                  rows=len(joined), features=len(features)), atol=1e-9)
    case.write(key)


def conformal():
    case = Case("penguin_predictions")
    _, table, fields, annotations, case.details = observations("penguins")
    data, case.details["split"] = predictions(table)
    case.read("samples", data, [MASS, "estimated_g", "male", "probability_male", "phase"], annotations)
    case.read("reverse", table.iloc[::-1].reset_index(drop=True), fields, annotations)
    for name, response, prediction in [("interval", MASS, "estimated_g"),
                                       ("binary_set", "male", "probability_male")]:
        p = dict(sample_key=ID, response=response, prediction=prediction, phase="phase", alpha=.125)
        ids, rows, labels, metrics, method, _ = _split(name, data.set_index(ID), p)
        observed = _forecast(case, name, data, p, ids, rows, {**labels, **metrics}, method)
        _rejoin(case, name, observed, table, fields, annotations, "inner")
    return case


def _level(data, p):
    from statsmodels.tsa.statespace.kalman_filter import KalmanFilter

    values = data[p["value"]].to_numpy()
    model = KalmanFilter(k_endog=1, k_states=1, tolerance=0.)
    model.bind(values.reshape(-1, 1).copy())
    for k, v in dict(design=1., transition=1., selection=1., obs_cov=p["observation_variance"],
                     state_cov=p["process_variance"]).items():
        model[k] = np.array([[v]])
    model.initialize_known(np.array([values[0]]), np.array([[1. + p["process_variance"]]]))
    ref = model.filter()
    rows = [[i, x, ref.filtered_state[0, i], ref.filtered_state_cov[0, 0, i],
             ref.forecasts_error[0, i], ref.kalman_gain[0, 0, i]] for i, x in enumerate(values)]
    missing = data.loc[np.isnan(values), ID].tolist()
    assert len(missing) == 22
    return rows, dict(prediction_only_ids=missing)


def _changes(data, p):
    import ruptures as rpt

    x = data[p["value"]].to_numpy()
    model = rpt.Dynp(model="l2", min_size=p["min_size"], jump=1).fit(x)
    candidates = []
    for k in range(len(x) // p["min_size"]):
        ends = list(map(int, model.predict(n_bkps=k)))
        candidates.append((float(model.cost.sum_of_costs(ends)) + k * p["penalty"], ends))
    _, ends = min(candidates)
    bounds = list(zip([0] + ends[:-1], ends, strict=True))
    groups = [data[ID].iloc[i:j].tolist() for i, j in bounds]
    rows = [[i, j, j-i, np.mean(x[i:j]), np.std(x[i:j])] for i, j in bounds]
    return groups, rows, candidates


def hourly():
    from hmmlearn.hmm import CategoricalHMM

    case = Case("huairou_hourly")
    _, table, fields, annotations, case.details = observations("huairou")
    data, a, b, case.details["hmm"] = sequence(table)
    case.read("samples", data, [*fields, "symbol"], annotations)
    case.read("reverse", table.iloc[::-1].reset_index(drop=True), fields, annotations)
    case.read("transition", a, ["A", "B"], [ID])
    case.read("emission", b, ["2", "1", "3", "0"], [ID])
    ids = data[ID].tolist()
    params = dict(value="PM2.5", sample_key=ID, process_variance=4., observation_variance=9.)
    rows, summary = _level(data, params)
    level = _forecast(case, "local_level", data, params, ids, rows, summary,
                      "statsmodels KalmanFilter, no steady state shortcut")
    _rejoin(case, "local_level", level, table, fields, annotations, "exact")
    p = dict(value="TEMP", sample_key=ID, min_size=12, penalty=100.)
    groups, rows, case.details["objectives"] = _changes(data, p)
    _forecast(case, "changepoints", data, p, [g[0] for g in groups], rows, dict(segment_ids=groups),
              "ruptures.Dynp L2, jump=1, all feasible segment counts plus penalty")
    states = ["A", "B"]
    model = CategoricalHMM(n_components=2, n_features=4, init_params="", params="")
    model.startprob_ = np.array([.5, .5])
    model.transmat_ = a.set_index(ID).loc[states, states].to_numpy()
    model.emissionprob_ = b.set_index(ID).loc[states, ["0", "1", "2", "3"]].to_numpy()
    symbols = data.symbol.to_numpy()
    score, path = model.decode(symbols[:, None], algorithm="viterbi")
    rows = [[i, int(s), int(h), np.log(model.emissionprob_[h, s])]
            for i, (s, h) in enumerate(zip(symbols, path, strict=True))]
    steps = _forecast(case, "viterbi", data, dict(sample_key=ID, symbol="symbol"), ids, rows,
                      dict(states=states, log_probability=float(score)), "hmmlearn.CategoricalHMM.decode",
                      dict(form="samples.form", transition="transition.form", emission="emission.form"))
    _rejoin(case, "viterbi", steps, table, fields, annotations, "exact")
    return case


def iris_regression():
    from hashlib import sha256
    from io import BytesIO
    import json

    import influence_reference
    from field_observations import BASE
    from test_diagnostics_evidence import ATOL, reference

    case = Case("iris_regression")
    source = json.loads((BASE / "expected.json").read_bytes())["iris"]
    raw = (BASE / source["file"]).read_bytes()
    assert sha256(raw).hexdigest() == source["sha256"]
    fields = source["fields"][:4]
    data = pd.read_csv(BytesIO(raw), names=source["fields"], header=None)
    data[ID] = (data.index + 1).astype(str)
    assert len(data) == 150 and data.species.value_counts().tolist() == [50, 50, 50]
    case.details = dict(source=source, key="Generated one-based file row number", annotations=["species"],
                        limitation="File order is not time. Computational diagnostic checks only.")
    case.read("iris", data, fields, [ID, "species"])
    indices, x, y = influence_reference.complete(fields, data[fields].to_numpy().tolist())
    assert indices == list(range(len(data)))
    params = dict(response=fields[1], sample_key=ID)
    predictors = fields[:1] + fields[2:]
    ids = data[ID].tolist()
    headers = dict(standardized_residuals=["standardized_residual"], studentized_residuals=["studentized_residual"],
                   dfbetas=["intercept", *["slope." + s for s in predictors]], press=["press", "press_rmse", "n", "p"])
    result = influence_reference.refits(x, y)
    for name, rows in result.items():
        labels = headers.get(name, [name])
        values = pd.DataFrame(rows, columns=labels)
        if name == "press":
            values.index = ["fit"]
            expected = form(values, labels, [])
        else:
            values[ID] = ids
            expected = form(values, labels, [ID])
        summary = dict(n=len(ids), p=len(fields), response=fields[1], predictors=predictors,
                       missing_excluded=0, excluded_ids=[])
        case.add(name, declared("influence." + name, dict(form="iris.form"), **params),
                 "scipy.linalg.lstsq gelsd, pinv and det, one refit per deleted row",
                 expected, summary, atol=influence_reference.ATOL)
    for name, arguments in [("breusch_pagan", {}), ("white_test", {}),
                            ("breusch_godfrey", dict(lags=1)), ("reset_test", dict(power=2))]:
        options = dict(params, **arguments)
        method, row = reference(name, y, x, options)
        columns = ["f_statistic", "f_p", "df_num", "df_denom", "n"]
        if name != "reset_test":
            columns += ["lm_statistic", "lm_p"]
        values = pd.DataFrame([row], columns=columns, index=["fit"])
        case.add(name, declared("diagnostics." + name, dict(form="iris.form"), **options),
                 "statsmodels.stats.diagnostic." + method, form(values, columns, []),
                 dict(n=len(ids), parameters=options, predictors=predictors, included_ids=ids, excluded_ids=[]),
                 atol=ATOL)
    case.write("leverage")
    joined = pd.DataFrame(result["leverage"], columns=["leverage"]).assign(**{ID: ids}).merge(
        data, on=ID, validate="one_to_one")
    case.add("annotated", declared("alignment.join", dict(left="leverage.form", right="iris.form"),
                                   left_key=ID, right_key=ID, how="exact"),
             "pandas.merge by original row ID", form(joined, ["leverage", *fields], [ID, "species"]),
             dict(how="exact", matched=len(data), left_only=0, right_only=0, rows=len(data), features=5),
             atol=influence_reference.ATOL)
    case.write("annotated")
    return case
