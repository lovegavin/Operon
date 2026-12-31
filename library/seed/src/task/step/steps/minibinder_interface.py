"""Minibinder interface residues from a PDB coordinate form."""
from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from ._protein_common import (
    column_index,
    contact_stats,
    decode_column,
    heavy_atom_mask,
    residue_labels,
    residue_order,
    split_chains,
)


def _chain_parameter(params, plural: str, singular: str) -> list[str]:
    """Read a chain-set parameter, honouring the singular alias routes use.

    ``binder_chains`` keeps its historical default (``A``), so the singular
    spelling is only consulted when the plural one is empty or still at that
    default.  Saved workflows therefore keep their exact behaviour.
    """
    value = str(params.get(plural) or "").strip()
    alias = str(params.get(singular) or "").strip()
    if alias and (not value or value == "A"):
        value = alias
    return split_chains(value)


def _solvent_filter(form: Form, field_dim: str, excluded: set[str]):
    chain = decode_column(form, field_dim, "chain")
    resname = decode_column(form, field_dim, "resname")
    if chain is None or resname is None:
        raise StepError(
            "minibinder_interface: structure form lacks chain/resname columns"
        )
    keep = np.array(
        [str(name).strip().upper() not in excluded for name in resname],
        dtype=bool,
    )
    return chain, keep


def _resolve_chains(form, field_dim, excluded, binder_chains, target_chains):
    """Validate the requested chains against one structure and fill the gaps."""
    chain, keep = _solvent_filter(form, field_dim, excluded)
    present = {str(value).strip() for value in chain[keep]}
    if not binder_chains and not target_chains:
        raise StepError(
            "minibinder_interface: set binder_chains and/or target_chains"
        )
    for name, wanted in (
        ("binder_chains", binder_chains),
        ("target_chains", target_chains),
    ):
        missing = [item for item in wanted if item not in present]
        if missing:
            raise StepError(
                f"minibinder_interface: {name} not found in structure: "
                f"{missing}; available chains: {sorted(present)}"
            )
    if binder_chains and target_chains and set(binder_chains) & set(target_chains):
        raise StepError(
            "minibinder_interface: binder_chains and target_chains overlap"
        )
    if not target_chains:
        target_chains = [
            item for item in sorted(present) if item not in binder_chains
        ]
    if not binder_chains:
        binder_chains = [
            item for item in sorted(present) if item not in target_chains
        ]
    if not binder_chains or not target_chains:
        raise StepError(
            "minibinder_interface: could not derive disjoint binder and target chains"
        )
    return list(binder_chains), list(target_chains)


def _coordinates(form: Form, field_dim: str) -> np.ndarray:
    """Return the ``x, y, z`` columns in cartesian order."""
    indices = [column_index(form, field_dim, name) for name in ("x", "y", "z")]
    if all(index >= 0 for index in indices):
        return np.asarray(form.data)[:, indices].astype(np.float64)
    return np.asarray(form.data[:, [0, 1, 2]], dtype=np.float64)


def _interface_rows(
    form: Form,
    field_dim: str,
    binder_chains,
    target_chains,
    cutoff: float,
    min_contacts: int,
    excluded: set[str],
    *,
    strict: bool = True,
):
    """Contact profile of every binder residue of one structure."""
    chain, keep = _solvent_filter(form, field_dim, excluded)
    heavy = heavy_atom_mask(form, field_dim)
    chain_text = np.array([str(value).strip() for value in chain], dtype=object)
    binder_mask = keep & heavy & np.isin(chain_text, binder_chains)
    target_mask = keep & heavy & np.isin(chain_text, target_chains)
    if not binder_mask.any():
        raise StepError("minibinder_interface: binder selection has no heavy atoms")
    if not target_mask.any():
        raise StepError("minibinder_interface: target selection has no heavy atoms")

    coords = _coordinates(form, field_dim)
    labels = residue_labels(form, field_dim)
    target_labels = labels[target_mask]
    target_coords = coords[target_mask]
    n_target_residues = len({str(value) for value in target_labels})

    binder_idx = np.flatnonzero(binder_mask)
    binder_order = residue_order(labels[binder_idx])
    binder_atoms = {
        residue: np.array(
            [idx for idx in binder_idx if str(labels[idx]) == residue], dtype=np.int64
        )
        for residue in binder_order
    }

    rows = []
    from scipy.spatial import cKDTree

    target_tree = cKDTree(target_coords)
    for residue in binder_order:
        atoms = binder_atoms[residue]
        counts, distances = contact_stats(coords[atoms], target_coords, cutoff)
        hits = target_tree.query_ball_point(coords[atoms], r=cutoff)
        contact_residues: dict[str, None] = {}
        for positions in hits:
            for position in positions:
                contact_residues.setdefault(str(target_labels[position]), None)
        rows.append({
            "residue": residue,
            "contact_count": len(contact_residues),
            "min_distance": float(distances.min()) if distances.size else float("nan"),
        })

    interface = [row for row in rows if row["contact_count"] >= min_contacts]
    if not interface and strict:
        raise StepError(
            "minibinder_interface: no binder residue has at least "
            f"{min_contacts} target contact(s) within {cutoff} A"
        )
    interface.sort(
        key=lambda row: (-row["contact_count"], row["min_distance"], row["residue"])
    )
    return interface, binder_order, n_target_residues


def _require_structure(form: Form, atom_dim: str, field_dim: str) -> None:
    if len(form.dims) != 2 or list(form.dims) != [atom_dim, field_dim]:
        raise StepError(
            f"minibinder_interface: expected a 2-D form with dims "
            f"['{atom_dim}', '{field_dim}'], got {form.dims}"
        )


def _design_slices(stack: Form):
    """Split a ``[design, atom, field]`` stack into 2-D structure forms."""
    data = np.asarray(stack.data)
    if data.ndim == 2:
        return [(None, stack)]
    if data.ndim != 3:
        raise StepError(
            "minibinder_interface: the design stack must be 2-D or 3-D, "
            f"got {data.ndim}-D"
        )
    design_dim = str(stack.dims[0])
    atom_name = str(stack.dims[1])
    field_name = str(stack.dims[2])
    axis_labels = {}
    for dim, size in ((atom_name, data.shape[1]), (field_name, data.shape[2])):
        mapping = stack.labels.get(dim) or {}
        axis_labels[dim] = (
            {str(name): int(position) for name, position in mapping.items()}
            if mapping else {str(index): index for index in range(size)}
        )
    mapping = stack.labels.get(design_dim) or {}
    names = (
        [str(name) for name, _ in sorted(mapping.items(), key=lambda item: item[1])]
        if mapping else [f"design_{index}" for index in range(data.shape[0])]
    )
    info = dict(stack.info)
    slices = []
    for index, name in enumerate(names):
        piece = Form(
            data=data[index],
            dims=[atom_name, field_name],
            labels={dim: dict(values) for dim, values in axis_labels.items()},
            info=dict(info),
        )
        slices.append((name, piece))
    return slices


def _distance_summary(rows) -> float:
    distances = [row["min_distance"] for row in rows if np.isfinite(row["min_distance"])]
    return float(min(distances)) if distances else float("nan")


class MinibinderInterfaceStep(Step):
    provider = 'operonsi-core'
    """Report binder residues that contact a target chain set."""
    parameters_file = 'minibinder_interface.MinibinderInterfaceStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
        'id': 'minibinder_interface',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'Minibinder interface residues',
        'description': (
            'Count target residues within a heavy-atom distance cutoff of each '
            'binder residue and report the closest approach.  With two inputs the '
            'first form locates the reference complex and the second is a '
            '[design, atom, field] stack of designed complexes.'
        ),
        'category': 'Machine Learning',
        'icon': 'Intersect',
        'contracts': {
            'version': 1,
            'inputs': [
                {
                    'version': 1,
                    'numeric': True,
                    'info': {'encoders': {'type': 'object', 'optional': True}},
                    'labels': [],
                    'parallel': [],
                },
            ],
            'output': {
                'mode': 'declare',
                'schema': {
                    'numeric': True,
                    'info_open': True,
                    'axis_info_open': True,
                },
            },
        },
        'resources': {
            'memory_modes': ['full'],
            'supports_cuda': False,
            'estimate': 'estimate_memory',
        },
        'dependencies': ['numpy>=1.24', 'scipy>=1.10'],
        'dependency_imports': ['numpy', 'scipy'],
        'inputs_arity': '*',
        'outputs': [],
        'output_parameter': 'output',
    }

    def run(self, ctx: Context, inputs) -> None:
        if len(inputs) == 1:
            self._run_single(ctx, inputs[0])
            return
        if len(inputs) == 2:
            self._run_pair(ctx, inputs[0], inputs[1])
            return
        self._run_many(ctx, inputs)

    def _run_many(self, ctx: Context, inputs) -> None:
        """Summarise the interface of each folded complex independently.

        A route that fans ProteinMPNN sequences into N ColabFold folds feeds all
        complexes into one interface node.  The folds have different atom sets,
        so they cannot be stacked; this branch reports one row per complex
        instead of silently keeping only the first one.
        """
        settings = self._settings(ctx)
        atom_dim = settings["atom_dim"]
        field_dim = settings["field_dim"]
        residue_dim = settings["residue_dim"]
        design_dim = settings["design_dim"]
        cutoff = settings["cutoff"]
        min_contacts = settings["min_contacts"]
        excluded = settings["excluded"]
        self._validate_cutoff(cutoff, min_contacts)

        rows = []
        details = []
        binder_chains = settings["binder_chains"]
        target_chains = settings["target_chains"]
        for index, form in enumerate(inputs):
            _require_structure(form, atom_dim, field_dim)
            use_binder, use_target = _resolve_chains(
                form, field_dim, excluded, binder_chains, target_chains
            )
            interface, binder_order, n_target = _interface_rows(
                form, field_dim, use_binder, use_target,
                cutoff, min_contacts, excluded,
            )
            min_distance = min(
                (row["min_distance"] for row in interface), default=float("nan")
            )
            rows.append([
                len(interface),
                sum(row["contact_count"] for row in interface),
                min_distance,
            ])
            details.append({
                "design": f"design{index + 1}",
                "n_binder_residues": len(binder_order),
                "n_target_residues": n_target,
                "n_interface_residues": len(interface),
                "n_atom_contacts": sum(row["contact_count"] for row in interface),
                "interface_min_distance_angstrom": min_distance,
                "interface_residues": [row["residue"] for row in interface],
            })
        data = np.array(rows, dtype=np.float32)
        labels = {
            design_dim: {f"design{index + 1}": index for index in range(len(inputs))},
            "statistic": {
                "n_interface_residues": 0,
                "n_atom_contacts": 1,
                "interface_min_distance_angstrom": 2,
            },
        }
        info = {
            "missing_code": np.nan,
            "binder_chains": binder_chains,
            "target_chains": target_chains,
            "cutoff": cutoff,
            "min_contacts": min_contacts,
            "n_designs": len(inputs),
            "complex_interfaces": details,
            "n_interface_residues": max((row[0] for row in rows), default=0),
            "complex_interface_min_distance_angstrom": float(
                np.nanmin([row[2] for row in rows]) if rows else np.nan
            ),
        }
        self._export_data = {
            "binder_chains": binder_chains,
            "target_chains": target_chains,
            "cutoff": cutoff,
            "min_contacts": min_contacts,
            "n_designs": len(inputs),
            "n_interface_residues": int(info["n_interface_residues"]),
            "n_atom_contacts": int(sum(row[1] for row in rows)),
            "complex_interface_min_distance_angstrom": info[
                "complex_interface_min_distance_angstrom"
            ],
            "complex_interface_residues": sorted(
                {
                    residue
                    for detail in details
                    for residue in detail["interface_residues"]
                }
            ),
            "designs": [
                {
                    "design": detail["design"],
                    "n_binder_residues": detail["n_binder_residues"],
                    "n_interface_residues": detail["n_interface_residues"],
                    "n_atom_contacts": detail["n_atom_contacts"],
                    "min_distance": detail["interface_min_distance_angstrom"],
                }
                for detail in details
            ],
        }
        out = Form(
            data=data,
            dims=[design_dim, "statistic"],
            labels=labels,
            info=info,
        )
        out.validate()
        out_name = ctx.step_params.get("output", self.name)
        ctx[out_name] = out
        print(
            f"[minibinder_interface] summarised {len(inputs)} complexes; "
            f"best min distance {info['complex_interface_min_distance_angstrom']:.2f} A"
        )

    def _settings(self, ctx: Context) -> dict:
        params = ctx.step_params
        return {
            "atom_dim": params.get("atom_dim", "atom"),
            "field_dim": params.get("field_dim", "field"),
            "residue_dim": params.get("residue_dim", "residue"),
            "design_dim": params.get("design_dim", "design"),
            "binder_chains": _chain_parameter(
                params, "binder_chains", "binder_chain"
            ),
            "target_chains": _chain_parameter(
                params, "target_chains", "target_chain"
            ),
            "cutoff": float(params.get("cutoff", 5.0)),
            "min_contacts": int(params.get("min_contacts", 1)),
            "excluded": {
                name.strip().upper()
                for name in str(params.get("exclude_resnames", "HOH,WAT")).split(",")
                if name.strip()
            },
        }

    @staticmethod
    def _validate_cutoff(cutoff: float, min_contacts: int) -> None:
        if not np.isfinite(cutoff) or cutoff <= 0:
            raise StepError("minibinder_interface: cutoff must be > 0")
        if min_contacts < 1:
            raise StepError("minibinder_interface: min_contacts must be >= 1")

    def _run_single(self, ctx: Context, form: Form) -> None:
        settings = self._settings(ctx)
        atom_dim = settings["atom_dim"]
        field_dim = settings["field_dim"]
        binder_chains = settings["binder_chains"]
        target_chains = settings["target_chains"]
        cutoff = settings["cutoff"]
        min_contacts = settings["min_contacts"]
        excluded = settings["excluded"]

        self._validate_cutoff(cutoff, min_contacts)
        _require_structure(form, atom_dim, field_dim)
        binder_chains, target_chains = _resolve_chains(
            form, field_dim, excluded, binder_chains, target_chains
        )
        interface, binder_order, n_target_residues = _interface_rows(
            form, field_dim, binder_chains, target_chains,
            cutoff, min_contacts, excluded,
        )
        self._publish_single(
            ctx, settings, interface, len(binder_order),
            binder_chains, target_chains, n_target_residues,
        )

    def _run_pair(self, ctx: Context, first: Form, second: Form) -> None:
        # ``inputs[1]`` is the design stack; accept the reversed order too so a
        # saved route that lists the stack first still works.
        if np.asarray(second.data).ndim == 3:
            reference, stack = first, second
        elif np.asarray(first.data).ndim == 3:
            reference, stack = second, first
        else:
            reference, stack = first, second

        settings = self._settings(ctx)
        atom_dim = settings["atom_dim"]
        field_dim = settings["field_dim"]
        binder_chains = settings["binder_chains"]
        target_chains = settings["target_chains"]
        cutoff = settings["cutoff"]
        min_contacts = settings["min_contacts"]
        excluded = settings["excluded"]

        self._validate_cutoff(cutoff, min_contacts)
        _require_structure(reference, atom_dim, field_dim)
        binder_chains, target_chains = _resolve_chains(
            reference, field_dim, excluded, binder_chains, target_chains
        )

        slices = _design_slices(stack)
        if len(slices) == 1 and slices[0][0] is None:
            piece = slices[0][1]
            if len(piece.dims) != 2:
                raise StepError(
                    "minibinder_interface: the design stack must be 2-D or 3-D, "
                    f"got {len(piece.dims)} dims"
                )
            piece_field = str(piece.dims[1])
            binder_chains, target_chains = _resolve_chains(
                piece, piece_field, excluded, binder_chains, target_chains
            )
            interface, binder_order, n_target_residues = _interface_rows(
                piece, piece_field, binder_chains, target_chains,
                cutoff, min_contacts, excluded,
            )
            self._publish_single(
                ctx, settings, interface, len(binder_order),
                binder_chains, target_chains, n_target_residues,
                aggregate=True,
            )
            return

        results = []
        for name, piece in slices:
            piece_field = str(piece.dims[-1])
            piece_binder, piece_target = _resolve_chains(
                piece, piece_field, excluded, binder_chains, target_chains
            )
            interface, binder_order, n_target_residues = _interface_rows(
                piece, piece_field, piece_binder, piece_target,
                cutoff, min_contacts, excluded, strict=False,
            )
            results.append({
                "design": name,
                "rows": interface,
                "n_binder_residues": len(binder_order),
                "n_target_residues": n_target_residues,
                "n_atom_contacts": int(
                    sum(row["contact_count"] for row in interface)
                ),
                "min_distance": _distance_summary(interface),
            })
        self._publish_designs(
            ctx, settings, results, binder_chains, target_chains
        )

    def _publish_single(
        self,
        ctx: Context,
        settings: dict,
        interface,
        n_binder_residues: int,
        binder_chains,
        target_chains,
        n_target_residues: int,
        *,
        aggregate: bool = False,
    ) -> None:
        residue_dim = settings["residue_dim"]
        cutoff = settings["cutoff"]
        min_contacts = settings["min_contacts"]
        data = np.array(
            [[row["contact_count"], row["min_distance"]] for row in interface],
            dtype=np.float32,
        )
        info = {
            "missing_code": np.nan,
            "binder_chains": binder_chains,
            "target_chains": target_chains,
            "cutoff": cutoff,
            "min_contacts": min_contacts,
            "n_binder_residues": n_binder_residues,
            "n_interface_residues": len(interface),
            "n_target_residues": n_target_residues,
            "contacts": [
                {
                    "residue": row["residue"],
                    "contact_count": row["contact_count"],
                    "min_distance": row["min_distance"],
                }
                for row in interface
            ],
        }
        if aggregate:
            info.update({
                "n_designs": 1,
                "residue_label_mode": "single_structure",
                "n_atom_contacts": int(
                    sum(row["contact_count"] for row in interface)
                ),
                "complex_interface_min_distance_angstrom": _distance_summary(
                    interface
                ),
                "complex_interface_residues": [row["residue"] for row in interface],
            })
        out_name = ctx.step_params.get("output", self.name)
        ctx[out_name] = Form(
            data=data,
            dims=[residue_dim, "statistic"],
            labels={
                residue_dim: {
                    row["residue"]: i for i, row in enumerate(interface)
                },
                "statistic": {"contact_count": 0, "min_distance": 1},
            },
            info=info,
        )
        self._export_data = {
            "binder_chains": binder_chains,
            "target_chains": target_chains,
            "cutoff": cutoff,
            "min_contacts": min_contacts,
            "n_binder_residues": n_binder_residues,
            "n_interface_residues": len(interface),
            "n_atom_contacts": int(
                sum(row["contact_count"] for row in interface)
            ),
        }
        if aggregate:
            self._export_data.update({
                "n_designs": 1,
                "complex_interface_min_distance_angstrom": _distance_summary(
                    interface
                ),
                "complex_interface_residues": [
                    row["residue"] for row in interface
                ],
            })
        print(
            f"[minibinder_interface] {n_binder_residues} binder residues -> "
            f"{len(interface)} interface residues (cutoff {cutoff} A)"
        )

    def _publish_designs(
        self,
        ctx: Context,
        settings: dict,
        results,
        binder_chains,
        target_chains,
    ) -> None:
        design_dim = settings["design_dim"]
        residue_dim = settings["residue_dim"]
        cutoff = settings["cutoff"]
        min_contacts = settings["min_contacts"]

        residues = sorted({
            row["residue"] for result in results for row in result["rows"]
        })
        if not residues:
            raise StepError(
                "minibinder_interface: none of the "
                f"{len(results)} designs has a binder residue with at least "
                f"{min_contacts} target contact(s) within {cutoff} A"
            )
        positions = {name: index for index, name in enumerate(residues)}
        data = np.full((len(results), len(residues), 2), np.nan, dtype=np.float32)
        for row_index, result in enumerate(results):
            for row in result["rows"]:
                column = positions[row["residue"]]
                data[row_index, column, 0] = row["contact_count"]
                data[row_index, column, 1] = row["min_distance"]

        names = [str(result["design"]) for result in results]
        n_atom_contacts = int(sum(result["n_atom_contacts"] for result in results))
        min_distance = _distance_summary(
            [row for result in results for row in result["rows"]]
        )
        out_name = ctx.step_params.get("output", self.name)
        ctx[out_name] = Form(
            data=data,
            dims=[design_dim, residue_dim, "statistic"],
            labels={
                design_dim: {name: index for index, name in enumerate(names)},
                residue_dim: positions,
                "statistic": {"contact_count": 0, "min_distance": 1},
            },
            info={
                "missing_code": np.nan,
                "binder_chains": binder_chains,
                "target_chains": target_chains,
                "cutoff": cutoff,
                "min_contacts": min_contacts,
                "n_designs": len(results),
                "n_atom_contacts": n_atom_contacts,
                "complex_interface_min_distance_angstrom": min_distance,
                "complex_interface_residues": residues,
                "residue_label_mode": "union",
                "designs": [
                    {
                        "design": str(result["design"]),
                        "n_binder_residues": result["n_binder_residues"],
                        "n_target_residues": result["n_target_residues"],
                        "n_interface_residues": len(result["rows"]),
                        "n_atom_contacts": result["n_atom_contacts"],
                        "min_distance": result["min_distance"],
                    }
                    for result in results
                ],
            },
        )
        self._export_data = {
            "binder_chains": binder_chains,
            "target_chains": target_chains,
            "cutoff": cutoff,
            "min_contacts": min_contacts,
            "n_designs": len(results),
            "n_interface_residues": len(residues),
            "n_atom_contacts": n_atom_contacts,
            "complex_interface_min_distance_angstrom": min_distance,
            "complex_interface_residues": residues,
            "designs": [
                {
                    "design": str(result["design"]),
                    "n_binder_residues": result["n_binder_residues"],
                    "n_interface_residues": len(result["rows"]),
                    "n_atom_contacts": result["n_atom_contacts"],
                    "min_distance": result["min_distance"],
                }
                for result in results
            ],
        }
        print(
            f"[minibinder_interface] {len(results)} design(s) -> "
            f"{len(residues)} union interface residues (cutoff {cutoff} A)"
        )

    def export(self, ctx: Context) -> dict:
        return self._export_data
