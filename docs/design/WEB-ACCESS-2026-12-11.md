# Web access boundary (Host / Origin / CSRF)

Status: implemented 2026-12-11 in `src/web/access.py`, `src/web/api.py`,
`src/web/profile.py`, `operon/headless.py` and `operon/cli.py`; tests in
`tests/test_web_access.py`.  Closes the P0 gaps U135 and U147 in
[the user-action matrix](USER-ACTION-MATRIX-2026-12-11.md).

## 1. Problem

The desktop host decided whether a request was local from the connection and
the request headers, and rejected everything that was not loopback.  That kept a
single-machine install safe, but it also meant that a headless `operon serve
--host 0.0.0.0` (the way a colleague or a reverse proxy is given access) could
only get `403` for every browser request, or — with the old code — was bound
publicly without any origin restriction at all.  There was no configuration to
name the origins a deployment actually uses.

## 2. Rules

One shared admission function, `admit()`, runs in both application hosts.  It is
the first `http` middleware, so a rejected request never reaches a route:

| Request | Host header | Origin header | Result |
| --- | --- | --- | --- |
| same-origin browser page at a trusted name | trusted | absent or equal to Host | admitted |
| same-origin browser write (desktop) | trusted | equal to Host | admitted only with `X-Studio-Token` |
| cross-site browser request | trusted | foreign origin | `403 origin_not_allowed` |
| confused origin | trusted | trusted name, different port | `403 origin_host_mismatch` |
| DNS rebinding | attacker name | attacker origin | `403 host_not_allowed` |
| curl / MCP / CLI / top-level navigation | trusted | absent | admitted; writes still need the session token |
| test client (`testing=True`) | not checked | not checked | admitted; CSRF stays enabled |

Details:

- **Trusted hosts.** Loopback names (`127.0.0.1`, `localhost`, `::1`) on any
  port, every origin in the configured allow-list, and — only with
  `--allow-remote` — every address this machine resolves to.
- **Origin must equal Host.** The `Origin` header is parsed into
  scheme/host/port and compared with the `Host` header, including the port that
  the scheme implies (`http://host` means port 80).  A request whose `Host` and
  `Origin` disagree is rejected even when both are trusted.
- **No origin reflection.** Rejections are a plain `{"code", "message"}` JSON
  body.  The server never emits `Access-Control-Allow-Origin`, so a malicious
  page cannot use the response to learn which origins would be accepted, and
  cross-origin JavaScript cannot read responses.  The boundary is not CORS: a
  supported deployment serves its page from the trusted origin (same-origin).
- **Writes only.** CSRF (`X-Studio-Token`) applies to non-safe methods under
  `/api/`; `/api/v1/` and `/api/agent/` are exempt because those clients carry
  their own bearer/agent tokens.  Reads never need the token.
- **Fail closed.** A malformed `config.json` logs a warning and keeps the remote
  allow-list empty instead of guessing; an invalid allow-list entry raises at
  startup instead of being skipped silently.

## 3. Configuration

Allowed origins live next to the other server settings, in the profile data
directory:

```json
{
  "server": {
    "allowed_origins": [
      "http://192.168.1.10:8123",
      "https://operon.example.org"
    ]
  }
}
```

- File: `<data dir>/config.json` (`~/.operon/studio/workspace/.studio/config.json`
  for the default desktop profile; `<workspace>/.studio/config.json` when the
  service was started with `--workspace`, and `--data-dir` when given).
- Environment: `OPERON_ALLOWED_ORIGINS`, comma separated, merged with the file.
  Duplicates are removed; an empty value adds nothing.
- Entry grammar: `scheme://host[:port]` with `http` or `https`, a host name or
  address, and an optional port.  Paths, queries, user information and other
  schemes are rejected at startup.  A missing port means the scheme default.
- Matching is scheme + host + port.  `http://192.168.1.10:8123` does not admit
  `https://192.168.1.10:8123` or `http://192.168.1.10:9000`.
- Changes need a restart; the policy is built once when the application starts.

`--allow-remote` is the escape hatch for "I do not know which interface address
this machine gets".  It trusts **every address this machine resolves to**, not
just the one the client used, so prefer an explicit allow-list whenever the
address is stable.

## 4. Command line

```
operon serve [--host 127.0.0.1|localhost|::1|0.0.0.0] [--port N] [--allow-remote]
```

- `--host` defaults to `127.0.0.1`; `--port 0` (the default) picks a free port.
- A named interface (`--host 192.168.1.10`) is refused.  Bind `0.0.0.0` and pin
  the public names with `server.allowed_origins`, or use `--allow-remote`.
- Binding `0.0.0.0` without an allow-list prints a multi-line warning on stderr:
  the socket is open, but remote browsers still receive `403` because only
  loopback origins are trusted.  Loopback clients keep working.
- `--allow-remote` on `0.0.0.0` prints the addresses it now trusts and reminds
  the operator that `server.allowed_origins` is the stricter option.

## 5. Threat model

Assets: one user's workflow definitions, local input files, credentials used by
operators, and the ability to start jobs.

| Threat | Why it fails |
| --- | --- |
| DNS rebinding (attacker domain resolves to `127.0.0.1`) | browser sends `Host: evil.test`; the host is not trusted, so `403 host_not_allowed` |
| CSRF from a malicious page | cross-site `Origin` is rejected; a write needs `X-Studio-Token` from the page itself |
| Unintended LAN exposure | only `0.0.0.0` opens the socket, and it warns unless an allow-list or `--allow-remote` is configured |
| Reverse proxy leaks the backend port | the proxy talks to loopback; the browser's `Host`/`Origin` must name a configured origin |
| Origin confusion (`127.0.0.1` vs `localhost` vs port) | Host and Origin must match exactly |

Non-goals and limits:

- No TLS.  Terminate TLS in a reverse proxy; plain HTTP over a network exposes
  the session token.
- No user accounts.  Anyone who can reach the port and load the page receives
  the same session token, so `--allow-remote` is "trusted single-user LAN", not
  "authenticated users".  Keep it behind a firewall or VPN.
- No CORS.  Third-party pages cannot call the API; only pages served by the
  trusted origin work.
- Headless agent clients authenticate per route (bearer/agent tokens); they have
  no `Origin` and are admitted by the non-browser rule above.

## 6. Deployment examples

**Desktop, single machine.**  No configuration.  Open
`http://127.0.0.1:8123`; `localhost` also works.

**LAN, same origin.**

```bash
operon serve --host 0.0.0.0 --port 8123
```

with `server.allowed_origins: ["http://192.168.1.10:8123"]` in the data
directory's `config.json`.  Colleagues open `http://192.168.1.10:8123`; requests
arriving with any other `Host`/`Origin` get `403`.

**Reverse proxy (HTTPS at the edge).**  Keep the service on loopback:

```nginx
location / {
    proxy_pass http://127.0.0.1:8123;
    proxy_set_header Host $host;
    proxy_set_header Origin $http_origin;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

with `server.allowed_origins: ["https://operon.example.org"]`.  The proxy must
forward `Host` and `Origin` unchanged; rewriting `Host` to `127.0.0.1` produces
`403 host_not_allowed`, and dropping `Origin` turns a browser write into a
non-browser request that still needs the session token.

**Unknown LAN address.**  `operon serve --host 0.0.0.0 --port 8123
--allow-remote`; read the printed warning and prefer an allow-list once the
address is stable.

**Headless agent host.**  `operon serve --host 127.0.0.1 --port 8123` and point
the CLI/MCP client at it; non-browser clients need no `Origin`, and writes use
the existing agent token flow.

## 7. Failure codes

| HTTP | `code` | Meaning |
| --- | --- | --- |
| 403 | `host_not_allowed` | `Host` is not a trusted host name |
| 403 | `origin_not_allowed` | `Origin` is unparseable or not in the allow-list |
| 403 | `origin_host_mismatch` | `Origin` and `Host` name different endpoints |
| 403 | `session_token_required` | desktop write without a valid `X-Studio-Token` |

The body is `{"code": ..., "message": ...}`; no CORS header is added.

## 8. Verification

```bash
python -m pytest tests/test_web_access.py -q
```

The suite drives the shared `admit()` boundary through a Starlette middleware
with the same call both hosts install, and a source guard asserts that
`src/web/api.py` and `operon/headless.py` still use it.  Cases: loopback and
`localhost` admitted; foreign origin rejected without reflection; configured LAN
origin admitted while an unconfigured one is not; Host/Origin port mismatch;
`Origin: null`; write without origin needs the token; `/api/v1` CSRF exemption;
`--allow-remote` trusts only this machine's addresses; the `0.0.0.0` warning;
config + environment merge; malformed config fails closed; invalid entries;
`testing=True` skips host checks but keeps CSRF.

The full application is not built in the test file because constructing
`Application(settings)` scans the operator library; the boundary itself is
independent of that scan.
