# Operator and reader coverage per task

- tasks: **25**
- operators: **1074 distinct / 1079 assignments** (mean 43.2, min 28, max 52)
- readers: **73 assignments** (mean 2.92, min 1, max 5)

| task | operators | readers |
| --- | --- | --- |
| T01-IL7Ra | 52 | MmcifReader, PdbReader, FastaReader |
| T02-GLP1R-ACTIVATE-VHH | 52 | MmcifReader, PdbReader, FastaReader |
| T03-AlphaFold2-pLDDT-confidence | 37 | PdbReader, FastaReader, MmcifReader |
| T04-protein-family-conservation | 52 | FastaReader, PdbReader, StockholmReader |
| T05-GEO-differential-expression | 52 | TxtReader, ClsReader, GctReader, GmtReader, RnkReader |
| T06-10x-PBMC-single-cell | 52 | TsvReader, MtxReader, TenxH5Reader |
| T07-1kGP-GWAS-PRS | 52 | VcfReader, TsvReader, PedReader |
| T08-GM12878-HiC | 33 | CoolerReader, BedReader, TsvReader |
| T09-MicrobiomeHD | 52 | CsvReader, TxtReader |
| T10-TMT-proteomics | 52 | TxtReader, MgfReader, FastaReader |
| T11-ZINC-docking | 52 | PdbReader, CsvReader, SdfReader, SmiReader |
| T12-brain-MRI-volumetry | 32 | TsvReader, NiftiReader |
| T13-GENCODE-RefSeq-annotation | 34 | GffReader, FastaReader, GtfReader, OboReader |
| T15-antibody-engineering | 31 | MmcifReader, FastaReader, PdbReader |
| T16-genome-assembly-QC | 32 | FastaReader, GffReader, TsvReader |
| T17-sequencing-QC-BAM-ATAC | 29 | BamReader, FastaReader, BedReader |
| T18-methylation-epigenetics | 52 | TxtReader, GtfReader, CsvReader |
| T19-ONT-long-read | 29 | FastqReader, FastaReader |
| T20-AIRR-repertoire | 33 | FastaReader, JsonTableReader, TsvReader |
| T21-tabular-ML-benchmark | 52 | TsvReader, CsvReader, JsonTableReader |
| T22-clinical-statistics | 52 | CsvReader, JsonTableReader |
| T23-QM9-MD-energetics | 28 | PdbReader, SdfReader, CsvReader |
| T24-FCS-EDF-signals | 33 | FcsReader, TxtReader, FileReader |
| T25-Visium-spatial | 52 | TenxH5Reader, JsonTableReader, CsvReader |
| T27-NHANES-XPT-workflow | 52 | CsvReader |

## Notes

- Operators were redistributed from the four removed tasks (T14/T26/T28/T29) and rebalanced to 28–52 per task.
- Reader lists are derived from the files actually present in each `input/` directory; no task declares a reader it does not exercise.
- NHANES tasks (T22, T27) ship SAS transport files; the catalog has no `.xpt` reader, so `fetch_data.py` converts them to CSV and the task reads CSV. T22 additionally reads a WHO GHO JSON export.
- T01/T02 share five design operators (`rfdiffusion_design`, `proteinmpnn_design`, `colabfold_predict`, `structure_extract_chain`, `export_results`) because both graphs use them.
