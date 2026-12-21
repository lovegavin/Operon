#!/usr/bin/env python3
"""Drive the installed MCP server over stdio and keep a JSON-RPC transcript."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "trial-mcp", "version": "1.0.0"},
    },
}


class Client:
    def __init__(self, command: list[str], log: Path, cwd: str | None = None, env=None) -> None:
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, cwd=cwd, env=env)
        self.log = log.open("a", encoding="utf-8")
        self.next_id = 1

    def send(self, payload: dict) -> dict:
        line = json.dumps(payload, ensure_ascii=False)
        self.log.write(">> " + line + "\n")
        print(">> " + line)
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        reply = json.loads(self.proc.stdout.readline())
        pretty = json.dumps(reply, ensure_ascii=False, indent=2)
        self.log.write("<< " + pretty + "\n")
        print(pretty)
        self.log.flush()
        return reply

    def notify(self, method: str, params: dict | None = None) -> None:
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        line = json.dumps(payload, ensure_ascii=False)
        self.log.write(">> " + line + "\n")
        print(">> " + line)
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        self.log.flush()

    def call(self, method: str, params: dict | None = None) -> dict:
        payload = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        self.next_id += 1
        if params is not None:
            payload["params"] = params
        return self.send(payload)

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        self.proc.wait(timeout=30)
        self.log.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--server", default=None)
    parser.add_argument("--module", default=None)
    parser.add_argument("--pythonpath", default=None)
    parser.add_argument("--evidence", required=True)
    args = parser.parse_args(argv)
    evidence = Path(args.evidence)
    evidence.mkdir(parents=True, exist_ok=True)
    log = evidence / "mcp-transcript.jsonl"
    if args.module:
        env = dict(__import__("os").environ)
        if args.pythonpath:
            env["PYTHONPATH"] = args.pythonpath
        client = Client([sys.executable, "-m", args.module, "--root", args.root, "--mcp-token", args.token], log, cwd=args.pythonpath, env=env)
    else:
        client = Client([sys.executable, args.server, "--root", args.root, "--mcp-token", args.token], log)
    try:
        init = client.send(INIT)
        client.notify("notifications/initialized")
        tools = client.call("tools/list")
        names = [tool.get("name") for tool in tools.get("result", {}).get("tools", [])]
        print("TOOLS", len(names), names[:10])
        def pick(fragment: str) -> str | None:
            for name in names:
                if name and fragment in name:
                    return name
            return None
        for fragment in ("version", "root__status", "receipt"):
            tool_name = pick(fragment)
            if tool_name:
                client.call("tools/call", {"name": tool_name, "arguments": {}})
        status = client.call("tools/call", {"name": pick("root__status") or "host__status", "arguments": {}})
        assert status.get("result") is not None
    finally:
        client.close()
    print("MCP-OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
