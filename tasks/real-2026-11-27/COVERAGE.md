# Coverage of the 29 real tasks

29 tasks, 1104 operator assignments, catalog 1074 operators (100% linked).

| # | task | operators | readers |
|---|------|-----------|---------|
| 01 | `T01-IL7Ra` | 52 | 3 |
| 02 | `T02-GLP1R-ACTIVATE-VHH` | 27 | 3 |
| 03 | `T03-AlphaFold2-pLDDT-confidence` | 28 | 2 |
| 04 | `T04-protein-family-conservation` | 47 | 2 |
| 05 | `T05-GEO-differential-expression` | 51 | 1 |
| 06 | `T06-10x-PBMC-single-cell` | 26 | 4 |
| 07 | `T07-1kGP-GWAS-PRS` | 108 | 4 |
| 08 | `T08-GM12878-HiC` | 16 | 1 |
| 09 | `T09-MicrobiomeHD` | 31 | 4 |
| 10 | `T10-TMT-proteomics` | 19 | 4 |
| 11 | `T11-ZINC-docking` | 35 | 3 |
| 12 | `T12-brain-MRI-volumetry` | 9 | 1 |
| 13 | `T13-GENCODE-RefSeq-annotation` | 29 | 5 |
| 14 | `T14-research-summary` | 6 | 0 |
| 15 | `T15-antibody-engineering` | 11 | 1 |
| 16 | `T16-genome-assembly-QC` | 18 | 2 |
| 17 | `T17-sequencing-QC-BAM-ATAC` | 60 | 2 |
| 18 | `T18-methylation-epigenetics` | 7 | 2 |
| 19 | `T19-ONT-long-read` | 16 | 2 |
| 20 | `T20-AIRR-repertoire` | 1 | 2 |
| 21 | `T21-tabular-ML-benchmark` | 69 | 1 |
| 22 | `T22-clinical-statistics` | 145 | 1 |
| 23 | `T23-QM9-MD-energetics` | 3 | 2 |
| 24 | `T24-FCS-EDF-signals` | 14 | 2 |
| 25 | `T25-Visium-spatial` | 4 | 4 |
| 26 | `T26-multi-task-project` | 195 | 0 |
| 27 | `T27-NHANES-XPT-workflow` | 29 | 1 |
| 28 | `T28-reader-consistency` | 15 | 110 |
| 29 | `T29-publication-figures` | 33 | 0 |

Reader counts come from `datasets.json` formats and the files in `input/`; each task's
`coverage.json` records the exact reader ids under `readers`.
T14/T26/T29 aggregate upstream results and take no input of their own;
T22/T27 convert NHANES XPT to CSV before the pipeline reads it (no xpt reader in the catalog).
