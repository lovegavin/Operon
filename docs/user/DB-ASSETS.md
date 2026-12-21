# Database assets — fetch, verify, deploy (1.0.0)

Operon ships with an operator library, not with its bulk databases. The seed
library declares an asset plan (`asset-plan/1`); the plan is the only source of
truth for what to download, how large each file is and where it is stored.

## The seed plan

`library/seed/asset-plan.json` declares **20 entries / 47 files / 456.63 GB**.
Almost all of the weight is in two entries: `alphafold2` (model parameters plus
the AlphaFold MSA databases) and `colabfold_msa` (the ColabFold search
databases). The remaining entries are model weights and reference data for
individual operators.

| Entry | Files | GB | Hosts |
|---|---|---:|---|
| `colabfold_msa` | 4 | 220.88 | opendata.mmseqs.org, steineggerlab.s3.amazonaws.com |
| `alphafold2` | 8 | 220.70 | files.wwpdb.org, ftp.ebi.ac.uk, storage.googleapis.com, wwwuser.gwdg.de |
| `boltz` | 4 | 7.88 | hf-mirror.com, huggingface.co |
| `esmfold` | 1 | 2.77 | dl.fbaipublicfiles.com |
| `rfdiffusion` | 2 | 0.97 | files.ipd.uw.edu |
| `openfold` | 2 | 0.75 | hf-mirror.com, huggingface.co |
| `pfam` | 1 | 0.66 | ftp.ebi.ac.uk |
| `antifold` | 1 | 0.57 | opig.stats.ox.ac.uk |
| `weights-model-2052170b` | 1 | 0.57 | opig.stats.ox.ac.uk |
| `ccd` | 1 | 0.53 | files.wwpdb.org |
| `amrfinder` | 5 | 0.13 | ftp.ncbi.nlm.nih.gov |
| `antismash` | 3 | 0.11 | dl.secondarymetabolites.org |
| `rfam` | 1 | 0.05 | ftp.ebi.ac.uk |
| `esm2` | 2 | 0.03 | dl.fbaipublicfiles.com |
| `proteinmpnn` | 6 | 0.02 | cdn.jsdelivr.net, ghproxy.net, raw.githubusercontent.com |
| `ligandmpnn` | 1 | 0.01 | files.ipd.uw.edu |
| `vina` | 1 | 0.00 | github.com |
| `alphafold2_code` | 1 | 0.00 | github.com |
| `colabfold` | 1 | 0.00 | github.com |
| `prodigal` | 1 | 0.00 | github.com |

Target layout on disk is `<dest>/<entry_id>/<file>`; the plan's filenames are the
file names operators expect. Entries with `kind: code` in the plan
(`alphafold2_code`, `colabfold`, `prodigal`, `vina`) carry no downloadable data.

## Fetching

```bash
python -m operon.root_cli --root <root> library-installer fetch-assets --dest D:\OperonAssets
python -m operon.root_cli --root <root> library-installer fetch-status --dest D:\OperonAssets
```

- The downloader writes each file in place through 64 MiB chunks and a
  `.fetch-chunks/<file>.json` ledger; an interrupted run resumes the missing
  sub-ranges instead of starting over. `fetch-status` reports progress and
  remaining bytes.
- Files are marked sparse on NTFS, so an in-progress file shows its final size
  but only the written regions occupy real disk space. Do not use the file's
  "size" column to judge progress; use `fetch-status` or `verify-assets`.
- `OPERON_FETCH_CONCURRENCY` (default 32) controls parallel workers and
  `OPERON_FETCH_SUBRANGES` (default 8) the streams inside each chunk. Public
  mirrors are per-connection throttled; raising both helps up to the upstream
  per-IP ceiling, then stops helping.
- If one origin starts refusing connections (EBI does after a burst of parallel
  streams), pause it for a run without losing progress:
  `OPERON_FETCH_SKIP_HOSTS=ftp.ebi.ac.uk,ftp.uniprot.org ... fetch-assets`.
  The chunk ledger is untouched, so removing the variable resumes that host
  later; the other hosts keep downloading meanwhile.
- `scripts/fetch_loop.sh` keeps the fetch alive across attempts, and
  `scripts/disk_guard.sh` refuses to start below a free-space floor.

## Verifying

```bash
python -m operon.root_cli --root <root> library-installer verify-assets --dest D:\OperonAssets
python -m operon.root_cli --root <root> library-installer verify-assets --dest D:\OperonAssets --digest-limit 8
```

The verification reads the chunk ledger, so it is cheap even for the 100 GB
archives. It checks file completeness against the plan's declared size, checks
magic bytes of compressed files, and with `--digest-limit` additionally checks
declared sha256 digests for a bounded number of files.

## Deploying offline

When a machine cannot reach the public sources, fetch once and deploy from the
local directory:

```bash
python -m operon.root_cli --root <root> library-installer deploy-assets \
    --library named-library-v0.1.0 --fetched-dir D:\OperonAssets \
    --scope project --project demo --signing-key-out <root>/data
```

`deploy-assets` copies or links (`--mode link`) each fetched file into the asset
store and registers it against the library's requirements, so a workflow that
declares `asset-requirements/1` resolves without network access.

## Licensing and redistribution

The files come from their original publishers and keep their original terms:
AlphaFold parameters and official databases (CC BY 4.0), UniProt/UniRef (CC BY
4.0), PDB/wwPDB (CC0-derived data), ColabFold/UniRef30/BFD/Pfam/Rfam as
published by their authors, model weights under the license shipped with each
model. These files are **not** committed to the repository and must not be
redistributed in products that contradict the source license. Users are
responsible for checking the terms before commercial use.

## Progress record

This repository's own fetch campaign is recorded in
`docs/audit/1.0.0/e2e-evidence/asset-fetch/` (per-round command output,
coverage numbers and the status snapshots). The manual intentionally describes
the plan and the commands; historical numbers belong to the evidence directory.
