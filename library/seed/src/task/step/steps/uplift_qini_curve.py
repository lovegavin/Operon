"""Auto-generated b83 operator."""
import numpy as np

from src.core import Form
from src.task.step.base import Step

from ._b83_common import column, named_column, strings, table
from ._b92_common import design, residual_sd


class UpliftQiniCurveStep(Step):
    parameters_file = "uplift_qini_curve.UpliftQiniCurveStep.parameters.json"

    definition = {'id': 'uplift_qini_curve', 'version': '1.0.2', 'title': 'Uplift Qini curve', 'description': 'Sort samples by estimated uplift and report the cumulative Qini gain curve.', 'category': 'Causal inference', 'kind': 'operator', 'inputs_arity': 1, 'output_parameter': 'output', 'outputs': [], 'protocol_version': 4, 'protocol_revision': '4.0', 'required_assets': [], 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}, 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}}

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (32 * 1024 * 1024, 0)

    def run(self, ctx, inputs):
        params = ctx.step_params
        form = inputs[0]
        treat = named_column(form, "treatment")
        y = named_column(form, "outcome")
        # Covariates come from the shared design helper so that alias copies of
        # the outcome or treatment columns (for example ``re78`` next to
        # ``outcome``) can never leak into the nuisance regression; leaking
        # them makes the fit exact and the uplift ordering meaningless.
        X, kept_columns, dropped_columns = design(
            form, {"id", "treatment", "outcome"}, outcome=y, treatment=treat)
        residual = residual_sd(X, y)
        n_bins = max(1, int(params.get("n_bins", 10)))
        arms = []
        for value in (0.0, 1.0):
            mask = treat == value
            A = np.column_stack([np.ones(int(mask.sum())), X[mask]])
            coef, *_ = np.linalg.lstsq(A, y[mask], rcond=None)
            arms.append(np.column_stack([np.ones(len(y)), X]) @ coef)
        uplift = arms[1] - arms[0]
        # Stable descending sort: tied uplift values keep their input row order.
        order = np.argsort(-uplift, kind="stable")
        t_sorted = treat[order]
        y_sorted = y[order]
        n = len(order)
        # Evaluate at cumulative sample counts, ceil(j * n / n_bins), so the last
        # point is exactly k = n and its fraction is exactly 1.0.
        counts = sorted({
            min(n, max(1, -(-j * n // n_bins)))
            for j in range(1, n_bins + 1)
        })
        fractions, gains, qini = [], [], []
        for k in counts:
            head_t = t_sorted[:k]
            head_y = y_sorted[:k]
            nt = float((head_t == 1).sum())
            nc = float((head_t == 0).sum())
            if nt == 0.0 or nc == 0.0:
                gain = 0.0
            else:
                gain = float(head_y[head_t == 1].sum()) / nt - float(head_y[head_t == 0].sum()) / nc
            fraction = float(k) / n
            fractions.append(fraction)
            gains.append(gain)
            qini.append(gain * fraction)
        rows = [[fraction, gain, gain * fraction]
                for fraction, gain in zip(fractions, gains)]
        entry = [f"q{k}" for k in counts]
        out = table(entry, rows, ["fraction", "uplift_sum", "qini"])
        self._export_data = {
            "n_samples": int(n),
            "n_bins": len(counts),
            "n_ties": int(n - np.unique(uplift).size),
            "tie_handling": "stable sort on descending uplift; tied values keep their input row order",
            "qini_definition": "cumulative uplift per sample = prefix size * prefix mean uplift / n_samples",
            "counts": [int(k) for k in counts],
            "fractions": [float(value) for value in fractions],
            "uplift_sum": [float(value) for value in gains],
            "qini": [float(value) for value in qini],
        }
        self._export_data["residual_sd"] = float(residual)
        self._export_data["covariates"] = list(kept_columns)
        self._export_data["dropped_columns"] = list(dropped_columns)
        out.info = {
            "n_ties": self._export_data["n_ties"],
            "tie_handling": self._export_data["tie_handling"],
            "qini_definition": self._export_data["qini_definition"],
            "residual_sd": self._export_data["residual_sd"],
            "covariates": self._export_data["covariates"],
            "dropped_columns": self._export_data["dropped_columns"],
        }
        ctx[str(params.get("output", "output"))] = out

    def export(self, ctx):
        return getattr(self, "_export_data", {})

