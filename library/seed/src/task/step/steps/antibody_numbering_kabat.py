"""Kabat residue numbering for VH/VHH sequences."""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from ._protein_common import ensure_sequence_codes
from ._sequence_common import decode_sequences
from .antibody_cdr_kabat import _template_mapping, kabat_regions

# Kabat codes for the 133 positions of the reference VH/VHH template, taken
# from ANARCI (abnumber 0.4.4, scheme='kabat').  The table is static so that
# numbering needs neither HMMER nor the ANARCI database at run time.
_TEMPLATE_KABAT_CODES = (
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "20",
    "21",
    "22",
    "23",
    "24",
    "25",
    "26",
    "27",
    "28",
    "29",
    "30",
    "31",
    "32",
    "33",
    "34",
    "35",
    "36",
    "37",
    "38",
    "39",
    "40",
    "41",
    "42",
    "43",
    "44",
    "45",
    "46",
    "47",
    "48",
    "49",
    "50",
    "51",
    "52",
    "52A",
    "53",
    "54",
    "55",
    "56",
    "57",
    "58",
    "59",
    "60",
    "61",
    "62",
    "63",
    "64",
    "65",
    "66",
    "67",
    "68",
    "69",
    "70",
    "71",
    "72",
    "73",
    "74",
    "75",
    "76",
    "77",
    "78",
    "79",
    "80",
    "81",
    "82",
    "82A",
    "82B",
    "82C",
    "83",
    "84",
    "85",
    "86",
    "87",
    "88",
    "89",
    "90",
    "91",
    "92",
    "93",
    "94",
    "95",
    "96",
    "97",
    "98",
    "99",
    "100",
    "100A",
    "100B",
    "100C",
    "100D",
    "100E",
    "100F",
    "100G",
    "100H",
    "100I",
    "100J",
    "100K",
    "100L",
    "100M",
    "100N",
    "100O",
    "100P",
    "101",
    "102",
    "103",
    "104",
    "105",
    "106",
    "107",
    "108",
    "109",
    "110",
    "111",
    "112",
    "113",
)

_STATISTICS = ("kabat_number", "insertion_index", "region_index", "is_cdr")
# Per-sequence summary used when the input holds more than one VH/VHH sequence.
_SUMMARY_STATISTICS = ("cdr1_len", "cdr2_len", "cdr3_len", "n_numbered")
# A complete VH/VHH domain is far longer than this; shorter inputs are
# reported as partial fragments instead of being given invented CDR boundaries.
_COMPLETE_DOMAIN_LENGTH = 80
REGIONS = ("FR1", "CDR1", "FR2", "CDR2", "FR3", "CDR3", "FR4")


def _region_lookup(sequence: str) -> tuple[dict[int, int], dict[str, tuple[int, int]]]:
    """Map each 1-based query position to its region index and back to spans."""

    spans: dict[str, tuple[int, int]] = {}
    lookup: dict[int, int] = {}
    for index, (name, start, end, _residues) in enumerate(kabat_regions(sequence), start=1):
        spans[name] = (start, end)
        for position in range(start, end + 1):
            lookup[position] = index
    return lookup, spans


def _span_length(spans: dict[str, tuple[int, int]], name: str) -> int:
    """Length in residues of one Kabat region span (inclusive bounds)."""
    span = spans.get(name)
    if not span:
        return 0
    return max(int(span[1]) - int(span[0]) + 1, 0)


def _fragment_rows(sequence: str) -> tuple[list[dict], int]:
    """Number whatever a short fragment aligns to; never invent CDR spans.

    Residues without a template match keep ``kabat_number = -1`` and an empty
    ``kabat_code``/``region`` so callers can tell them apart from real hits.
    """

    cleaned = str(sequence or "").strip().upper()
    if not cleaned:
        return [], 0
    try:
        numbered, _spans = numbering_rows(cleaned)
    except StepError:
        numbered = []
    by_position = {int(row["position"]): row for row in numbered}
    rows: list[dict] = []
    mapped = 0
    for position, residue in enumerate(cleaned, start=1):
        row = by_position.get(position)
        number = int(row["kabat_number"]) if row is not None else -1
        if number > 0:
            mapped += 1
        rows.append(
            {
                "position": position,
                "residue": residue,
                "kabat_number": number,
                "insertion_index": int(row["insertion_index"]) if row is not None else -1,
                "kabat_code": str(row["kabat_code"]) if number > 0 else "",
                "region_index": int(row["region_index"]) if number > 0 else -1,
                "region": "",
                "is_cdr": 0,
            }
        )
    return rows, mapped



def numbering_rows(
    sequence: str,
) -> tuple[list[dict], dict[str, tuple[int, int]]]:
    """Return one record per residue with its Kabat number and region."""

    cleaned = str(sequence or "").strip().upper()
    if not cleaned:
        raise StepError("antibody_numbering_kabat: sequence must not be empty")
    mapping, identity = _template_mapping(cleaned)
    if not mapping:
        raise StepError(
            "antibody_numbering_kabat: the sequence does not align to the "
            "reference VH/VHH template"
        )
    lookup, spans = _region_lookup(cleaned)
    inverse = {query: template for template, query in mapping.items()}
    rows: list[dict] = []
    previous = -1
    insertion = 0
    for query in range(len(cleaned)):
        template = inverse.get(query)
        if template is None:
            insertion += 1
            number = max(previous + 1, 1)
            code = f"{number}{chr(ord('A') + insertion - 1)}"
            suffix = insertion - 1
        else:
            insertion = 0
            previous = template
            code = _TEMPLATE_KABAT_CODES[template]
            digits = "".join(char for char in code if char.isdigit())
            number = int(digits)
            suffix = len(code) - len(digits)
        region = lookup.get(query + 1)
        rows.append(
            {
                "position": query + 1,
                "residue": cleaned[query],
                "kabat_number": number,
                "insertion_index": suffix,
                "kabat_code": code,
                "region_index": int(region or 0),
                "region": REGIONS[region - 1] if region else "unassigned",
                "is_cdr": 1 if region and "CDR" in REGIONS[region - 1] else 0,
            }
        )
    if not rows:
        raise StepError("antibody_numbering_kabat: no residue could be numbered")
    return rows, spans


class AntibodyNumberingKabatStep(Step):
    """Number a VH/VHH sequence with the Kabat scheme."""

    provider = "operonsi-core"
    parameters_file = "antibody_numbering_kabat.AntibodyNumberingKabatStep.parameters.json"
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "antibody_numbering_kabat",
        "version": "1.0.0",
        "kind": "operator",
        "title": "Kabat numbering",
        "description": (
            "Align a VH/VHH sequence to the Kabat reference template and return "
            "one row per residue with its Kabat number, insertion suffix and "
            "framework/CDR region assignment."
        ),
        "category": "Machine Learning",
        "icon": "Dna",
        "contracts": {
            "version": 1,
            "inputs": [
                {
                    "version": 1,
                    "numeric": False,
                    "info": {},
                    "dims": [],
                    "labels": [],
                    "parallel": [],
                }
            ],
            "output": {
                "mode": "declare",
                "schema": {
                    "ndim": 2,
                    "numeric": True,
                    "info_open": True,
                    "axis_info_open": True,
                },
            },
        },
        "resources": {
            "memory_modes": ["full"],
            "supports_cuda": False,
            "estimate": "estimate_memory",
        },
        "dependencies": ["numpy>=1.24", "biopython>=1.80"],
        "dependency_imports": [],
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
    }

    def run(self, ctx: Context, inputs) -> None:
        params = ctx.step_params
        sequence_dim = str(params.get("sequence_dim", "sequence")).strip() or "sequence"
        position_dim = str(params.get("position_dim", "position")).strip() or "position"
        out_name = params.get("output", self.name)

        form = ensure_sequence_codes(inputs[0], sequence_dim, position_dim)
        sequences = decode_sequences(form, sequence_dim, position_dim)
        if not sequences:
            raise StepError("antibody_numbering_kabat: the input form has no sequences")
        ordered = dict(sorted(form.labels[sequence_dim].items(), key=lambda item: item[1]))
        sequence_names = [str(name) for name in ordered]
        if len(sequences) > 1:
            self._run_multi_sequence(
                ctx, out_name, sequence_dim, sequence_names, sequences
            )
            return
        if len(sequences[0]) < _COMPLETE_DOMAIN_LENGTH:
            self._run_fragment(ctx, out_name, sequences[0], sequence_names)
            return
        rows, spans = numbering_rows(sequences[0])
        sequence_label = sequence_names[0] if sequence_names else "sequence"
        data = np.asarray(
            [
                (
                    float(row["kabat_number"]),
                    float(row["insertion_index"]),
                    float(row["region_index"]),
                    float(row["is_cdr"]),
                )
                for row in rows
            ],
            dtype=np.float32,
        )
        form_out = Form(
            data=data,
            dims=["position", "statistic"],
            labels={
                "position": {
                    f"{sequence_label}:{row['kabat_code']}": index
                    for index, row in enumerate(rows)
                },
                "statistic": {name: index for index, name in enumerate(_STATISTICS)},
            },
            info={
                "sequence": sequences[0],
                "n_residues": len(rows),
                "n_numbered": len(rows),
                "domain_complete": True,
                "mode": "complete_domain",
                "kabat_codes": [row["kabat_code"] for row in rows],
                "residues": [row["residue"] for row in rows],
                "regions": [row["region"] for row in rows],
                "region_spans": {name: list(span) for name, span in spans.items()},
                "n_cdr": sum(int(row["is_cdr"]) for row in rows),
            },
        )
        ctx[out_name] = form_out
        self._export_data = {
            "n_sequences": 1,
            "n_residues": len(rows),
            "n_numbered": len(rows),
            "domain_complete": True,
            "mode": "complete_domain",
            "n_cdr": int(sum(row["is_cdr"] for row in rows)),
            "cdr1": list(spans.get("CDR1", (0, 0))),
            "cdr3": list(spans.get("CDR3", (0, 0))),
            "cdr1_len": _span_length(spans, "CDR1"),
            "cdr2_len": _span_length(spans, "CDR2"),
            "cdr3_len": _span_length(spans, "CDR3"),
            "output_mode": "per_residue",
        }
        print(f"[{self.name}] numbered {len(rows)} residue(s)")

    def _run_fragment(
        self,
        ctx: Context,
        out_name: str,
        sequence: str,
        sequence_names: list[str],
    ) -> None:
        """Publish an honest partial-fragment numbering for a short sequence.

        A VH/VHH domain shorter than ``_COMPLETE_DOMAIN_LENGTH`` cannot carry the
        seven Kabat regions, so no CDR boundary is reported: residues keep
        whatever template mapping exists and everything else stays unmapped
        instead of receiving an invented Kabat code.
        """

        label = sequence_names[0] if sequence_names else "sequence"
        rows, mapped = _fragment_rows(sequence)
        data = np.asarray(
            [
                (
                    float(row["kabat_number"]),
                    float(row["insertion_index"]),
                    float(row["region_index"]),
                    float(row["is_cdr"]),
                )
                for row in rows
            ],
            dtype=np.float32,
        )
        position_labels: dict[str, int] = {}
        for index, row in enumerate(rows):
            code = str(row["kabat_code"] or "")
            key = f"{label}:{code}" if code else f"{label}:-{row['position']}"
            if key in position_labels:
                key = f"{key}#{index}"
            position_labels[key] = index
        form_out = Form(
            data=data,
            dims=["position", "statistic"],
            labels={
                "position": position_labels,
                "statistic": {name: index for index, name in enumerate(_STATISTICS)},
            },
            info={
                "sequence": sequence,
                "n_residues": len(rows),
                "n_numbered": mapped,
                "domain_complete": False,
                "mode": "partial_fragment",
                "kabat_codes": [row["kabat_code"] for row in rows],
                "residues": [row["residue"] for row in rows],
                "regions": [row["region"] for row in rows],
                "region_spans": {},
                "cdr_lengths": {"CDR1": None, "CDR2": None, "CDR3": None},
                "n_cdr": 0,
            },
        )
        ctx[out_name] = form_out
        self._export_data = {
            "n_sequences": 1,
            "n_residues": len(rows),
            "n_numbered": mapped,
            "n_cdr": 0,
            "domain_complete": False,
            "mode": "partial_fragment",
            "sequence_length": len(sequence),
            "cdr1": None,
            "cdr3": None,
            "cdr1_len": None,
            "cdr2_len": None,
            "cdr3_len": None,
            "output_mode": "partial_fragment",
        }
        print(
            f"[{self.name}] fragment of {len(sequence)} residue(s): "
            f"{mapped} position(s) mapped, CDR lengths not reported"
        )

    def _run_multi_sequence(
        self,
        ctx: Context,
        out_name: str,
        sequence_dim: str,
        sequence_names: list[str],
        sequences: list[str],
    ) -> None:
        """Number every input sequence and publish one row of CDR statistics."""
        rows: list[list[float]] = []
        spans_per_sequence: dict[str, dict[str, list[int]]] = {}
        numbered: list[int] = []
        failed: list[dict] = []
        fragments: list[str] = []
        for name, sequence in zip(sequence_names, sequences):
            if len(sequence) < _COMPLETE_DOMAIN_LENGTH:
                # Honest degradation: keep the template mapping, never report
                # CDR lengths for an incomplete domain.
                residue_rows, mapped = _fragment_rows(sequence)
                fragments.append(name)
                spans_per_sequence[name] = {}
                rows.append(
                    [float("nan"), float("nan"), float("nan"), float(mapped)]
                )
                if mapped:
                    numbered.append(mapped)
                continue
            try:
                residue_rows, spans = numbering_rows(sequence)
            except StepError as exc:
                failed.append({"sequence": name, "reason": str(exc)})
                spans_per_sequence[name] = {}
                rows.append([float("nan"), float("nan"), float("nan"), 0.0])
                continue
            spans_per_sequence[name] = {
                region: [int(span[0]), int(span[1])] for region, span in spans.items()
            }
            rows.append([
                float(_span_length(spans, "CDR1")),
                float(_span_length(spans, "CDR2")),
                float(_span_length(spans, "CDR3")),
                float(len(residue_rows)),
            ])
            numbered.append(len(residue_rows))
        if not numbered and not fragments:
            raise StepError(
                "antibody_numbering_kabat: none of the "
                f"{len(sequences)} input sequences align to the Kabat template"
            )
        data = np.asarray(rows, dtype=np.float32)
        form_out = Form(
            data=data,
            dims=[sequence_dim, "statistic"],
            labels={
                sequence_dim: {
                    name: index for index, name in enumerate(sequence_names)
                },
                "statistic": {
                    name: index for index, name in enumerate(_SUMMARY_STATISTICS)
                },
            },
            info={
                "missing_code": np.nan,
                "output_mode": "per_sequence_summary",
                "n_sequences": len(sequence_names),
                "n_numbered_sequences": len(numbered),
                "region_spans": spans_per_sequence,
                "failed_sequences": failed,
                "domain_complete": not fragments,
                "mode": (
                    "partial_fragment" if fragments else "per_sequence_summary"
                ),
                "partial_sequences": fragments,
            },
        )
        cdr_lengths = {
            name: (
                None
                if name in fragments
                else {
                    statistic: rows[index][position]
                    for position, statistic in enumerate(_SUMMARY_STATISTICS)
                }
            )
            for index, name in enumerate(sequence_names)
        }
        ctx[out_name] = form_out
        self._export_data = {
            "n_sequences": len(sequence_names),
            "n_numbered_sequences": len(numbered),
            "statistics": list(_SUMMARY_STATISTICS),
            "cdr_lengths": cdr_lengths,
            "domain_complete": not fragments,
            "mode": (
                "partial_fragment" if fragments else "per_sequence_summary"
            ),
            "partial_sequences": fragments,
            "failed_sequences": failed,
            "output_mode": "per_sequence_summary",
        }
        print(
            f"[{self.name}] numbered {len(numbered)} of {len(sequence_names)} sequence(s)"
        )

    def export(self, ctx: Context) -> dict:
        return getattr(self, "_export_data", {})
