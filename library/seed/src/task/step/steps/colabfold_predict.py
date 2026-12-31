"""Structure prediction with the official ColabFold ``colabfold_batch`` runner."""

from __future__ import annotations
from ._device_common import resolve_device

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import numpy as np

from src.core.errors import StepError
from src.core.forms.form import Form
from src.reader import read_source
from src.task.step.base import Step
from src.task.step.steps._sequence_common import decode_sequences
from src.task.step.steps._native_results import output_directory, remember_native, result_file

_MSA_MODES = ("mmseqs2_uniref_env", "mmseqs2_uniref", "single_sequence")


def msa_host_url(value) -> str:
    """Return a validated MSA server URL, or ``""`` when none was requested."""

    host = str(value or "").strip()
    if not host:
        return ""
    parsed = urlparse(host)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise StepError(
            "colabfold_predict: msa_host must be an http(s) URL such as "
            f"'https://api.colabfold.com', got '{host}'"
        )
    return host


def msa_databases(root, db1_value, db2_value, msa_mode: str) -> tuple[str, str]:
    """Return the MMseqs2 database prefixes ColabFold should search locally.

    ``msa_databases`` points at the resource root that holds
    ``uniref30_2302/uniref30_2302_db`` and, optionally,
    ``colabfold_envdb_202108/colabfold_envdb_202108_db``.  Explicit ``msa_db1``
    and ``msa_db2`` values win over the root.  Local databases are ignored for
    ``single_sequence`` runs, which never search.
    """

    first = str(db1_value or "").strip()
    second = str(db2_value or "").strip()
    root_text = str(root or "").strip()
    if msa_mode == "single_sequence":
        return "", ""
    if not (first or second or root_text):
        return "", ""
    base = Path(root_text).expanduser() if root_text else None
    if base is not None and not first:
        first = str(base / "uniref30_2302" / "uniref30_2302_db")
    if base is not None and not second:
        envdb = base / "colabfold_envdb_202108" / "colabfold_envdb_202108_db"
        if envdb.with_suffix(".dbtype").exists() or envdb.with_suffix(".index").exists():
            second = str(envdb)
    if first and not (Path(first + ".dbtype").exists() or Path(first + ".index").exists()):
        raise StepError(
            "colabfold_predict: msa_databases must hold uniref30_2302/uniref30_2302_db "
            f"with its MMseqs2 index; '{first}' has no .dbtype or .index file"
        )
    return first, second


def sequence_for_colabfold(
    sequences,
    sequence_dim: str = "sequence",
    position_dim: str = "position",
    index: int = 0,
) -> str:
    """Return the sequence to fold, keeping ColabFold chain separators.

    The FASTA reader keeps the raw text in ``info["sequences"]``.  Decoding the
    integer codes would turn the ``:`` multimer separator into an unknown
    residue, so the raw text wins whenever it exists.  ``index`` selects one
    entry of a multi-sequence design, which lets several predictors fold the
    sequences ProteinMPNN wrote for the same structure.
    """
    info = getattr(sequences, "info", None) or {}
    raw = info.get("sequences")
    if isinstance(raw, list) and raw and all(isinstance(item, str) for item in raw):
        if index < 0 or index >= len(raw):
            raise StepError(
                f"colabfold_predict: sequence_index {index} is outside the "
                f"{len(raw)} sequences this design carries"
            )
        if raw[index].strip():
            return raw[index].strip()
        raise StepError(f"colabfold_predict: sequence {index} is empty")
    sequences_list = decode_sequences(sequences, sequence_dim, position_dim)
    if len(sequences_list) != 1:
        raise StepError(
            f"colabfold_predict: expected exactly one sequence, got {len(sequences_list)}"
        )
    return sequences_list[0]


def write_fasta(sequence: str, path: Path, header: str = "query") -> Path:
    """Write a single-sequence FASTA file and return its path."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f">{header}\n{sequence}\n", encoding="utf-8")
    return path


def rank_pdb(outdir: Path) -> Path | None:
    """First rank-001 PDB written by ``colabfold_batch`` (relaxed preferred)."""

    for pattern in ("*_relaxed_rank_001_*.pdb", "*_unrelaxed_rank_001_*.pdb"):
        matches = sorted(outdir.glob(pattern))
        if matches:
            return matches[0]
    return None


def parse_scores(path: Path) -> dict:
    """Mean pLDDT, pTM and maximum PAE from a ColabFold scores JSON."""

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StepError(f"colabfold_predict: cannot read scores {path}: {exc}") from exc
    plddt = np.asarray(payload.get("plddt") or [], dtype=np.float64)
    pae = np.asarray(payload.get("pae") or [], dtype=np.float64)
    if plddt.size == 0 and pae.size == 0:
        raise StepError(f"colabfold_predict: scores {path} carry neither plddt nor pae")
    return {
        "mean_plddt": float(plddt.mean()) if plddt.size else float("nan"),
        "ptm": float(payload["ptm"]) if payload.get("ptm") is not None else float("nan"),
        "max_pae": float(pae.max()) if pae.size else float("nan"),
        "n_residues": int(plddt.size if plddt.size else pae.shape[0]),
    }


def search_database(
    fasta: Path,
    *,
    binary: str,
    workdir: Path,
    db1: str,
    db2: str = "",
    mmseqs_path: str = "",
    threads: int = 8,
    timeout: int = 3600,
    device: str = "cpu",
) -> Path:
    """Search a local MMseqs2 database and return the directory of MSA files.

    ``colabfold_batch`` only folds; the local-database entry point is the
    ``colabfold_search`` script shipped beside it.  The search writes one
    ``a3m`` file per query and ``colabfold_batch`` then folds from those files,
    which is the supported offline path (``--db1`` is never a batch flag).
    """

    search_binary = Path(binary).with_name("colabfold_search")
    resolved = shutil.which(str(search_binary)) or (str(search_binary) if search_binary.is_file() else None)
    if resolved is None:
        raise StepError(
            f"colabfold_predict: '{search_binary.name}' was not found beside '{binary}'; "
            "install ColabFold with 'pip install colabfold[alphafold]' so the local search "
            "entry point is available, or leave msa_db1 empty to use msa_host"
        )
    database = Path(str(db1)).expanduser()
    if not (database.with_suffix(database.suffix + ".dbtype") if False else Path(str(db1) + ".dbtype")).is_file():
        raise StepError(
            f"colabfold_predict: '{db1}' has no .dbtype file; build the MMseqs2 index first "
            "(see the colabfold_msa resource build steps)"
        )
    missing = [
        Path(str(db1) + suffix).name
        for suffix in ("_h.dbtype", "_seq.dbtype", "_aln.dbtype")
        if not (Path(str(db1) + suffix) if False else Path(str(db1) + suffix)).is_file()
    ]
    if missing:
        raise StepError(
            f"colabfold_predict: '{db1}' is not a ColabFold database; missing "
            + ", ".join(missing)
            + ". Use the tsv2db output for the header, sequence and alignment parts"
        )
    mmseqs = str(mmseqs_path or "").strip() or str(search_binary.with_name("mmseqs"))
    outdir = workdir / "search"
    outdir.mkdir(parents=True, exist_ok=True)
    command = [resolved, pathlib.Path(fasta).as_posix(), database.parent.as_posix(), outdir.as_posix(),
               "--mmseqs", mmseqs, "-s", "7.5", "--threads", str(int(threads)),
               "--db-load-mode", "2", "--db1", str(database)]
    if db2:
        command += ["--db3", str(db2)]
    else:
        command += ["--use-env", "0"]
    environment = dict(os.environ)
    if device == "cpu":
        environment["CUDA_VISIBLE_DEVICES"] = ""
    try:
        completed = subprocess.run(command, cwd=workdir, capture_output=True, text=True,
                                   timeout=timeout, env=environment)
    except FileNotFoundError as exc:
        raise StepError(f"colabfold_predict: '{resolved}' is not executable") from exc
    except subprocess.TimeoutExpired as exc:
        raise StepError(f"colabfold_predict: the MMseqs2 search timed out after {timeout} s") from exc
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout or "").strip()[-1500:]
        raise StepError(
            f"colabfold_predict: colabfold_search failed with exit code "
            f"{completed.returncode}: {tail}"
        )
    matches = sorted(Path(outdir).rglob("*.a3m"))
    return matches[0].parent if matches else Path(outdir)


def first_fasta_sequence(path: Path) -> str:
    """Return the first record of a FASTA file as an upper-case sequence."""

    residues: list[str] = []
    seen = False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            if seen:
                break
            seen = True
            continue
        if not seen:
            continue
        residues.append(line)
    return "".join(residues).upper()


def predict(

    sequence: str,
    *,
    binary: str,
    workdir: Path,
    num_models: int = 1,
    num_recycles: int = 3,
    msa_mode: str = "mmseqs2_uniref_env",
    msa_host: str = "",
    db1: str = "",
    db2: str = "",
    mmseqs_path: str = "",
    msa_threads: int = 8,
    msa_a3m: str = "",
    model_type: str = "",
    device: str = "cpu",
    timeout: int = 3600,
) -> tuple[Path, Path | None]:
    """Run ``colabfold_batch`` on one sequence and return (structure, scores)."""

    fasta = write_fasta(sequence, workdir / "query.fasta")
    outdir = workdir / "out"
    outdir.mkdir(parents=True, exist_ok=True)
    query = fasta
    if msa_a3m:
        # A multiple-sequence alignment produced elsewhere (for example by
        # ``alphafold2_msa_search``) is handed to colabfold_batch as-is: the
        # runner reads the a3m and skips its own search.
        query = Path(msa_a3m)
    elif db1 or db2:
        query = search_database(
            fasta,
            binary=binary,
            workdir=workdir,
            db1=db1,
            db2=db2,
            mmseqs_path=mmseqs_path,
            threads=msa_threads,
            timeout=timeout,
            device=device,
        )
    if binary.lower().endswith(".py"):
        # A script runner (for example a conda entry point or a test double)
        # cannot be executed directly on Windows; start it through Python.
        command = [sys.executable, binary]
    else:
        command = [binary]
    command += [
        query.as_posix(),
        outdir.as_posix(),
        "--num-models",
        str(num_models),
        "--num-recycle",
        str(num_recycles),
    ]
    if not msa_a3m:
        command += ["--msa-mode", msa_mode]
    if model_type:
        command += ["--model-type", model_type]
    command += ["--overwrite"]
    host_url = msa_host_url(msa_host)
    if host_url:
        command += ["--host-url", host_url]
    environment = dict(os.environ)
    if device == "cpu":
        environment["CUDA_VISIBLE_DEVICES"] = ""
    elif device == "cuda":
        environment.setdefault("CUDA_VISIBLE_DEVICES", "0")
    try:
        completed = subprocess.run(
            command,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=environment,
        )
    except FileNotFoundError as exc:
        raise StepError(
            f"colabfold_predict: '{binary}' is not executable; install ColabFold with "
            "'pip install colabfold[alphafold]' and download the sequence databases"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise StepError(f"colabfold_predict: the predictor timed out after {timeout} s") from exc
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout or "").strip()[-1500:]
        raise StepError(
            f"colabfold_predict: the predictor failed with exit code {completed.returncode}: {tail}"
        )
    structure = rank_pdb(outdir)
    if structure is None:
        log_tail = ""
        log_path = outdir / "log.txt"
        if log_path.is_file():
            try:
                log_tail = log_path.read_text(encoding="utf-8", errors="replace").strip()[-1500:]
            except OSError:
                log_tail = ""
        detail = f": {log_tail}" if log_tail else "; no log.txt was written"
        raise StepError(
            f"colabfold_predict: the predictor produced no rank-001 structure under {outdir}{detail}"
        )
    scores = sorted(outdir.glob("*scores_rank_001*.json"))
    return structure, scores[0] if scores else None


class ColabfoldPredictStep(Step):
    """Predict one structure with the official ColabFold batch runner."""

    provider = "operonsi-core"

    parameters_file = "colabfold_predict.ColabfoldPredictStep.parameters.json"

    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "colabfold_predict",
        "version": "1.0.0",
        "kind": "operator",
        "title": "ColabFold structure prediction",
        "description": (
            "Predict a protein structure from one amino-acid sequence with the official "
            "colabfold_batch runner and return the rank-001 PDB together with the mean pLDDT, "
            "pTM and maximum PAE recorded in the ColabFold scores JSON."
        ),
        "category": "Machine Learning",
        "icon": "Brain",
        "contracts": {
            "version": 1,
            "inputs": [
                {
                    # A designed sequence (ProteinMPNN) and a FASTA reader deliver
                    # the same thing in different Forms: the reader as sequence
                    # codes, the design step as one row per design with the raw
                    # strings in ``info["sequences"]``.  Both are accepted here;
                    # ``sequence_for_colabfold`` picks the one the form carries.
                    "version": 1,
                    "numeric": True,
                    "dims": [],
                    "labels": [],
                    "parallel": [],
                },
            ],
            "output": {
                "mode": "declare",
                "schema": {"ndim": 2, "numeric": True, "info_open": True, "axis_info_open": True},
            },
        },
        "resources": {"environment": "colabfold", "memory_modes": ["full"], "estimate": "estimate_memory"},
        "dependencies": ["numpy>=1.24"],
        "dependency_imports": ["numpy"],
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
    }

    def run(self, ctx, inputs) -> None:
        params = ctx.step_params
        (sequences,) = inputs
        sequence_dim = str(params.get("sequence_dim") or "sequence")
        position_dim = str(params.get("position_dim") or "position")
        out_name = str(params.get("output") or "structure")
        sequence_index = int(params.get("sequence_index") if params.get("sequence_index") is not None else 0)

        sequence = sequence_for_colabfold(sequences, sequence_dim, position_dim, sequence_index)
        if not sequence:
            raise StepError("colabfold_predict: the input sequence is empty")

        model_type = str(params.get("model_type") or "").strip()
        partner_fasta = str(params.get("partner_fasta") or "").strip()
        if partner_fasta:
            partner_path = Path(partner_fasta).expanduser()
            if not partner_path.is_file():
                raise StepError(
                    f"colabfold_predict: partner_fasta '{partner_fasta}' does not exist; "
                    "point it at a FASTA file holding the partner chain sequence"
                )
            partner_sequence = first_fasta_sequence(partner_path)
            if not partner_sequence:
                raise StepError(
                    f"colabfold_predict: partner_fasta '{partner_fasta}' holds no sequence"
                )
            if str(params.get("msa_a3m") or "").strip():
                raise StepError(
                    "colabfold_predict: a heteromer fold needs one alignment per chain; "
                    "msa_a3m only covers the first chain, so leave it empty"
                )
            sequence = f"{sequence}:{partner_sequence}"
            if not model_type:
                model_type = "alphafold2_multimer_v3"

        binary = str(params.get("colabfold_path") or "colabfold_batch")
        resolved = shutil.which(binary) or (binary if Path(binary).is_file() else None)
        if resolved is None:
            raise StepError(
                f"colabfold_predict: '{binary}' was not found on PATH; install ColabFold with "
                "'pip install colabfold[alphafold]' and download the sequence databases "
                "(see docs/large_resources.md)"
            )
        num_models = int(params.get("num_models") if params.get("num_models") is not None else 1)
        num_recycles = int(params.get("num_recycles") if params.get("num_recycles") is not None else 3)
        msa_mode = str(params.get("msa_mode") or "mmseqs2_uniref_env")
        msa_host = msa_host_url(params.get("msa_host"))
        db1, db2 = msa_databases(
            params.get("msa_databases"),
            params.get("msa_db1"),
            params.get("msa_db2"),
            msa_mode,
        )
        msa_a3m = str(params.get("msa_a3m") or "")
        if msa_a3m:
            alignment = Path(msa_a3m).expanduser()
            if not alignment.is_file():
                raise StepError(
                    f"colabfold_predict: msa_a3m '{msa_a3m}' does not exist; point it at an "
                    "a3m file produced by an MSA step such as alphafold2_msa_search"
                )
            msa_a3m = str(alignment)
        device = resolve_device(params.get("device"), "colabfold_predict")
        timeout = int(params.get("timeout_seconds") if params.get("timeout_seconds") is not None else 3600)
        if msa_mode not in _MSA_MODES:
            raise StepError(
                f"colabfold_predict: msa_mode must be one of {', '.join(_MSA_MODES)}, got '{msa_mode}'"
            )

        workdir = Path(tempfile.mkdtemp(prefix="operonsi_colabfold_"))
        try:
            structure_path, scores_path = predict(
                sequence,
                binary=resolved,
                workdir=workdir,
                num_models=num_models,
                num_recycles=num_recycles,
                msa_mode=msa_mode,
                msa_host=msa_host,
                db1=db1,
                db2=db2,
                mmseqs_path=str(params.get("mmseqs_path") or ""),
                msa_threads=int(params.get("msa_threads") if params.get("msa_threads") is not None else 8),
                msa_a3m=msa_a3m,
                model_type=model_type,
                device=device,
                timeout=timeout,
            )
            form = read_source(
                structure_path,
                ["atom", "field"],
                {"atom": "auto", "field": "builtin"},
            )
            directory = output_directory(ctx, "colabfold")
            if scores_path is not None:
                saved_scores = directory / (
                    "scores" + (Path(scores_path).suffix or ".json")
                )
                shutil.copyfile(scores_path, saved_scores)
                scores_path = saved_scores
            native_pdb = directory / "prediction.pdb"
            shutil.copyfile(structure_path, native_pdb)
            structure_path = native_pdb
            metrics = (
                parse_scores(scores_path)
                if scores_path is not None
                else {"mean_plddt": float("nan"), "ptm": float("nan"), "max_pae": float("nan"), "n_residues": 0}
            )
            form.info.update(
                {
                    "mean_plddt": metrics["mean_plddt"],
                    "ptm": metrics["ptm"],
                    "max_pae": metrics["max_pae"],
                    "n_residues": metrics["n_residues"],
                    "model_path": str(structure_path),
                    "scores_path": str(scores_path) if scores_path is not None else "",
                    "sequences": [sequence],
                    "msa_mode": msa_mode,
                    "msa_host": msa_host,
                    "msa_db1": db1,
                    "msa_db2": db2,
                    "msa_a3m": msa_a3m,
                    "model_type": model_type,
                    "partner_fasta": partner_fasta,
                }
            )
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        result_files = [result_file("structure", structure_path, "pdb", "ColabFold prediction")]
        if scores_path is not None:
            result_files.append(result_file("scores", scores_path, "json", "ColabFold scores"))
        remember_native(ctx, out_name, result_files)
        ctx[out_name] = form
        self._export_data = {
            "result_files": result_files,
            "mean_plddt": metrics["mean_plddt"],
            "ptm": metrics["ptm"],
            "max_pae": metrics["max_pae"],
            "n_residues": metrics["n_residues"],
        }
        print(
            f"[colabfold_predict] {metrics['n_residues']} residues, "
            f"mean pLDDT {metrics['mean_plddt']:.2f}, pTM {metrics['ptm']:.3f}"
        )

    def export(self, ctx) -> dict:
        return getattr(self, "_export_data", {})
