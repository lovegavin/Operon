"""Compact status panel for the OperonSI-verify 5.12.23 backend (port 49612)."""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:49612"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=90) as response:
        return json.load(response)


def show_env():
    data = get("/api/environments")
    for name, entry in data.get("environments", {}).items():
        print(f"{name:16} {str(entry.get('status')):9} {entry.get('error') or ''}"[:190])


def show_res():
    data = get("/api/resources")
    for item in data.get("resources", []):
        print(f"{item.get('id'):16} state={item.get('state'):10} present={item.get('present')} "
              f"root={item.get('root')} root_mode={item.get('root_mode')} target={item.get('root_target')}")
        for unit in item.get("units") or []:
            print(f"    {unit.get('name'):22} mode={unit.get('mode'):8} state={unit.get('state'):10} "
                  f"missing={len(unit.get('files_missing') or [])} src={unit.get('source')}")


if __name__ == "__main__":
    (show_env if (sys.argv[1:] or ["res"])[0] == "env" else show_res)()
