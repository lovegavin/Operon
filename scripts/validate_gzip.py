import gzip, pathlib, sys, time
base = pathlib.Path("D:/OperonSIAssets")
targets = [
    "**/bfd-first_non_consensus_sequences.fasta.gz",
    "**/uniref90.fasta.gz",
    "**/UniRef30_2023_02_hhsuite.tar.gz",
]
for pattern in targets:
    for path in base.glob(pattern):
        start = time.time()
        try:
            with gzip.open(path, "rb") as handle:
                total = 0
                while True:
                    piece = handle.read(4 * 1024 * 1024)
                    if not piece:
                        break
                    total += len(piece)
            print(f"OK {path.name} payload={total/1e9:.1f}GB {time.time()-start:.0f}s", flush=True)
        except (OSError, EOFError, gzip.BadGzipFile) as error:
            print(f"FAIL {path.name} {type(error).__name__}: {error}", flush=True)
