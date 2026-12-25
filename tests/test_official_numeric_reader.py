"""Direct source checks for the numeric Form reader (docs/protocol/operator.md)."""

import json
import math
from pathlib import Path
import runpy
import sys

import pytest


READER = Path(__file__).resolve().parents[1] / "library" / "official" / "read_table.py"
run = runpy.run_path(str(READER))["run"]


def _tables(number, label="0"):
    for name, sep in (("csv", ","), ("tsv", "\t")):
        yield name, f"x{sep}label\n{number}{sep}{label}\n"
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
