import json, pathlib, subprocess, time

BASE = pathlib.Path("D:/OperonSIAssets")
LOG = BASE / "monitor.log"

def ps(cmd):
    return subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-Command", cmd],
                          capture_output=True, text=True, timeout=25).stdout.strip()

def nic():
    return int(float(ps("(Get-NetAdapterStatistics -Name 'WLAN' | Measure-Object -Property ReceivedBytes -Sum).Sum") or 0))

def free():
    return int(float(ps("(Get-PSDrive D).Free") or 0))

def samples():
    try:
        return json.loads((BASE / ".fetch-samples.jsonl").read_text().strip().splitlines()[-1])
    except Exception:
        return {"bytes": 0}

def procs():
    return ps("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*fetch-assets*' } | ForEach-Object { $_.ProcessId }").split()

while True:
    n0, f0, s0 = nic(), free(), samples()["bytes"]
    time.sleep(300)
    n1, f1, s1 = nic(), free(), samples()["bytes"]
    row = {
        "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "nic_mbps": round((n1 - n0) / 300 / 1e6, 2),
        "disk_free_gb": round(f1 / 1e9, 1),
        "disk_free_delta_mb_min": round((f0 - f1) / 300 / 1e6, 2),
        "samples_bytes_gb": round(s1 / 1e9, 2),
        "fetchers": procs(),
    }
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
