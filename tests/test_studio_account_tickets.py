"""Focused contract tests for the owner Studio account ticket lifecycle.

The owner account page executes account.* commands directly.  A ticketless
request must first receive ``ticket_required`` and then reuse the existing
password-confirmation helper (``withTicket``) so the one-shot elevated ticket
is passed back with the *same* command and arguments.  The generic command
form has the same requirement.
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STUDIO = ROOT / "src" / "web" / "v0" / "studio"
APP = STUDIO / "app.js"


def _between(text: str, start: str, end: str) -> str:
    left = text.index(start)
    return text[left:text.index(end, left)]


def test_ticket_protected_account_actions_use_the_shared_ticket_challenge() -> None:
    js = APP.read_text(encoding="utf-8")
    action = _between(js, "async function accountAction(", "async function createAccount(")
    create = _between(js, "async function createAccount(", "async function resetAccount(")
    reset = _between(js, "async function resetAccount(", "function tokenExpired(")

    assert 'const outcome = await commandWithTicket("account." + action, { name });' in action
    assert 'if (!outcome.ok)' in action
    # UI errors go through the localized notice renderer; raw error codes must
    # not be written directly into the account detail text.
    assert 'state.accountDetail = errorNotice(outcome.error || { code: "error", message: "account action failed" });' in action
    assert "state.accountDetail = errorNotice(error);" in action
    assert "detail.textContent" not in action
    assert 'await runQuery("account." + action, { name });' not in action
    assert 'const document = await commandWithTicket("account.create", {' in create
    assert 'const document = await commandWithTicket("account.reset", { name });' in reset
    assert 'await executeCommand("account.create"' not in create
    assert 'await executeCommand("account.reset"' not in reset

    builtin = json.loads((ROOT / "operon" / "builtin.json").read_text(encoding="utf-8"))
    commands = {entry["name"]: entry for entry in builtin["commands"]}
    for name in ("account.create", "account.reset", "account.disable", "account.enable", "account.unlock", "account.delete"):
        assert commands[name]["ticket"] == "command", name


def test_with_ticket_retries_same_command_and_args_once_with_fresh_ticket() -> None:
    js = APP.read_text(encoding="utf-8")
    with_ticket = _between(js, "async function withTicket(", "async function commandWithTicket(")
    request = _between(js, "async function requestTicket(", "async function loadLibrariesPage(")

    assert "let outcome = await run(command, args);" in with_ticket
    assert 'outcome.error.code === "ticket_required"' in with_ticket
    assert 'let purpose = compute ? `${command}:${args.name}` : command;' in with_ticket
    assert 'purpose = [command, args.name, ...values].join(":");' in with_ticket
    assert 'const ticket = await requestTicket(purpose, detail, "local", state.account ? state.account.username : "", outcome.deployment_sha256);' in with_ticket
    assert 'if (purpose === "library-installer.deploy-assets" && assetDigest(deploymentDigest))' in request
    assert request.count("body.deployment_sha256 = deploymentDigest;") == 1
    assert request.index("if (!password)") < request.index("body.deployment_sha256") < request.index('api("/api/elevated"')
    assert "outcome = await run(command, args, ticket);" in with_ticket
    assert with_ticket.count("run(command, args") == 2
    assert "ticket" not in with_ticket.split("let outcome", 1)[0]  # no pre-emptive ticket before challenge
    for forbidden in ("localStorage", "sessionStorage", "console.log", "document.cookie"):
        assert forbidden not in request
        assert forbidden not in with_ticket


def test_generic_command_form_uses_ticket_challenge_instead_of_direct_post() -> None:
    js = APP.read_text(encoding="utf-8")
    run_command = _between(js, "async function runCommand(", "async function runQuery(")

    assert 'const document = await commandWithTicket(command.id, args);' in run_command
    assert 'await api("/api/execute"' not in run_command
    assert "await refreshReceipts();" in run_command


def test_request_ticket_posts_password_only_in_the_elevated_request_body() -> None:
    js = APP.read_text(encoding="utf-8")
    request = _between(js, "async function requestTicket(", "async function loadLibrariesPage(")

    assert "const password = await askCredential(detail ||" in request
    assert "if (!password) return null;" in request
    assert "const body = { password, purpose };" in request
    assert 'api("/api/elevated", { method: "POST", body: JSON.stringify(body) })' in request
    assert "return issued.ticket;" in request
    assert "outcome = await run(command, args, ticket);" in js


def test_password_confirmation_uses_masked_in_page_dialog_only() -> None:
    js = APP.read_text(encoding="utf-8")
    page = (STUDIO / "index.html").read_text(encoding="utf-8")
    prompt = _between(js, "async function askCredential(", "async function requestTicket(")
    assert "window.prompt" not in js
    assert 'type="password"' in page
    assert 'autocomplete="off"' in page
    assert 'id="credential-dialog"' in page
    assert 'input.type = secret ? "password" : "text";' in prompt
    assert "input.value = \"\";" in prompt
    assert "dialog.showModal();" in prompt
    assert "input.focus();" in prompt
    assert "input.value = value;" not in prompt
    # Password confirmation must fully settle and clear the field on every exit.
    finish = _between(prompt, "const finish = (value) => {", "const onSubmit =")
    assert "input.value = \"\";" in finish
    assert '$("#credential-detail").textContent = "";' in finish
    assert "dialog.close();" in finish
    assert "resolve(value || null);" in finish
    for forbidden in ("localStorage", "sessionStorage", "console.log", "document.cookie"):
        assert forbidden not in prompt
    for prompt_call in ("window.prompt(", "prompt("):
        assert prompt_call not in js.replace("promptTemplate", "")
    # The library uninstall flow shares the same one-shot ticket boundary.
    uninstall = _between(js, "async function uninstallLibrary(", "function route(")
    assert 'const ticket = await requestTicket("library-installer.uninstall");' in uninstall
    assert "window.prompt" not in uninstall
    assert "ticket_required" in uninstall


def test_revoke_mcp_token_clears_one_time_client_config_after_success() -> None:
    js = APP.read_text(encoding="utf-8")
    revoke = _between(js, "async function revokeToken(", "async function refreshRoot(")
    assert 'const document = await executeCommand("mcp-token.revoke", { key_id: keyId });' in revoke
    # The one-time plaintext config is hidden synchronously, before the
    # statement even needs a fresh token list: a later failure or logout must
    # never leave it visible.
    assert revoke.count("hideMcpClientConfig();") >= 1
    assert revoke.index("hideMcpClientConfig();") < revoke.index('const document = await executeCommand("mcp-token.revoke"')
    assert revoke.index("hideMcpClientConfig();") < revoke.index("await loadTokens()")
    # The one-time secret block must also be inert when hidden/rebuilt.
    hide = _between(js, "function hideMcpClientConfig(", "function renderMcpClientConfig(")
    assert "card.hidden = true" in hide
    assert "text.textContent = \"\"" in hide
    assert "copy.disabled = true" in hide
