"""Public observations for docs/protocol/{form-info,operator}.md. No network access."""

from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import numpy as np
import pandas as pd


BASE = Path(__file__).parent / "fixtures" / "observations"
SOURCES = json.loads((BASE / "field_sources.json").read_bytes())
ID = "observation_id"
SEED = 271828
PREDICTORS = ["Culmen Length (mm)", "Culmen Depth (mm)", "Flipper Length (mm)"]
MASS = "Body Mass (g)"


def observations(name):
    source = SOURCES[name]
    raw = (BASE / source["file"]).read_bytes()
    assert sha256(raw).hexdigest() == source["sha256"]
    if name == "huairou":
        raw = raw.replace(b"\n", b"\r\n")
        assert sha256(raw).hexdigest() == source["slice_sha256"]
    table = pd.read_csv(StringIO(raw.decode()), dtype=str, na_filter=False)
    assert len(table) == source["rows"]
    numeric = list(source["units"])
    annotations = [c for c in table.columns if c not in numeric]
    assert (table[numeric] == "NA").any().any()
    if name == "penguins":
        assert table["Individual ID"].nunique() == 190
        keys = ["studyName", "Species", "Sample Number"]
    else:
        assert table["station"].unique().tolist() == ["Huairou"]
        assert table["No"].astype(int).tolist() == list(range(1, 169))
        dates = pd.to_datetime(table[["year", "month", "day", "hour"]])
        assert list(dates) == list(pd.date_range("2013-03-01", periods=168, freq="h"))
        keys = ["station", "No"]
    table[ID] = table[keys].agg("|".join, axis=1)
    assert table[ID].is_unique and (table[keys] != "NA").all().all()
    missing = {k: table.loc[table[k] == "NA", ID].tolist() for k in numeric + annotations}
    # Text NA stays literal. Only numeric missing tokens are adapted to this CSV reader.
    table[numeric] = table[numeric].replace("NA", "").apply(lambda c: c.map(lambda v: float(v) if v else np.nan))
    assert table[numeric].isna().sum().sum() == (35 if name == "penguins" else 37)
    details = dict(source=source, key=keys, missing_ids=missing, text_na="literal NA",
                   numeric_na="NA to blank CSV cells, then JSON null", original_order=table[ID].tolist())
    return raw.decode(), table, numeric, [ID, *annotations], details


def predictions(table):
    from sklearn.linear_model import LinearRegression, LogisticRegression
    from sklearn.preprocessing import StandardScaler

    clean = table.dropna(subset=[*PREDICTORS, MASS]).copy()
    clean["male"] = clean.Sex.map({"MALE": 1, "FEMALE": 0})
    known = clean.index[clean.male.notna()]
    splits = np.random.default_rng(SEED).permutation(known)
    train, calibration = splits[:165], splits[165:249]
    fit = clean.loc[train]
    evaluation = clean.drop(index=train).copy()
    assert len(known) == 333 and len(evaluation) == 177
    evaluation["phase"] = (~evaluation.index.isin(calibration)).astype(int)
    scaler = StandardScaler().fit(fit[PREDICTORS])
    x, test = scaler.transform(fit[PREDICTORS]), scaler.transform(evaluation[PREDICTORS])
    mass = LinearRegression().fit(x, fit[MASS])
    sex = LogisticRegression(solver="lbfgs", max_iter=1000, tol=1e-10).fit(x, fit.male)
    assert sex.classes_.tolist() == [0, 1] and sex.n_iter_.max() < 1000
    # Serialize the inputs once. Neither independent reference fits a different model.
    evaluation["estimated_g"] = np.round(mass.predict(test), 8)
    evaluation["probability_male"] = np.round(sex.predict_proba(test)[:, 1], 8)
    details = dict(seed=SEED, permutation="NumPy default_rng on complete labeled rows",
                   training=fit[ID].tolist(), calibration=clean.loc[calibration, ID].tolist(),
                   evaluation=evaluation.loc[evaluation.phase == 1, ID].tolist(),
                   excluded=table.loc[~table.index.isin(clean.index), ID].tolist(),
                   predictors=PREDICTORS, decimals=8, class_one="MALE", predictors_standardized_on="training",
                   base_models=["sklearn LinearRegression", "sklearn LogisticRegression lbfgs C=1 tol=1e-10"],
                   limitation="Fixed row split for computational comparison only. No exchangeability or fit claim.")
    return evaluation.reset_index(drop=True), details


def sequence(table):
    # Clockwise compass quadrants. State names have no physical interpretation.
    compass = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()
    codes = {v: i // 4 for i, v in enumerate(compass)}
    observations = table.assign(symbol=table.wd.map(codes))
    assert set(observations.symbol) == set(range(4))
    transition = pd.DataFrame({ID: ["B", "A"], "A": [.21, .88], "B": [.79, .12]})
    emission = pd.DataFrame({ID: ["B", "A"], "2": [.35, .09], "1": [.34, .13],
                             "3": [.14, .45], "0": [.17, .33]})
    return observations, transition, emission, dict(symbols=codes, prior=[.5, .5],
        limitation="Fixed test probabilities. Neither states nor temperature change points are ground truth.")
