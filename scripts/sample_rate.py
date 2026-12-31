"""Append one throughput sample (allocated bytes of pending plan files) to rate.csv."""
import json, pathlib, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from operonsi.assets.fetch import _allocated_size, _basename

BASE = pathlib.Path("D:/OperonSIAssets")
PLAN = pathlib.Path(__file__).resolve().parents[1] / "library" / "seed" / "asset-plan.json"
STATE = BASE / "rate-last.json"
OUT = BASE / "rate.csv"
doc = json.loads(PLAN.read_text(encoding="utf-8"))
total = 0
for entry in doc["entries"]:
    for source in entry.get("sources", []):
        url, size = source.get("url"), int(source.get("size") or 0)
        if not url or not size:
            continue
        path = BASE / entry["id"] / _basename(url)
        if path.exists():
            total += min(_allocated_size(path), size)
now = time.time()
previous = json.loads(STATE.read_text()) if STATE.exists() else None
line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "gb": round(total / 1e9, 3)}
if previous and now > previous["at"]:
    delta = total - previous["bytes"]
    line["mbps"] = round(delta / (now - previous["at"]) / 1e6, 2)
header = not OUT.exists()
with OUT.open("a", encoding="utf-8") as handle:
    if header:
        handle.write("at,gb,mbps\n")
    handle.write("%s,%s,%s\n" % (line["at"], line["gb"], line.get("mbps", "")))
STATE.write_text(json.dumps({"at": now, "bytes": total}), encoding="utf-8")
print(line["at"], line["gb"], "GB", line.get("mbps"), "MB/s")
