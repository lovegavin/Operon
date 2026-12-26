"""Direct source checks for the numeric Form reader (docs/protocol/operator.md)."""

import csv
import json
import math
from pathlib import Path
import runpy
import sys

import pytest


READER = Path(__file__).resolve().parents[1] / "library" / "official" / "read_table.py"
run = runpy.run_path(str(READER))["run"]
write_csv = runpy.run_path(str(READER.with_name("to_csv.py")))["run"]
impute = runpy.run_path(str(READER.with_name("impute.py")))["run"]


def _tables(number, label="0"):
    for name, sep in (("csv", ","), ("tsv", "\t")):
        yield name + "_header", f"x{sep}label\n{number}{sep}{label}\n"
    for token in (number, json.dumps(number)):
        yield "json", f'[{{"x":{token},"label":{label}}}]'
        yield "json", f'{{"x":[{token}],"label":[{label}]}}'


def _read(kind, text):
    return run({"text": text}, {"format": kind, "info_columns": "label"})["form"]


@pytest.mark.parametrize("token", [
    "-0", "-0.0", "-0e-500", "0", "0.1", "-120.00E-2", "1e-18", "5e-324",
    "-5e-324", "2.2250738585072014e-308", "0.30000000000000004",
    "9007199254740992", "9007199254740994", str(2**100), "1e100", str(sys.float_info.max),
])
def test_numeric_forms_match_across_layouts_and_preserve_signed_zero(token):
    forms = [_read(kind, text) for kind, text in _tables(token)]
    assert len({json.dumps(form, sort_keys=True, allow_nan=False) for form in forms}) == 1
    value = forms[0]["data"][0][0]
    assert type(value) is float and value.hex() == float(token).hex()
    if token.startswith("-0"):
        assert math.copysign(1, value) == -1


@pytest.mark.parametrize("token", [
    "1e-500", "-1e-500", "1e-324", "1e500", "-1e500", "1.7976931348623159e308",
    "9007199254740993", "-9007199254740993", "9007199254740993.0", "9.007199254740993e15",
    "1000000000000000100", str(2**100 + 1), "1.00000000000000001", "NaN", "Infinity", "-Infinity",
])
def test_no_silent_underflow_overflow_or_rounding_to_an_integer(token):
    for kind, text in _tables(token):
        with pytest.raises(ValueError):
            _read(kind, text)


@pytest.mark.parametrize("token", ["9007199254740993", "1e-500", "-0", "1.2000E+03"])
def test_numeric_annotation_uses_original_lexeme(token):
    for kind, text in _tables("1", token):
        assert _read(kind, text)["info"]["label"] == [token]


@pytest.mark.parametrize("text", [
    '[{"x":null,"label":null},{"x":" 0.25 ","label":"001"}]',
    '{"label":[null,"001"],"x":[null," 0.25 "]}',
])
def test_null_is_missing_and_annotation_strings_are_not_numbers(text):
    form = _read("json", text)
    assert form["data"] == [[None], [0.25]]
    assert form["info"]["label"] == ["", "001"]


@pytest.mark.parametrize("token", ["true", "false", "NaN", "Infinity", "-Infinity", "[]", "{}"])
def test_invalid_json_scalars_cannot_become_numbers_or_annotations(token):
    for x, label in ((token, "0"), ("0", token)):
        with pytest.raises(ValueError):
            _read("json", f'[{{"x":{x},"label":{label}}}]')
        with pytest.raises(ValueError):
            _read("json", f'{{"x":[{x}],"label":[{label}]}}')


@pytest.mark.parametrize("text", [
    r'[{"x":1,"\u0078":2,"label":"a"}]',
    r'{"x":[1],"label":["a"],"\u006cabel":["b"]}',
])
def test_decoded_duplicate_columns_are_rejected(text):
    with pytest.raises(ValueError, match="Duplicate JSON column"):
        _read("json", text)


@pytest.mark.parametrize("kind,delimiter", [("csv", ","), ("tsv", "\t")])
def test_layout_choice_keeps_first_observation_and_allows_numeric_headers(kind, delimiter):
    source = {"text": "\ufeff1,2\r\n3,4\r\n".replace(",", delimiter)}
    for params in ({}, {"format": kind}):
        with pytest.raises(ValueError, match="Choose a format"):
            run(source, params)
    explicit = run(source, {"format": kind + "_header"})["form"]
    assert explicit["labels"]["feature"] == {"1": 0, "2": 1}
    assert explicit["data"] == [[3, 4]]
    params = {"format": kind + "_no_header"}
    inferred = run(source, params)["form"]
    assert inferred["data"] == [[1, 2], [3, 4]]
    assert inferred["labels"]["feature"] == {"column_1": 0, "column_2": 1}
    one = run({"text": "3,3".replace(",", delimiter)}, {**params, "column_names": "x, y"})["form"]
    assert one["labels"]["feature"] == {"x": 0, "y": 1} and one["data"] == [[3, 3]]
    for invalid in ("x,x", "x", "x, ", "x,y,z"):
        with pytest.raises(ValueError):
            run(source, {**params, "column_names": invalid})
    with pytest.raises(ValueError, match="column_names"):
        run(source, {"format": kind + "_header", "column_names": "x,y"})


@pytest.mark.parametrize("a,b", [("001", "1"), ("1", "001"), ("01", "02"), ("1", "1.0"),
                                  ("1e0", "1"), ("+1", "1"), ("-0", "0"), ("1.1", "1.10")])
def test_ambiguous_labels_require_an_explicit_role_in_every_layout(a, b):
    for kind, text in [
        ("csv_header", f"batch,value\n{a},10\n{b},40\n"),
        ("tsv_header", f"batch\tvalue\n{a}\t10\n{b}\t40\n"),
        ("json", json.dumps([{"batch": a, "value": 10}, {"batch": b, "value": 40}])),
        ("json", json.dumps({"batch": [a, b], "value": [10, 40]})),
    ]:
        with pytest.raises(ValueError, match="batch.*info_columns"):
            run({"text": text}, {"format": kind})
        form = run({"text": text}, {"format": kind, "info_columns": "batch"})["form"]
        assert form["info"]["batch"] == [a, b] and form["data"] == [[10], [40]]
        numeric = run({"text": text}, {"format": kind, "columns": "batch,value"})["form"]
        assert numeric["data"] == [[float(a), 10], [float(b), 40]]


@pytest.mark.parametrize("integer", [
    2**53 + 1, -(2**53 + 1), 10**18 + 100, 2**100 + 1, int(sys.float_info.max) - 1,
])
def test_exact_integer_requires_explicit_measurement_and_round_trips(integer):
    token = str(integer)
    for kind, text in _tables(token, token):
        with pytest.raises(ValueError, match="Precision loss"):
            _read(kind, text)
        params = {"format": kind, "columns": "x", "info_columns": "label"}
        result = run({"text": text}, params)
        form = result["form"]
        value = form["data"][0][0]
        assert type(value) is int and value == integer and form["info"]["label"] == [token]
        csv = write_csv(result, {})["csv"]
        assert csv == f"x,label\r\n{token},{token}\r\n"
        assert run({"text": csv}, {**params, "format": "csv_header"}) == result


@pytest.mark.parametrize("token", [
    "9007199254740993.0", "9.007199254740993e15", "1.00000000000000001",
    "1e-500", "-1e-500", "1e500", "-1e500", "NaN", "Infinity", "-Infinity",
    str(int(sys.float_info.max) + 1), str(-int(sys.float_info.max) - 1),
])
def test_explicit_measurements_still_reject_range_errors_and_inexact_non_integer_tokens(token):
    for kind, text in _tables(token):
        with pytest.raises(ValueError):
            run({"text": text}, {"format": kind, "columns": "x", "info_columns": "label"})


@pytest.mark.parametrize("token", ["-0", "-0.0", "0", "9007199254740992", "1e100"])
def test_explicit_measurements_preserve_float_and_signed_zero(token):
    for kind, text in _tables(token):
        form = run({"text": text}, {"format": kind, "columns": "x"})["form"]
        value = form["data"][0][0]
        assert type(value) is float and value.hex() == float(token).hex()


@pytest.mark.parametrize("kind,sep", [("csv_no_header", ","), ("tsv_no_header", "\t")])
def test_headerless_imputed_integer_is_readable_as_a_measurement(kind, sep):
    text = "001,9007199254740992\n002,\n003,9007199254740994\n".replace(",", sep)
    table = run({"text": text}, {"format": kind, "column_names": "id, x", "info_columns": "id"})
    assert table["form"]["data"] == [[2**53], [None], [2**53 + 2]]
    filled = impute(table, {"dim": "feature", "method": "mean"})["form"]
    csv = write_csv({"form": filled}, {})["csv"]
    assert csv == "x,id\r\n9007199254740992.0,001\r\n9007199254740993,002\r\n9007199254740994.0,003\r\n"
    again = run({"text": csv}, {"format": "csv_header", "columns": "x", "info_columns": "id"})["form"]
    assert again["data"] == filled["data"] and type(again["data"][1][0]) is int
    assert again["info"]["id"] == ["001", "002", "003"]


@pytest.mark.parametrize("token", ["００１", "٠٠١", "1_0", "-０２", "1.０", "1e２"])
def test_implicit_non_ascii_digits_and_separators_require_an_explicit_role(token):
    for kind, text, extra in [
        ("csv_no_header", token + ",1\n", {"column_names": "id,x"}),
        ("tsv_no_header", token + "\t1\n", {"column_names": "id,x"}),
        ("csv_header", f"id,x\n{token},1\n", {}),
        ("tsv_header", f"id\tx\n{token}\t1\n", {}),
        ("json", json.dumps([{"id": token, "x": 1}]), {}),
        ("json", json.dumps({"id": [token], "x": [1]}), {}),
    ]:
        params = {"format": kind, **extra}
        with pytest.raises(ValueError, match="id.*info_columns"):
            run({"text": text}, params)
        form = run({"text": text}, {**params, "info_columns": "id"})["form"]
        assert form["info"]["id"] == [token] and form["data"] == [[1]]
        numeric = run({"text": text}, {**params, "columns": "id,x"})["form"]
        assert numeric["data"] == [[float(token), 1]]


@pytest.mark.parametrize("kind,text,extra", [
    ("csv_header", '"patient,id","amount,""kg""",x\n001,1,2\n', {}),
    ("tsv_header", '"patient,id"\t"amount,""kg"""\tx\n001\t1\t2\n', {}),
    ("csv_no_header", "001,1,2\n", {"column_names": '"patient,id", "amount,""kg""", x'}),
    ("tsv_no_header", "001\t1\t2\n", {"column_names": '"patient,id", "amount,""kg""", x'}),
    ("json", json.dumps([{"patient,id": "001", 'amount,"kg"': 1, "x": 2}]), {}),
])
def test_quoted_selectors_preserve_commas_double_quotes_and_requested_order(kind, text, extra):
    params = {"columns": 'x, "amount,""kg"""', "info_columns": '"patient,id"'}
    table = run({"text": text}, {"format": kind, **extra, **params})
    assert table["form"]["labels"]["feature"] == {"x": 0, 'amount,"kg"': 1}
    assert table["form"]["info"]["patient,id"] == ["001"]
    csv = write_csv(table, {})["csv"]
    assert csv == 'x,"amount,""kg""","patient,id"\r\n2.0,1.0,001\r\n'
    assert run({"text": csv}, {"format": "csv_header", **params}) == table


@pytest.mark.parametrize("key", ["column_names", "columns", "info_columns"])
@pytest.mark.parametrize("value", ['"x', "x\ny", 'x,"x"', "x,", ""])
def test_selectors_must_be_one_valid_record_of_distinct_nonempty_names(key, value):
    params = {"format": "csv_no_header", "column_names": "x,y", key: value}
    with pytest.raises(ValueError):
        run({"text": "1,2\n"}, params)


@pytest.mark.parametrize("feature", ["\ufeffx", '\ufeffa,"b"', "x"])
def test_bom_in_first_feature_name_is_not_stripped_from_writer_output(feature):
    text = json.dumps({feature: [1, 2], "id": ["A", "B"]})
    table = run({"text": text}, {"format": "json", "info_columns": "id"})
    csv = write_csv(table, {})["csv"]
    assert not csv.startswith("\ufeff")
    if feature == "x":
        assert csv == "x,id\r\n1.0,A\r\n2.0,B\r\n"
    for prefix in ("", "\ufeff"):
        assert run({"text": prefix + csv}, {"format": "csv_header", "info_columns": "id"}) == table


@pytest.mark.parametrize("kind", ["csv_header", "tsv_header", "csv_no_header", "tsv_no_header"])
def test_empty_record_is_distinct_from_one_missing_field(kind):
    prefix = "" if kind.endswith("_no_header") else "x\n"
    with pytest.raises(ValueError, match="number of columns"):
        run({"text": prefix + "1\n\n3\n"}, {"format": kind})
    form = run({"text": prefix + '1\n""\n3\n'}, {"format": kind})["form"]
    assert form["data"] == [[1], [None], [3]]


@pytest.mark.parametrize("token,exported", [
    ("1000000000000000128", "1000000000000000128"),
    ("-1000000000000000128", "-1000000000000000128"),
    (str(2**100), str(2**100)), ("1e100", str(int(1e100))),
    (str(sys.float_info.max), str(int(sys.float_info.max))),
    ("1e18", "1e+18"), ("9007199254740992", "9007199254740992.0"),
    ("-0", "-0.0"), ("123", "123.0"), ("0.25", "0.25"), ("5e-324", "5e-324"),
])
def test_csv_only_expands_inexact_integer_spellings(token, exported):
    label = str(float(token))
    table = _read("csv_header", f"x,label\n{token},{label}\n")
    value = table["data"][0][0]
    assert type(value) is float and value.hex() == float(token).hex()
    text = write_csv({"form": table}, {})["csv"]
    assert text == f"x,label\r\n{exported},{label}\r\n"
    again = _read("csv_header", text)
    assert again == table and again["data"][0][0].hex() == value.hex()


@pytest.mark.parametrize("kind,sep", [("csv", ","), ("tsv", "\t")])
@pytest.mark.parametrize("header", [True, False])
@pytest.mark.parametrize("limit,length", [(131072, 131072), (131072, 131073), (256, 250000), (262144, 131073)])
def test_long_annotation_restores_csv_field_limit(kind, sep, header, limit, length):
    suffix = '甲,\t"\r\n乙'
    label = "0" * (length - len(suffix)) + suffix
    options = {"format": kind + "_header"} if header else dict(format=kind + "_no_header", column_names="x,label")
    text = (f"x{sep}label\r\n" if header else "") + f'1{sep}"' + label.replace('"', '""') + '"\r\n'
    previous = csv.field_size_limit(limit)
    try:
        def parse(content):
            return run({"text": content}, dict(options, info_columns="label"))["form"]

        table = parse(text)
        assert csv.field_size_limit() == limit
        assert table["data"] == [[1]] and table["info"]["label"] == [label]
        assert _read("csv_header", write_csv({"form": table}, {})["csv"]) == table
        assert csv.field_size_limit() == limit
        with pytest.raises(ValueError, match="Invalid delimited input"):
            parse(text + f'2{sep}"unfinished')
        assert csv.field_size_limit() == limit
        with pytest.raises(ValueError, match="number of columns"):
            parse(text + "2\r\n")
        assert csv.field_size_limit() == limit
    finally:
        csv.field_size_limit(previous)
