#!/usr/bin/env python3
"""Minimal MCP stdio client for the 6.0.0 acceptance checks.

The install-round E2E must drive the *installed* application through its own
MCP server instead of editing product state by hand, so this helper speaks the
subset of the MCP JSON-RPC protocol that ``operonsi mcp`` implements:
``initialize``, ``tools/list`` and ``tools/call``.

Example (Windows)::

    python scripts/mcp_e2e.py --exe C:\\...\\bin\\operonsi.cmd \
        --profile C:\\Users\\me\\.operonsi\\profiles\\<id> \
        --tool operonsi_environments --args '{"brief": true}'

Use ``--list`` to print the tool names and input schemas the installed server
advertises.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys


class McpError(RuntimeError):
    pass


class Client:
    def __init__(self, command: list[str], cwd: str | None = None, log: str | None = None) -> None:
        self.stderr = open(log, 'w', encoding='utf-8') if log else subprocess.DEVNULL
        self.process = subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.stderr, text=True, encoding='utf-8', bufsize=1)
        self._next = 0

    def _send(self, payload: dict) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(payload) + '\n')
        self.process.stdin.flush()

    def _read(self) -> dict:
        assert self.process.stdout is not None
        line = self.process.stdout.readline()
        if not line:
            raise McpError('MCP server closed the stream')
        return json.loads(line)

    def request(self, method: str, params: dict | None = None) -> dict:
        self._next += 1
        message = {'jsonrpc': '2.0', 'id': self._next, 'method': method}
        if params is not None:
            message['params'] = params
        self._send(message)
        while True:
            reply = self._read()
            if reply.get('id') != self._next:
                continue
            if 'error' in reply:
                raise McpError(json.dumps(reply['error'], ensure_ascii=False))
            return reply.get('result') or {}

    def notify(self, method: str, params: dict | None = None) -> None:
        message = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            message['params'] = params
        self._send(message)

    def initialize(self) -> dict:
        result = self.request('initialize', {
            'protocolVersion': '2024-11-05',
            'capabilities': {},
            'clientInfo': {'name': 'operonsi-e2e', 'version': '6.0.0'},
        })
        self.notify('notifications/initialized')
        return result

    def close(self) -> None:
        try:
            if self.process.stdin:
                self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
        if self.stderr not in (None, subprocess.DEVNULL):
            self.stderr.close()


def _utf8_stdio() -> None:
    """Keep tool payloads printable on Windows consoles using a legacy codepage."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            try:
                reconfigure(encoding='utf-8')
            except (OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', required=True, help='installed bin/operonsi.cmd or python launcher')
    parser.add_argument('--profile', help='profile directory passed to `operonsi mcp`')
    parser.add_argument('--workspace', help='workspace override passed to the CLI')
    parser.add_argument('--tool', help='tool name to call')
    parser.add_argument('--args', default='{}', help='JSON object with the tool arguments')
    parser.add_argument('--args-file', help='read the tool arguments from this UTF-8 JSON file')
    parser.add_argument('--list', action='store_true', help='print tool names and schemas')
    parser.add_argument('--raw', action='store_true', help='print the raw tools/call result')
    parser.add_argument('--log', help='capture the server stderr into this file')
    options = parser.parse_args(argv)

    command = [options.exe, 'mcp', '--allow-run', '--allow-plugins']
    if command[0].lower().endswith(('.cmd', '.bat')):
        command = ['cmd.exe', '/c'] + command
    if options.profile:
        command += ['--profile-dir', options.profile]
    if options.workspace:
        command += ['--workspace', options.workspace]

    client = Client(command, log=options.log)
    try:
        init = client.initialize()
        if options.list:
            tools = client.request('tools/list', {}).get('tools') or []
            print(json.dumps({
                'server': init.get('serverInfo'),
                'tools': [{'name': item.get('name'),
                           'description': (item.get('description') or '').strip()[:120],
                           'input': item.get('inputSchema')} for item in tools],
            }, ensure_ascii=False, indent=1))
            return 0
        if not options.tool:
            parser.error('--tool or --list is required')
        if options.args_file:
            with open(options.args_file, encoding='utf-8') as stream:
                arguments = json.load(stream)
        else:
            arguments = json.loads(options.args)
        result = client.request('tools/call', {
            'name': options.tool,
            'arguments': arguments,
        })
        if options.raw:
            print(json.dumps(result, ensure_ascii=False, indent=1))
            return 0
        content = result.get('content') or []
        text = ''.join(item.get('text', '') for item in content if item.get('type') == 'text')
        print(text or json.dumps(result, ensure_ascii=False))
        return 0 if not result.get('isError') else 1
    finally:
        client.close()


if __name__ == '__main__':
    sys.exit(main())
