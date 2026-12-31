"""Append one progress line from the fetch state file."""
import json
from pathlib import Path

state_path = Path("D:/OperonSIAssets/.fetch-state.json")
if not state_path.is_file():
    print("no state")
    raise SystemExit(0)
state = json.loads(state_path.read_text(encoding="utf-8"))
files = state.get("files", {})
done = [f for f in files.values() if f.get("status") == "done"]
failed = [f for f in files.values() if f.get("status") == "failed"]
total = sum(int(f.get("bytes") or 0) for f in done)
print(json.dumps({
    "updated_at": state.get("updated_at"),
    "files": len(files),
    "done": len(done),
    "failed": len(failed),
    "bytes_done": total,
}, ensure_ascii=False))
