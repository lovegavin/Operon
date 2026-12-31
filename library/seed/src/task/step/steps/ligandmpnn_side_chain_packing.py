"""Side-chain packing through the official LigandMPNN packer."""

from __future__ import annotations
from ._device_common import resolve_device

import json
import shutil
import subprocess
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.reader import read_source
from src.task.step.base import Step
from src.task.step.steps import _port_inputs
from src.task.step.steps._envpython import environment_python
from src.task.step.steps._native_results import output_directory, remember_native, result_file



_STANDARD_AA = {
    "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
    "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL",
}


def _residue_identities(path: Path) -> dict[tuple[str, int, str], str]:
    """Map (chain, author number, insertion code) to the residue name."""
    identities: dict[tuple[str, int, str], str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        name = line[17:20].strip()
        if name not in _STANDARD_AA:
            continue
        try:
            number = int(line[22:26])
        except ValueError:
            continue
        identities.setdefault((line[21], number, line[26].strip()), name)
    return identities


def _native_residue_tokens(path: Path, chains: str) -> str:
    """Return ``A1 A2 ...`` tokens for every amino-acid residue, in file order.

    The upstream packer redesigns the sequence before packing side chains; passing
    every native residue through ``--fixed_residues`` keeps the input sequence and
    turns the run into a true repack.
    """

    wanted = {c.strip() for c in chains.replace(",", " ").split() if c.strip()}
    tokens: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(("ATOM", "HETATM")):
            continue
        resname = line[17:20].strip().upper()
        if resname not in _STANDARD_AA:
            continue
        chain = line[21].strip()
        if wanted and chain not in wanted:
            continue
        resseq = line[22:26].strip()
        icode = line[26].strip() if len(line) > 26 else ""
        if not resseq:
            continue
        try:
            resseq = str(int(resseq))
        except ValueError:
            pass
        key = (chain, resseq, icode)
        if key in seen:
            continue
        seen.add(key)
        tokens.append(f"{chain}{resseq}{icode}")
    return " ".join(tokens)


class LigandmpnnSideChainPackingStep(Step):
    """Pack side chains of a fixed backbone with the LigandMPNN packer."""

    provider = "operonsi-core"
    parameters_file = (
        "ligandmpnn_side_chain_packing.LigandmpnnSideChainPackingStep.parameters.json"
    )
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}},
    ],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "ligandmpnn_side_chain_packing",
        "version": "1.0.1",
        "kind": "operator",
        "title": "LigandMPNN side-chain packing",
        "description": (
            "Run the official LigandMPNN side-chain packer on a backbone PDB and "
            "return the packed structure as an atom table.  The packer "
            "needs the LigandMPNN repository and its side-chain checkpoint."
        ),
        "category": "Machine Learning",
        "icon": "Cube",
        "contracts": {
            "version": 1,
            "inputs": [{'version': 1, 'numeric': True, 'dims': [{'param': 'atom_dim', 'default': 'atom'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': [], 'ndim': 2},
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
            "supports_cuda": True,
            "estimate": "estimate_memory",
        },
        "dependencies": ["numpy>=1.24"],
        "dependency_imports": [],
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
    }

    def run(self, ctx: Context, inputs) -> None:
        params = dict(ctx.step_params)
        if inputs:
            params['structure_path'] = _port_inputs.structure(inputs[0], params.get('structure_path'), self.name)
        out_name = str(params.get("output", "packed")) or "packed"
        structure = Path(str(params.get("structure_path", "")).strip()).expanduser()
        if not structure.is_file():
            raise StepError(
                f"ligandmpnn_side_chain_packing: structure_path {structure} is not a file"
            )
        if structure.suffix.lower() not in (".pdb", ".ent"):
            raise StepError(
                "ligandmpnn_side_chain_packing: structure_path must name a .pdb or .ent file"
            )
        repo = Path(str(params.get("ligandmpnn_path", "")).strip()).expanduser()
        if not (repo / "run.py").is_file():
            raise StepError(
                f"ligandmpnn_side_chain_packing: {repo}/run.py was not found; "
                "pass ligandmpnn_path pointing at the official LigandMPNN checkout"
            )
        weights_text = str(params.get("weights_path", "")).strip()
        weights = (
            Path(weights_text).expanduser() if weights_text else repo / "model_params"
        )
        checkpoint = str(
            params.get("checkpoint", "ligandmpnn_v_32_010_25.pt")
        ).strip() or "ligandmpnn_v_32_010_25.pt"
        if not (weights / checkpoint).is_file():
            raise StepError(
                f"ligandmpnn_side_chain_packing: checkpoint {weights / checkpoint} "
                "was not found; download it from the official model_params directory"
            )
        sc_checkpoint = str(
            params.get("sc_checkpoint", "ligandmpnn_sc_v_32_002_16.pt")
        ).strip() or "ligandmpnn_sc_v_32_002_16.pt"
        if not (weights / sc_checkpoint).is_file():
            raise StepError(
                "ligandmpnn_side_chain_packing: side-chain checkpoint "
                f"{weights / sc_checkpoint} was not found; download "
                "ligandmpnn_sc_v_32_002_16.pt from the official repository"
            )
        device = resolve_device(params.get("device"), "ligandmpnn_side_chain_packing", python=str(params.get("python_executable") or ""))
        if device not in ("cpu", "cuda"):
            raise StepError("ligandmpnn_side_chain_packing: device must be 'cpu' or 'cuda'")
        chain_text = str(params.get("chains", "")).strip().replace(",", " ")
        preserve_sequence = bool(params.get("preserve_sequence", True))
        repack_everything = bool(
            params.get("repack_everything", preserve_sequence)
        )
        timeout = int(params.get("timeout_seconds", 1800) or 1800)
        model_type = str(params.get("model_type", "ligand_mpnn")).strip() or "ligand_mpnn"
        if model_type not in (
            "protein_mpnn",
            "ligand_mpnn",
            "per_residue_label_membrane_mpnn",
            "global_label_membrane_mpnn",
            "soluble_mpnn",
        ):
            raise StepError(
                "ligandmpnn_side_chain_packing: unknown model_type "
                f"{model_type!r}; use one of the official LigandMPNN model types"
            )
        python_executable = str(params.get("python_executable", "")).strip() or environment_python("ligandmpnn") or sys.executable

        with tempfile.TemporaryDirectory(prefix="operonsi_pack_") as tmp:
            out_dir = Path(tmp) / "packed_run"
            out_dir.mkdir()
            command = [
                python_executable,
                str(repo / "run.py"),
                "--pdb_path",
                structure.as_posix(),
                "--out_folder",
                out_dir.as_posix(),
                "--model_type",
                model_type,
                "--checkpoint_ligand_mpnn",
                (weights / checkpoint).as_posix(),
                "--checkpoint_path_sc",
                (weights / sc_checkpoint).as_posix(),
                "--pack_side_chains",
                "1",
                "--number_of_packs_per_design",
                str(int(params.get("number_of_packs_per_design", 1) or 1)),
                "--repack_everything",
                "1" if repack_everything else "0",
                "--packed_suffix",
                str(params.get("packed_suffix", "_packed")).strip() or "_packed",
                "--seed",
                str(int(params.get("seed", 0) or 0)),
                "--verbose",
                "0",
            ]
            if chain_text:
                command += ["--parse_these_chains_only", chain_text.replace(",", ",")]
            if preserve_sequence:
                explicit = str(params.get("fixed_residues", "")).strip()
                tokens = explicit or _native_residue_tokens(structure, chain_text)
                if not tokens:
                    raise StepError(
                        "ligandmpnn_side_chain_packing: preserve_sequence is on but no "
                        "amino-acid residues were found in the structure"
                    )
                command += ["--fixed_residues", tokens]
            env = dict(os.environ)
            env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
            env["CUDA_VISIBLE_DEVICES"] = "" if device == "cpu" else "0"
            env["PYTHONPATH"] = str(repo)
            env["TORCH_FORCE_WEIGHTS_ONLY"] = "0"
            try:
                completed = subprocess.run(
                    command,
                    cwd=str(repo),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise StepError(
                    f"ligandmpnn_side_chain_packing: the packer timed out after {timeout} s"
                ) from exc
            if completed.returncode != 0:
                tail = (completed.stderr or completed.stdout or "").strip().splitlines()[-6:]
                raise StepError(
                    "ligandmpnn_side_chain_packing: the packer failed with exit code "
                    f"{completed.returncode}: {' | '.join(tail)}"
                )
            packed = sorted((out_dir / "packed").glob("*.pdb"))
            if not packed:
                raise StepError(
                    "ligandmpnn_side_chain_packing: the packer produced no packed PDB "
                    f"under {out_dir}"
                )
            if preserve_sequence:
                before = _residue_identities(structure)
                after = _residue_identities(packed[0])
                missing = sorted(key for key in before if key not in after)
                changed = sorted(
                    (key, before[key], after[key])
                    for key in before
                    if key in after and after[key] != before[key]
                )
                if missing or changed:
                    detail = "; ".join(
                        f"{chain}:{number}{icode or ''} {was}->{now}"
                        for (chain, number, icode), was, now in changed[:5]
                    ) or f"{len(missing)} residue(s) missing from the packed structure"
                    raise StepError(
                        "ligandmpnn_side_chain_packing: preserve_sequence is on but the "
                        f"packed structure changed {len(changed)} residue identit"
                        f"{'y' if len(changed) == 1 else 'ies'}: {detail}"
                    )
            form = read_source(
                packed[0], ["atom", "field"], {"atom": "auto", "field": "builtin"}
            )
            directory = output_directory(ctx, "ligandmpnn_packing")
            native_pdb = directory / "packed.pdb"
            shutil.copyfile(packed[0], native_pdb)

        result_files = [result_file("structure", native_pdb, "pdb", "LigandMPNN packed structure")]
        remember_native(ctx, str(out_name), result_files)
        ctx[out_name] = form
        self._export_data = {
            "result_files": result_files,
            "packed_path": packed[0].name,
            "n_atoms": int(form.data.shape[0]),
            "model_type": model_type,
            "packed_suffix": str(params.get("packed_suffix", "_packed")),
        }

    def export(self, ctx: Context) -> dict:
        return getattr(self, "_export_data", {})
