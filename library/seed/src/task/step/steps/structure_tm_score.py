"""structure_tm_score: TM-score between a model and a reference structure."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from src.core.errors import StepError
from src.core.forms import Form
from src.reader import read_source
from src.task.step.base import Step
from src.task.step.steps._protein_common import decode_column, residue_labels
from src.task.step.steps.structure_rmsd import kabsch

STATISTICS = ("tm_score", "rmsd", "aligned_fraction", "d0")


def d0_for_length(length: int) -> float:
    """Length-dependent TM-score scale."""

    if length <= 15:
        return 0.5
    return float(max(1.24 * (length - 15) ** (1.0 / 3.0) - 1.8, 0.5))


def ca_map(
    form: Form,
    field_dim: str,
    chains: str = "",
    *,
    keep_chain: bool = False,
    allow_c1: bool = True,
    residues: frozenset[str] | None = None,
) -> dict[str, np.ndarray]:
    """Return resname:number -> C-alpha coordinates for the requested chains.

    The chain is deliberately excluded from the key by default so that
    independent copies of the same chain (for example ``A`` and ``B`` in 1MEL)
    can be matched.  Callers that score residues one by one (lDDT) pass
    ``keep_chain=True`` so that equal residue numbers in different chains do not
    collapse onto each other.  ``allow_c1`` keeps the nucleic-acid C1' atom; a
    ligand that happens to carry an atom named ``C1`` is excluded when callers
    pass ``allow_c1=False``.  ``residues`` optionally restricts the accepted
    residue names.
    """

    labels = residue_labels(form, field_dim)
    names = decode_column(form, field_dim, "atom_name")
    elements = decode_column(form, field_dim, "element")
    if names is None:
        raise StepError("structure_tm_score: the structure form carries no 'atom_name' column")
    wanted = {chain.strip() for chain in chains.split(",") if chain.strip()} if chains else None
    mapping: dict[str, np.ndarray] = {}
    for index, label in enumerate(labels):
        text = str(label)
        parts = text.split(":")
        chain = parts[0]
        if wanted is not None and chain not in wanted:
            continue
        resname = parts[1].upper() if len(parts) >= 3 else ""
        if residues is not None and resname not in residues:
            continue
        atom = str(names[index]).strip().upper()
        element = str(elements[index]).strip().upper() if elements is not None else ""
        is_ca = atom == "CA" and element in ("C", "")
        is_c1 = allow_c1 and atom == "C1" and element in ("C", "")
        if is_ca or is_c1:
            key = ":".join(parts[1:]) if len(parts) >= 3 else text
            if keep_chain:
                key = f"{chain}:{key}"
            if key in mapping:
                continue
            mapping[key] = np.asarray(form.data[index, :3], dtype=float)
    if not mapping:
        raise StepError("structure_tm_score: no C-alpha atoms were found for the requested chains")
    return mapping


def match_residues(model: dict[str, np.ndarray], reference: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Match residues by chain:number label and return the two coordinate arrays."""

    shared = sorted(
        set(model) & set(reference),
        key=lambda item: int("".join(char for char in str(item).split(":")[-1] if char.isdigit()) or 0),
    )
    if len(shared) < 10:
        raise StepError(
            f"structure_tm_score: only {len(shared)} residues are shared between the two structures; at least 10 are required"
        )
    first = np.asarray([model[label] for label in shared], dtype=float)
    second = np.asarray([reference[label] for label in shared], dtype=float)
    return first, second, shared


def tm_score(mobile: np.ndarray, reference: np.ndarray, *, cutoff: float = 4.5, iterations: int = 30) -> tuple[float, float, float, float]:
    """Iteratively superpose and compute TM-score, RMSD, aligned fraction and d0."""

    length = len(mobile)
    d0 = d0_for_length(length)
    weights = np.ones(length, dtype=float)
    rotation = np.eye(3)
    translation = np.zeros(3)
    for _ in range(iterations):
        selected = weights > 0.5
        if selected.sum() < 3:
            break
        rotation, translation, _rmsd = kabsch(mobile[selected], reference[selected])
        moved = (rotation @ mobile.T).T + translation
        distances = np.linalg.norm(moved - reference, axis=1)
        new_weights = (distances < cutoff).astype(float)
        if np.array_equal(new_weights, weights):
            break
        weights = new_weights
    rotation, translation, rmsd = kabsch(mobile[weights > 0.5], reference[weights > 0.5]) if weights.sum() >= 3 else (rotation, translation, 0.0)
    moved = (rotation @ mobile.T).T + translation
    distances = np.linalg.norm(moved - reference, axis=1)
    score = float(np.sum(1.0 / (1.0 + (distances / d0) ** 2)) / length)
    aligned = float((distances < cutoff).mean())
    return score, float(rmsd), aligned, d0


class StructureTmScoreStep(Step):
    provider = "operonsi-core"
    parameters_file = "structure_tm_score.StructureTmScoreStep.parameters.json"
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "structure_tm_score",
        "version": "1.0.1",
        "kind": "operator",
        "title": "TM-score 结构相似度",
        "description": (
            "Superpose a model structure onto a reference by C-alpha atoms and report "
            "the length-normalised TM-score with iterative distance weighting."
        ),
        "category": "Structure",
        "icon": "ShareNetwork",
        "contracts": {
            "version": 1,
            "inputs": [
                {
                    "version": 1,
                    "numeric": True,
                    "dims": [{"param": "atom_dim"}, {"param": "field_dim"}],
                    "labels": [],
                    "parallel": [],
                    "ndim": 2,
                }
            ],
            "output": {"mode": "declare", "schema": {"ndim": 2, "numeric": True, "info_open": True, "axis_info_open": False}},
        },
        "resources": {"memory_modes": ["full"], "estimate": "estimate_memory"},
        "dependencies": [],
        "dependency_imports": [],
        "inputs_arity": '*', 
        "outputs": [],
        "output_parameter": "output",
    }

    def run(self, ctx, inputs):
        params = ctx.step_params
        form = inputs[0]
        if not isinstance(form, Form) or form.data.size == 0:
            raise StepError("structure_tm_score: the model form is empty")
        if len(inputs) > 2:
            raise StepError(
                f"structure_tm_score: expects a model and at most one reference stack, "
                f"got {len(inputs)} inputs"
            )
        field_dim = str(params.get("field_dim", "field"))
        if len(inputs) == 2:
            references = _structure_slices(inputs[1])
            if not references:
                raise StepError("structure_tm_score: the reference form is empty")
        else:
            reference_path = str(params.get("reference_path", "")).strip()
            if not reference_path:
                raise StepError("structure_tm_score: reference_path is required")
            path = Path(reference_path).expanduser()
            if not path.is_file():
                raise StepError(f"structure_tm_score: reference_path {path} is not a file")
            references = [(None, read_source(str(path), ["atom", "field"], {"atom": "auto", "field": "builtin"}))]
        mobile_map = ca_map(form, field_dim, str(params.get("model_chains", "")))
        reference_chains = str(params.get("reference_chains", ""))
        cutoff = float(params.get("cutoff", 4.5))
        iterations = int(params.get("iterations", 30))
        scored = []
        failures = []
        for label, reference in references:
            try:
                reference_map = ca_map(reference, field_dim, reference_chains)
                mobile, target, shared = match_residues(mobile_map, reference_map)
                score, rmsd, aligned, d0 = tm_score(mobile, target, cutoff=cutoff, iterations=iterations)
            except StepError as exc:
                if len(references) == 1:
                    raise
                failures.append({"reference": label, "error": str(exc)})
                continue
            scored.append({
                "reference": label,
                "statistics": {"tm_score": score, "rmsd": rmsd, "aligned_fraction": aligned, "d0": d0},
                "n_residues": len(shared),
                "shared": shared,
            })
        if not scored:
            first = failures[0]["error"] if failures else "unknown error"
            raise StepError(
                f"structure_tm_score: none of the {len(references)} reference structures could be scored; "
                f"first error: {first}"
            )
        best = max(scored, key=lambda item: item["statistics"]["tm_score"])
        statistics = dict(best["statistics"])
        output_dim = str(params.get("model_dim", "model"))
        out_name = str(params.get("output", "tm"))
        summary = [{"reference": item["reference"], **item["statistics"]} for item in scored]
        info = {
            "missing_code": np.nan,
            "n_residues": best["n_residues"],
            "d0": statistics["d0"],
            "residues": best["shared"],
            "n_reference": len(scored),
            "best_reference": best["reference"],
            "reference_statistics": summary,
        }
        if failures:
            info["reference_failures"] = failures
        ctx[out_name] = Form(
            data=np.asarray([[statistics[name] for name in STATISTICS]], dtype=np.float32),
            dims=[output_dim, "statistic"],
            labels={output_dim: {str(params.get("model_label", "model")): 0}, "statistic": {name: index for index, name in enumerate(STATISTICS)}},
            info=info,
        )
        self._export_data = {
            "statistics": statistics,
            "n_residues": best["n_residues"],
            "shared": best["shared"],
            "n_reference": len(scored),
            "best_reference": best["reference"],
            "references": summary,
            "failed_references": failures,
        }

    def export(self, ctx):
        return getattr(self, "_export_data", {})


def _structure_slices(stack):
    """Split a structure stack into 2-D forms, one per model."""

    if not isinstance(stack, Form):
        raise StepError(
            f"structure_tm_score: the reference input must be a form, got {type(stack).__name__}"
        )
    data = np.asarray(stack.data)
    if data.ndim == 2:
        return [("reference", stack)]
    if data.ndim != 3:
        raise StepError(
            f"structure_tm_score: the reference form must be two or three dimensional, got {data.ndim}"
        )
    model_dim = stack.dims[0]
    mapping = stack.labels.get(model_dim, {})
    order = (
        sorted(mapping.items(), key=lambda item: item[1])
        if mapping
        else [(f"{model_dim}_{index}", index) for index in range(data.shape[0])]
    )
    labels = {key: dict(value) for key, value in stack.labels.items() if key != model_dim}
    slices = []
    for name, index in order:
        index = int(index)
        if not 0 <= index < data.shape[0]:
            continue
        slices.append((
            str(name),
            Form(data=data[index], dims=list(stack.dims[1:]), labels=labels, info=dict(stack.info)),
        ))
    return slices
