"""Poll the verify backend and record environment/resource transitions."""
from __future__ import annotations
import json, sys, time, urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:49612"
OUT = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-poll.log")
WATCH = ["esm2","core","alphafold2","antifold","boltz","colabfold","esm3","esmfold",
         "ligandmpnn","openfold","openmm81","proteinmpnn","rfdiffusion"]
RES = ["alphafold2","rfdiffusion","ligandmpnn","rfam","vina","openfold"]


def token():
    with urllib.request.urlopen(BASE + "/api/bootstrap", timeout=60) as r:
        return json.load(r)["token"]


def get(path, tok):
    req = urllib.request.Request(BASE + path, headers={"x-studio-token": tok})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def log(line):
    stamp = time.strftime("%H:%M:%S")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a", encoding="utf-8") as fh:
        fh.write(f"[{stamp}] {line}\n")


def main():
    tok = token()
    seen_env, seen_op = {}, {}
    deadline = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 7200)
    while time.time() < deadline:
        try:
            envs = get("/api/environments", tok)["environments"]
            for n in WATCH:
                s = envs[n].get("status")
                if seen_env.get(n) != s:
                    seen_env[n] = s
                    log(f"env {n} -> {s}")
            data = get("/api/resources", tok)
            for o in data.get("operations", []):
                key = (o["name"], o.get("unit"))
                s = (o["status"], o.get("completed_bytes"), o.get("error"))
                if seen_op.get(key) != s:
                    seen_op[key] = s
                    log(f"op {key} -> {s}")
            if not any(envs[n].get("status") in {"queued","installing","pending"} for n in WATCH):
                log("all watched environments settled: " + json.dumps({n: envs[n].get("status") for n in WATCH}))
                return
        except Exception as error:  # keep the poller alive across backend hiccups
            log(f"poll error: {error}")
        time.sleep(60)


if __name__ == "__main__":
    main()
