"""T01 IL-7Ra minibinder design: local post-analysis.

Reads Operon job outputs (native files + QC CSV/JSON) and produces:
  results/t01_metrics.json
  tables/t01_candidates.csv, tables/t01_route_vs_actual.csv
  figures/fig1_geometry.png .. fig4_md.png
"""
import csv
import glob
import json
import math
import os
import statistics as st
from collections import Counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
FIG = os.path.join(ROOT, "figures")
TAB = os.path.join(ROOT, "tables")
os.makedirs(FIG, exist_ok=True)
os.makedirs(TAB, exist_ok=True)

RF = os.path.join(RES, "native/rfdiffusion/e44362abd7da49a0a880f4d5dbec7a6c")
CF = os.path.join(RES, "native/colabfold/bc6fac7d227d4b2a9fae002bb4e047db")
AA3 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q",
    "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K",
    "MET": "M", "PHE": "F", "PRO": "P", "SER": "S", "THR": "T", "TRP": "W",
    "TYR": "Y", "VAL": "V",
}
HYDRO = set("AILMFWVY")


def parse_pdb(path):
    atoms = []
    with open(path) as fh:
        for line in fh:
            if line.startswith(("ATOM", "HETATM")):
                atoms.append(
                    dict(
                        rec=line[:6].strip(),
                        name=line[12:16].strip(),
                        resn=line[17:20].strip(),
                        chain=line[21],
                        resi=int(line[22:26]),
                        xyz=np.array([float(line[30:38]), float(line[38:46]), float(line[46:54])]),
                        b=float(line[60:66]) if line[60:66].strip() else 0.0,
                    )
                )
    return atoms


def heavy(atoms):
    return [a for a in atoms if not a["name"].startswith("H")]


def geometry(atoms):
    A = heavy([a for a in atoms if a["chain"] == "A"])
    B = heavy([a for a in atoms if a["chain"] == "B"])
    xa = np.array([a["xyz"] for a in A])
    xb = np.array([a["xyz"] for a in B])
    d = np.linalg.norm(xa[:, None, :] - xb[None, :, :], axis=2)
    min_d = float(d.min())
    contacts = d < 5.0
    iface_a = sorted({A[i]["resi"] for i in range(len(A)) if contacts[i].any()})
    iface_b = sorted({B[j]["resi"] for j in range(len(B)) if contacts[:, j].any()})
    # binder CA radius of gyration / end-to-end
    ca = [a for a in A if a["name"] == "CA"]
    xca = np.array([a["xyz"] for a in ca])
    cen = xca.mean(axis=0)
    rg = float(np.sqrt(((xca - cen) ** 2).sum(axis=1).mean()))
    e2e = float(np.linalg.norm(xca[-1] - xca[0]))
    # buried-ish surface: count atom pairs under 4.5 A as proxy
    return dict(
        min_distance=min_d,
        n_contacts_5a=int(contacts.sum()),
        n_iface_binder=len(iface_a),
        iface_binder=iface_a,
        n_iface_target=len(iface_b),
        rg_binder=rg,
        e2e_binder=e2e,
        n_atoms_binder=len(A),
        n_atoms_target=len(B),
        n_res_binder=len({a["resi"] for a in A}),
        n_res_target=len({a["resi"] for a in B}),
    )


def seq_metrics(seq):
    c = Counter(seq)
    n = len(seq)
    ent = -sum((v / n) * math.log2(v / n) for v in c.values())
    maxfrac = max(c.values()) / n
    longest = 1
    cur = 1
    for i in range(1, n):
        cur = cur + 1 if seq[i] == seq[i - 1] else 1
        longest = max(longest, cur)
    gravy = {
        "A": 1.8, "R": -4.5, "N": -3.5, "D": -3.5, "C": 2.5, "Q": -3.5, "E": -3.5,
        "G": -0.4, "H": -3.2, "I": 4.5, "L": 3.8, "K": -3.9, "M": 1.9, "F": 2.8,
        "P": -1.6, "S": -0.8, "T": -0.7, "W": -0.9, "Y": -1.3, "V": 4.2,
    }
    hyd = sum(gravy[a] for a in seq) / n
    charge = (c.get("K", 0) + c.get("R", 0) - c.get("D", 0) - c.get("E", 0))
    return dict(
        length=n,
        entropy_bit=round(ent, 3),
        max_residue_fraction=round(maxfrac, 3),
        longest_homopolymer=longest,
        gravy=round(hyd, 3),
        net_charge=charge,
        aromatic_fraction=round(sum(c.get(a, 0) for a in "FWY") / n, 3),
        seq=seq,
    )


def read_fasta(path):
    recs = []
    for line in open(path):
        line = line.strip()
        if line.startswith(">"):
            recs.append([line[1:], ""])
        elif line:
            recs[-1][1] += line
    return recs


def main():
    designs = {}
    for i in range(4):
        atoms = parse_pdb(os.path.join(RF, f"design_{i}.pdb"))
        designs[f"d{i}"] = geometry(atoms)

    # sequences per design
    seqs = {}
    for i in range(4):
        recs = read_fasta(os.path.join(RES, "seqs", f"t01_seqs_d{i}.fa"))
        for j, (h, s) in enumerate(recs[1:], 1):
            seqs[f"d{i}_s{j}"] = s
    # mpnn scores
    scores = {}
    for path in sorted(glob.glob(os.path.join(RES, "seqs", "scores_*.csv"))):
        for row in csv.DictReader(open(path)):
            scores[row["sequence"]] = row

    # instability (8 seq pass)
    inst_path = os.path.join(RES, "qc", "t01_instability8.csv")
    inst = {}
    if os.path.exists(inst_path):
        for row in csv.DictReader(open(inst_path)):
            inst[int(row["sequence"])] = float(row["instability_index"])
    # fallback: 3-seq pass
    inst3 = os.path.join(RES, "qc", "t01_instability.csv")
    inst3v = {}
    if os.path.exists(inst3):
        for row in csv.DictReader(open(inst3)):
            inst3v[int(row["sequence"])] = float(row["instability_index"])

    # interface CSVs per design (job T01-5)
    iface_csv = {}
    for i in range(4):
        p = os.path.join(RES, "qc", f"t01_interface_d{i}.csv")
        if os.path.exists(p):
            rows = list(csv.DictReader(open(p)))
            iface_csv[f"d{i}"] = rows

    # colabfold fold quality
    fold = {"plddt": [], "ptm": None, "max_pae": None}
    scores_json = os.path.join(CF, "scores.json")
    if os.path.exists(scores_json):
        d = json.load(open(scores_json))
        fold["plddt"] = d.get("plddt", [])
        fold["ptm"] = d.get("ptm")
        fold["max_pae"] = d.get("max_pae")
        fold["pae"] = d.get("pae")
    pdb = os.path.join(CF, "prediction.pdb")
    ca_b = []
    if os.path.exists(pdb):
        for a in parse_pdb(pdb):
            if a["name"] == "CA":
                ca_b.append(a["b"])
    if ca_b:
        fold["plddt_pdb"] = ca_b

    # candidate table
    cand = []
    order = list(seqs.keys())
    for k in order:
        s = seqs[k]
        dm = seq_metrics(s)
        sm = scores.get(s, {})
        idx = order.index(k)
        cand.append(
            dict(
                design=k.split("_")[0],
                seq_id=k,
                **dm,
                mpnn_score=float(sm.get("score", float("nan"))),
                mpnn_global=float(sm.get("global_score", float("nan"))),
                seq_recovery=float(sm.get("seq_recovery", float("nan"))),
                instability=inst.get(idx, float("nan")),
                interface_contacts=len(iface_csv.get(k.split("_")[0], [])),
                plddt_mean=(
                    round(float(np.mean(fold["plddt"])), 2) if fold["plddt"] else float("nan")
                ),
            )
        )

    # verdicts per design (all sequences of that design)
    for c in cand:
        d = designs[c["design"]]
        c["design_min_distance"] = round(d["min_distance"], 2)
        c["design_iface_residues"] = d["n_iface_binder"]
        c["design_rg"] = round(d["rg_binder"], 2)
        c["design_e2e"] = round(d["e2e_binder"], 2)
        ok = (
            c["entropy_bit"] > 2.5
            and c["max_residue_fraction"] <= 0.35
            and c["longest_homopolymer"] < 8
            and d["min_distance"] < 6.0
            and (c["instability"] < 45.0 if not math.isnan(c["instability"]) else False)
        )
        c["pass_qc"] = "yes" if ok else "no"

    fields = [
        "design", "seq_id", "length", "entropy_bit", "max_residue_fraction",
        "longest_homopolymer", "net_charge", "gravy", "aromatic_fraction",
        "mpnn_score", "mpnn_global", "seq_recovery", "instability",
        "design_min_distance", "design_iface_residues", "design_rg", "design_e2e",
        "plddt_mean", "pass_qc", "seq",
    ]
    with open(os.path.join(TAB, "t01_candidates.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for c in cand:
            w.writerow({k: c[k] for k in fields})

    # route vs actual table
    rv = [
        ("s2 structure_extract_chain", "chain='B'", "chains='B' (operator schema)", "renamed param; same semantics"),
        ("s4 proteinmpnn_design", "design_index=1", "design_index=1 per design PDB", "design_index is 1-based; 4 parallel MPNN nodes used to reach 8 sequences"),
        ("s6 minibinder_interface", "inputs=[complex_cif,designs]; binder_chain='B'", "1 input (design PDB); binder_chains='A'", "operator takes a single 2-chain PDB; binder is chain A, target chain B"),
        ("s7 protein_instability", "input=sequences (MPNN form)", "input=FastaReader(exported FASTA)", "MPNN form has no sequence_codes; FASTA round-trip required"),
        ("s8 export_results", "inputs=[folds,sequences,designs]", "one export per form", "operator accepts a single input"),
        ("s3 rfdiffusion_design", "designs are sequences", "designs are poly-G backbones", "sequences come from ProteinMPNN"),
    ]
    with open(os.path.join(TAB, "t01_route_vs_actual.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["route_step", "route_as_written", "actual_execution", "note"])
        w.writerows(rv)

    # mean instability per design (for ranking figure)
    for k in designs:
        vals = [float(c["instability"]) for c in cand if str(c["seq_id"]).startswith(k + "_")]
        if vals:
            designs[k]["instability_design"] = sum(vals) / len(vals)
        else:
            designs[k]["instability_design"] = float("nan")

    # ---------- figures ----------
    plt.rcParams.update({"font.size": 9})

    # fig1 geometry
    fig, ax = plt.subplots(1, 3, figsize=(10, 3.2))
    ids = list(designs.keys())
    ax[0].bar(ids, [designs[k]["min_distance"] for k in ids], color="#4C72B0")
    ax[0].axhline(6.0, color="r", ls="--", lw=1)
    ax[0].set_title("binder-target min heavy-atom distance")
    ax[0].set_ylabel("A")
    ax[1].bar(ids, [designs[k]["rg_binder"] for k in ids], color="#55A868")
    ax[1].set_title("binder Cα radius of gyration")
    ax[1].set_ylabel("A")
    ax[2].bar(ids, [designs[k]["e2e_binder"] for k in ids], color="#C44E52")
    ax[2].set_title("binder Cα end-to-end distance")
    ax[2].set_ylabel("A")
    for a in ax:
        a.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig1_design_geometry.png"), dpi=160)
    plt.close(fig)

    # fig2 complexity + MPNN score
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.4))
    labels = [c["seq_id"] for c in cand]
    ax[0].bar(labels, [c["entropy_bit"] for c in cand], color="#8172B2")
    ax[0].axhline(2.5, color="r", ls="--", lw=1, label="gate 2.5 bit")
    ax[0].set_ylabel("Shannon entropy (bit)")
    ax[0].set_title("per-design sequence entropy")
    ax[0].tick_params(axis="x", rotation=60)
    ax[0].legend()
    ax[1].bar(labels, [c["mpnn_score"] for c in cand], color="#CCB974")
    ax[1].set_ylabel("ProteinMPNN score")
    ax[1].set_title("MPNN sequence score")
    ax[1].tick_params(axis="x", rotation=60)
    for a in ax:
        a.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig2_sequence_complexity.png"), dpi=160)
    plt.close(fig)

    # fig3 pLDDT profile + candidate ranking scatter (instability x interface)
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.4))
    ax = axs[0]
    pl = fold.get("plddt_pdb") or fold.get("plddt") or []
    if pl:
        ax.plot(range(1, len(pl) + 1), pl, lw=1.2, color="#4C72B0", label="per-residue pLDDT")
        ax.axhline(70, color="r", ls="--", lw=1, label="pLDDT 70")
        ax.axhline(50, color="orange", ls=":", lw=1, label="pLDDT 50")
        ax.set_xlabel("residue index of folded binder")
        ax.set_ylabel("pLDDT")
        ax.legend(fontsize=7)
        ax.set_title(f"ColabFold pLDDT (mean {np.mean(pl):.1f}, pTM {fold['ptm']})")
    ax2 = axs[1]
    xs, ys, labels = [], [], []
    for k, d in designs.items():
        xs.append(d.get("instability_design", float("nan")))
        ys.append(d.get("n_iface_binder", 0))
        labels.append(k)
    ax2.scatter(xs, ys, s=60, c="#C44E52", zorder=3)
    for x, y, lab in zip(xs, ys, labels):
        ax2.annotate(lab, (x, y), textcoords="offset points", xytext=(4, 4), fontsize=7)
    ax2.axvline(45, color="r", ls="--", lw=1)
    ax2.set_xlabel("instability index (per design, mean of 2 seqs)")
    ax2.set_ylabel("interface residues (binder, 5 A)")
    ax2.set_title(f"candidate ranking (folded pLDDT {np.mean(pl) if pl else float('nan'):.1f})")
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig3_plddt_interface.png"), dpi=160)
    plt.close(fig)

    # fig4 MD trajectory (if available)
    md = os.path.join(RES, "qc", "t01_md_d0.csv")
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.2))
    if os.path.exists(md):
        rows = list(csv.DictReader(open(md)))
        if rows:
            keys = rows[0].keys()
            print("MD columns:", list(keys))
            fr = [float(r.get("frame", i)) for i, r in enumerate(rows)]
            rmsd = [float(r.get("rmsd_nm", r.get("rmsd", "nan"))) for r in rows]
            rg = [float(r.get("radius_of_gyration_nm", r.get("rg", r.get("radius_of_gyration", "nan")))) for r in rows]
            ax[0].plot(fr, rmsd, "-o", ms=2, color="#4C72B0")
            ax[0].set_xlabel("frame")
            ax[0].set_ylabel("RMSD (nm)")
            ax[0].set_title("MD backbone RMSD")
            ax[1].plot(fr, rg, "-o", ms=2, color="#55A868")
            ax[1].set_xlabel("frame")
            ax[1].set_ylabel("Rg (nm)")
            ax[1].set_title("MD radius of gyration")
    else:
        ax[0].text(0.5, 0.5, "MD not available", ha="center")
        ax[1].text(0.5, 0.5, "MD not available", ha="center")
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig4_md.png"), dpi=160)
    plt.close(fig)

    summary = dict(
        designs=designs,
        fold=dict(mean_plddt=float(np.mean(fold["plddt"])) if fold["plddt"] else None,
                  ptm=fold.get("ptm"), max_pae=fold.get("max_pae"), n_res=len(fold.get("plddt", []))),
        candidates=cand,
        n_pass=sum(1 for c in cand if c["pass_qc"] == "yes"),
        n_entropy_gt_2_5=sum(1 for c in cand if c["entropy_bit"] > 2.5),
        designs_below_6a=sum(1 for d in designs.values() if d["min_distance"] < 6.0),
    )
    json.dump(summary, open(os.path.join(RES, "t01_metrics.json"), "w"), indent=1)
    print(json.dumps({k: summary[k] for k in ("fold", "n_pass", "n_entropy_gt_2_5", "designs_below_6a")}, indent=1))
    for c in cand:
        print(c["seq_id"], c["entropy_bit"], c["max_residue_fraction"], c["longest_homopolymer"], c["instability"], c["pass_qc"])


if __name__ == "__main__":
    main()
