"""Reader and operator SDK regressions independent of prose examples."""
import numpy as np

from extension_fixtures import bound_fixture
from operonsi_sdk import Form, Operator, port
from operonsi_sdk.testing import run_operator
from src.reader.readers.npy_reader import NpyReader


class Scale(Operator):
    name = "tests.scale"
    input_contracts = [port(ndim=2)]
    output_contract = {"mode": "transform", "representation": "scaled"}
    parameters_schema = {"type": "object", "properties": {"factor": {"type": "number"}},
                         "required": ["factor"], "additionalProperties": False}

    def compute(self, inputs, params, context):
        source, = inputs
        values = np.where(source.data == source.info["missing_code"], np.nan, source.data)
        return Form(values * params["factor"], source.dims, source.labels,
                    {"missing_code": np.nan, "representation": "scaled"})


def test_npy_reader(tmp_path):
    path = tmp_path / "sample.npy"
    np.save(path, np.array([[1., 2.], [3., np.nan]]))
    form = NpyReader().read(path, ["sample", "feature"], {})
    np.testing.assert_allclose(form.data, [[1, 2], [3, np.nan]])
    assert form.labels["sample"] == {"0": 0, "1": 1}


def test_scale_extension():
    data = np.array([[1., -9.]])
    form = Form(data=data, dims=["sample", "feature"],
                labels={"sample": {"s": 0}, "feature": {"a": 0, "b": 1}}, info={"missing_code": -9})
    result = run_operator(bound_fixture(Scale), [form], {"factor": 3})
    np.testing.assert_allclose(result.data, [[3., np.nan]])
    np.testing.assert_allclose(data, [[1., -9.]])
