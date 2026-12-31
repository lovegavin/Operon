"""Backbone generation with the official RFdiffusion ``run_inference.py``."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import shutil
import sys
try:
    from operonsi.bytecode import io_path
except ImportError:  # legacy application (<=3.1.0)
    from operonsi.bytecode import io_path
from pathlib import Path

import numpy as np

from src.core.errors import StepError
from src.core.forms.form import Form
from src.reader import read_source
from src.task.step.base import Step
from src.task.step.steps import _port_inputs
from src.task.step.steps._resources_common import require
from src.task.step.steps._native_results import output_directory, result_file, remember_native

_CONTOG = re.compile(r"^[A-Za-z0-9/,()\- ]*$")


def parse_contigs(text: str) -> str:
    """Validate an RFdiffusion contig expression and return it stripped."""

    value = (text or "").strip()
    if not value:
        raise StepError(
            "rfdiffusion_design: contigs is required, for example 'A1-100' or "
            "'50-80 A1-100,0'"
        )
    if not _CONTOG.match(value):
        raise StepError(
            f"rfdiffusion_design: contigs {value!r} contains characters RFdiffusion "
            "does not accept (letters, digits, '-', '/', ',', parentheses and spaces)"
        )
    if not re.search(r"\d", value):
        raise StepError(f"rfdiffusion_design: contigs {value!r} declares no residue range")
    return value


def design_paths(outdir: Path, stem: str = "design") -> list[Path]:
    """PDB files written by RFdiffusion, ordered by design index."""

    matches = sorted(outdir.glob(f"{stem}*.pdb")) or sorted(outdir.glob("*.pdb"))

    def index(path: Path) -> int:
        tail = path.stem[len(stem):] if path.stem.startswith(stem) else path.stem
        digits = re.findall(r"\d+", tail)
        return int(digits[-1]) if digits else 0

    return sorted(matches, key=index)


def parse_hotspots(text: str) -> str:
    """Normalise ``A45,B67`` hotspot residues for ``ppi.hotspot_res``."""
    value = ",".join(part.strip() for part in str(text or "").split(",") if part.strip())
    for part in value.split(",") if value else []:
        if not re.fullmatch(r"[A-Za-z0-9]{1,4}[-:]?[0-9]+", part):
            raise StepError(
                f"rfdiffusion_design: hotspot {part!r} must look like A45 or A45-47"
            )
    return value


def design_command(
    params: dict,
    runner: Path,
    structure: Path | None,
    outdir: Path,
) -> list[str]:
    """Build the hydra command line for ``run_inference.py``."""

    command = [
        str(params.get("python_executable") or "python"),
        str(runner),
        f"inference.output_prefix={(outdir / 'design').as_posix()}",
        f"inference.num_designs={int(params.get('num_designs') or 1)}",
        f"contigmap.contigs=[{parse_contigs(str(params.get('contigs') or ''))}]",
    ]
    if structure is not None:
        command.append(f"inference.input_pdb={structure.as_posix()}")
    hotspots = parse_hotspots(str(params.get("hotspots") or ""))
    if hotspots:
        command.append(f"ppi.hotspot_res=[{hotspots}]")
    checkpoint = str(params.get("checkpoint") or "").strip()
    if hotspots and not checkpoint:
        raise StepError(
            "rfdiffusion_design: hotspot runs need checkpoint="
            "<path to Complex_beta_ckpt.pt>; the default "
            "Complex_base_ckpt.pt is not distributed"
        )
    if checkpoint:
        command.append(f"inference.ckpt_override_path={checkpoint}")
    return command


def stack_designs(paths: list[Path]) -> tuple[np.ndarray, dict, dict]:
    """Stack the design tables into one ``[design, atom, field]`` array."""

    frames: list[np.ndarray] = []
    design_labels: dict[str, int] = {}
    atom_labels: dict[str, int] = {}
    field_labels: dict[str, int] = {}
    encoders: dict = {}
    summary: list[dict] = []
    for index, path in enumerate(paths):
        form = read_source(path, ["atom", "field"], {"atom": "auto", "field": "builtin"})
        if not field_labels:
            field_labels = dict(form.labels["field"])
            # The readers label-encode text columns (chain, resname, atom_name, ...) and keep the
            # inverse maps in info["encoders"]; dropping them turns a re-emitted PDB into raw
            # numeric codes.
            encoders = dict((form.info or {}).get("encoders") or {})
        elif dict(form.labels["field"]) != field_labels:
            raise StepError("rfdiffusion_design: the designs carry different field columns")
        ordered = sorted(form.labels["atom"].items(), key=lambda item: item[1])
        if not atom_labels:
            for position in range(len(ordered)):
                atom_labels[f"atom{position + 1}"] = position
        elif len(ordered) != len(atom_labels):
            raise StepError(
                f"rfdiffusion_design: design {index + 1} has {len(ordered)} atoms, "
                f"expected {len(atom_labels)}; the designs of one run must share an atom set, "
                "or set design_index to keep a single design"
            )
        design_labels[f"design{index + 1}"] = index
        frames.append(np.asarray(form.data, dtype=np.float32))
        summary.append(
            {"index": index + 1, "path": path.name, "n_atoms": int(form.data.shape[0])}
        )
    data = (
        np.stack(frames, axis=0)
        if frames
        else np.zeros((0, 0, len(field_labels)), dtype=np.float32)
    )
    labels = {"design": design_labels, "atom": atom_labels, "field": field_labels}
    return data, labels, {
        "designs": summary,
        "n_atoms": int(data.shape[1]) if frames else 0,
        "encoders": encoders,
    }


class RfdiffusionDesignStep(Step):
    """Generate protein backbones with the official RFdiffusion runner."""

    provider = "operonsi-core"

    parameters_file = "rfdiffusion_design.RfdiffusionDesignStep.parameters.json"

    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
    ],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "rfdiffusion_design",
        "version": "1.0.0",
        "kind": "operator",
        "title": "RFdiffusion backbone design",
        "description": (
            "Run the official RFdiffusion run_inference.py for a contig expression and "
            "return the generated backbones as an all-atom table: [design, atom, field] for "
            "every design, or [atom, field] when design_index selects a single one."
        ),
        "category": "Machine Learning",
        "icon": "ShareNetwork",
        "contracts": {
            "version": 1,
            "inputs": [{'version': 1, 'numeric': True, 'dims': [{'param': 'atom_dim', 'default': 'atom'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': [], 'ndim': 2},
    ],
            "output": {
                "mode": "declare",
                # One selected design is [atom, field] and a stacked set is
                # [design, atom, field], so the declaration cannot pin a dimensionality.
                "schema": {
                    "numeric": True,
                    "info_open": True,
                    "axis_info_open": True,
                },
            },
        },
        "resources": {"memory_modes": ["full"], "estimate": "estimate_memory"},
        "dependencies": ["numpy>=1.24"],
        "dependency_imports": ["numpy"],
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
    }

    def run(self, ctx, inputs) -> None:
        params = dict(ctx.step_params)
        if inputs:
            params['structure_path'] = _port_inputs.structure(inputs[0], params.get('structure_path'), self.name)
        out_name = str(params.get("output") or "designs")
        structure_text = str(params.get("structure_path") or "").strip()
        structure: Path | None = None
        if structure_text:
            structure = Path(structure_text).expanduser().resolve()
            if not structure.is_file():
                raise StepError(
                    f"rfdiffusion_design: structure_path {structure} is not a file"
                )
        parse_contigs(str(params.get("contigs") or ""))
        parse_hotspots(str(params.get("hotspots") or ""))

        root_text = str(params.get("rfdiffusion_path") or "").strip()
        root = str(Path(root_text).expanduser().resolve()) if root_text else None
        _, repo = require("rfdiffusion_design", "rfdiffusion", root)
        runner = repo / "scripts" / "run_inference.py"
        if not runner.is_file():
            raise StepError(f"rfdiffusion_design: {runner} is missing from the checkout")

        python = str(params.get("python_executable") or "").strip()
        # A bare name ("python", the historical default) resolves against the bridge PATH and
        # silently loses the checkout that ships the designer, so only an explicit path picks
        # an interpreter of the operator's own.  Anything else falls back to the bundled one.
        separators = [value for value in (os.sep, os.altsep) if value]
        if python and not any(separator in python for separator in separators):
            python = ""
        if not python:
            bundled = repo / "env" / "bin" / "python"
            python = str(bundled) if bundled.is_file() else sys.executable
        params["python_executable"] = python
        timeout = int(params.get("timeout_seconds") or 3600)
        with tempfile.TemporaryDirectory(prefix="rfdiffusion_") as work:
            outdir = Path(work) / "out"
            outdir.mkdir(parents=True, exist_ok=True)
            command = design_command(params, runner, structure, outdir)
            environment = os.environ.copy()
            environment['PYTHONPATH'] = str(repo) + (os.pathsep + environment['PYTHONPATH'] if environment.get('PYTHONPATH') else '')
            interpreter = Path(python)
            lib_dirs: list[str] = []
            for prefix in (Path(sys.prefix), interpreter.parent.parent):
                for name in ('lib', 'lib64'):
                    candidate = prefix / name
                    if candidate.is_dir():
                        lib_dirs.append(str(candidate))
            if lib_dirs:
                existing = environment.get('LD_LIBRARY_PATH')
                if existing:
                    lib_dirs.append(existing)
                environment['LD_LIBRARY_PATH'] = os.pathsep.join(lib_dirs)
            try:
                completed = subprocess.run(
                    command,
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env=environment,
                )
            except FileNotFoundError as exc:
                raise StepError(
                    f"rfdiffusion_design: interpreter {python!r} is not available"
                ) from exc
            except subprocess.TimeoutExpired as exc:
                raise StepError(
                    f"rfdiffusion_design: the designer timed out after {timeout} s"
                ) from exc
            if completed.returncode != 0:
                tail = (completed.stderr or completed.stdout or "").strip()[-1500:]
                raise StepError(
                    "rfdiffusion_design: the designer failed with exit code "
                    f"{completed.returncode}: {tail}"
                )
            paths = design_paths(outdir)
            if not paths:
                raise StepError(
                    f"rfdiffusion_design: the designer produced no PDB under {outdir}"
                )
            produced = len(paths)
            selected = int(params.get("design_index") or 0)
            if selected:
                if selected < 1 or selected > produced:
                    raise StepError(
                        f"rfdiffusion_design: design_index {selected} is outside the "
                        f"{produced} design(s) the run produced"
                    )
                paths = [paths[selected - 1]]
            data, labels, extra = stack_designs(paths)
            saved_dir = output_directory(ctx, 'rfdiffusion')
            self._result_files = []
            for index, path in enumerate(paths, start=1):
                destination = saved_dir / path.name
                shutil.copyfile(io_path(path), io_path(destination))
                self._result_files.append(result_file(f'design-{index}', destination, 'pdb',
                                                       f'Backbone {index}'))
            remember_native(ctx, out_name, self._result_files)

        if selected:
            # A single design is a plain atom x field table so 2D consumers (ProteinMPNN and
            # friends) accept it; the design axis only exists for a stacked set.
            data = data[0]
            labels = {key: value for key, value in labels.items() if key != "design"}
            dims = ["atom", "field"]
        else:
            dims = ["design", "atom", "field"]
        form = Form(
            data,
            dims=dims,
            labels=labels,
            info={
                "missing_code": np.nan,
                "n_designs": produced,
                "design_index": selected,
                "n_atoms": extra["n_atoms"],
                "designs": extra["designs"],
                "encoders": extra.get("encoders") or {},
                "contigs": str(params.get("contigs") or ""),
                "rfdiffusion_path": str(repo),
            },
        )
        ctx[out_name] = form
        self._export_data = form

    def export(self, ctx) -> dict:
        form = self._export_data
        return {
            "operator": "rfdiffusion_design",
            "result_files": self._result_files,
            "n_designs": int(form.info["n_designs"]),
            "design_index": int(form.info.get("design_index") or 0),
            "designs": form.info["designs"],
        }
