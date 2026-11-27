# Real evaluation tasks

- tasks: **25**
- operators: **1074 distinct / 1079 assignments** (mean 43.2 per task, range 28–52)
- readers: **73 assignments** (mean 2.92 per task, range 1–5)

Every task has real inputs under `input/`; the readers listed for a task are exactly the ones that parse those files. Five design operators are shared by T01 and T02 because both graphs use them.

| task | operators | readers | input files | input bytes | formats |
| --- | --- | --- | --- | --- | --- |
| `workspace/T01-IL7Ra` | 52 | 3 | 5 | 569,995 | FASTA, PDB, mmCIF |
| `workspace/T02-GLP1R-ACTIVATE-VHH` | 52 | 3 | 4 | 2,155,766 | FASTA, PDB, mmCIF |
| `workspace/T03-AlphaFold2-pLDDT-confidence` | 37 | 3 | 6 | 1,351,210 | FASTA, PDB, mmCIF |
| `workspace/T04-protein-family-conservation` | 52 | 3 | 6 | 161,982 | FASTA, PDB, Stockholm |
| `workspace/T05-GEO-differential-expression` | 52 | 5 | 7 | 30,833,876 | CLS, GCT, GEO series matrix, GMT, RNK |
| `workspace/T06-10x-PBMC-single-cell` | 52 | 3 | 6 | 66,845,067 | 10x MEX (matrix.mtx + barcodes.tsv + genes.tsv), HDF5 (10x Cell Ranger v3), TSV (gzip) |
| `workspace/T07-1kGP-GWAS-PRS` | 52 | 3 | 5 | 46,262,855 | GWAS-SSF TSV, PED, TSV, VCF (bgzip) |
| `workspace/T08-GM12878-HiC` | 33 | 3 | 4 | 30,157,481 | BED.gz, TSV (chrom.sizes), cooler mcool (HDF5) |
| `workspace/T09-MicrobiomeHD` | 52 | 2 | 6 | 1,066,813 | CSV, TSV |
| `workspace/T10-TMT-proteomics` | 52 | 3 | 4 | 7,947,128 | FASTA, MGF (gzip), mzTab |
| `workspace/T11-ZINC-docking` | 52 | 4 | 5 | 23,238,596 | PDB, SDF, SMILES |
| `workspace/T12-brain-MRI-volumetry` | 32 | 2 | 6 | 3,313,114 | NIfTI, TSV |
| `workspace/T13-GENCODE-RefSeq-annotation` | 34 | 4 | 5 | 189,149,113 | FASTA.gz, GFF3.gz, GTF.gz, OBO |
| `workspace/T15-antibody-engineering` | 31 | 3 | 7 | 4,315,756 | FASTA, PDB, mmCIF |
| `workspace/T16-genome-assembly-QC` | 32 | 3 | 5 | 12,898,445 | FASTA.gz, GFF3.gz, TSV |
| `workspace/T17-sequencing-QC-BAM-ATAC` | 29 | 3 | 4 | 81,513,942 | BAM, BED.gz, FASTA.gz |
| `workspace/T18-methylation-epigenetics` | 52 | 3 | 5 | 293,727,095 | CSV, GTF.gz, TSV.gz, TXT.gz |
| `workspace/T19-ONT-long-read` | 29 | 2 | 4 | 186,417,200 | FASTA.gz, FASTQ.gz, PAF |
| `workspace/T20-AIRR-repertoire` | 33 | 3 | 5 | 6,685,803 | FASTA, JSON, TSV, TSV.gz |
| `workspace/T21-tabular-ML-benchmark` | 52 | 3 | 10 | 5,306,909 | JSON, ZIP |
| `workspace/T22-clinical-statistics` | 52 | 2 | 10 | 12,464,352 | JSON, XPT (SAS transport) -> CSV |
| `workspace/T23-QM9-MD-energetics` | 28 | 3 | 4 | 2,439,343 | CSV, PDB, SDF |
| `workspace/T24-FCS-EDF-signals` | 33 | 3 | 4 | 1,464,183 | EDF, FCS, TXT |
| `workspace/T25-Visium-spatial` | 52 | 3 | 6 | 578,016 | CSV, H5, JSON, PNG |
| `workspace/T27-NHANES-XPT-workflow` | 52 | 1 | 7 | 8,701,603 | XPT (SAS transport) -> CSV |

Acceptance gates for each task live in its `acceptance.md`; the three-task plan is in `tmp/REAL-TEST-PLAN-3tasks.md`.

## 怎么用

- 每个任务目录里的 `route.json` 是**固定线路**（reader、算子 id、参数、输入文件名、断言），执行者不得改；`acceptance.md` 的 §1 就是它的可读版本。
- `route_check.py` 是本目录下的校验器，用法 `python route_check.py /home/gavin/Operon/workspace/T03-AlphaFold2-pLDDT-confidence`；输出 `0 failed` 才算该任务通过（检查 route 未被篡改、input 齐全、主链算子都有 job id、报告引用全部指标、图表数量一致）。
- 执行流程与回报格式见 `/home/gavin/Operon/tmp/REAL-TEST-WORK-prompt.txt`；每会话做三个任务，按编号从小到大。
