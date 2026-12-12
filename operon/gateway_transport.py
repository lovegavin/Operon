"""One-shot instruction transports for peer gateways.

``INSTRUCTION-v1 §4``: an instruction that targets another gateway is *forwarded*
over exactly one ``issue`` call and the response is used as received — the
forwarding gateway never re-executes the instruction, never rewrites the plan and
never invents a receipt.  This module owns the transport half of that seam:

* :class:`GatewayTransportError` — the peer could not be opened, the call failed,
  timed out, or the answer was not a protocol response.  The caller maps it to
  ``gateway_unreachable`` (one protocol error, no new code).
* :class:`ManagerInstructionTransport` — reuses :class:`operon.remote_ops.ManagerTransport`
  so an already-connected peer receives ``issue_instruction`` with
  ``{"instruction": <INSTRUCTION-v1 request>}``.
* :class:`HttpInstructionTransport` — ``POST {address}/api/pool/instructions`` for a
  peer reachable by URL.
* :func:`forward_instruction` — opens one transport, submits, closes it, and
  validates the answer without touching the envelope the peer returned.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

DEFAULT_TIMEOUT_SECONDS = 5.0


class GatewayTransportError(Exception):
    """A peer gateway could not be reached or did not answer a protocol response."""

    code = "gateway_unreachable"

    def __init__(self, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = {key: value for key, value in dict(details or {}).items()
                        if value not in (None, "", [], {})}


def _reason(error: BaseException) -> str:
    return str(error) or type(error).__name__


class ManagerInstructionTransport:
    """Submit an instruction through an already-connected remote manager."""

    def __init__(self, manager: Any, key: str) -> None:
        from .remote_ops import ManagerTransport

        self.key = str(key)
        self._transport = ManagerTransport(manager, self.key)

    def submit_instruction(self, instruction: Mapping[str, Any]) -> Mapping[str, Any]:
        # One-shot: open, call, close, like every other remote operation.
        self._transport.connect()
        try:
            answer = self._transport.call("issue_instruction",
                                          {"instruction": dict(instruction)})
        finally:
            try:
                self._transport.close()
            except Exception:  # noqa: BLE001 - closing a failed link is best effort
                pass
        if not isinstance(answer, Mapping):
            raise GatewayTransportError("the peer gateway answered no object",
                                        details={"connection": self.key})
        return dict(answer)


class HttpInstructionTransport:
    """Forward one instruction to a peer's ``/api/pool/instructions``."""

    def __init__(self, address: str, *, token: str | None = None,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.address = str(address).rstrip("/")
        self.token = token
        self.timeout = float(timeout)

    def _document(self, document: Any) -> Mapping[str, Any]:
        if not isinstance(document, Mapping):
            raise GatewayTransportError("the peer gateway answered no object",
                                        details={"address": self.address})
        if document.get("status") in {"ok", "error"}:
            return dict(document)
        error = document.get("error")
        if isinstance(error, Mapping) and error.get("code"):
            # The pool endpoint wraps protocol errors as {"error": {...}}.
            return {"status": "error", "error": dict(error)}
        raise GatewayTransportError("the peer gateway answered no usable response",
                                    details={"address": self.address})

    def submit_instruction(self, instruction: Mapping[str, Any]) -> Mapping[str, Any]:
        body = json.dumps({"instruction": dict(instruction)},
                          sort_keys=True, separators=(",", ":")).encode("utf-8")
        headers = {"content-type": "application/json", "accept": "application/json"}
        if self.token:
            headers["x-pool-token"] = str(self.token)
        request = urllib.request.Request(f"{self.address}/api/pool/instructions",
                                         data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as error:
            # §7 error objects travel in the body of a 4xx/5xx answer.
            try:
                return self._document(json.loads(error.read()))
            except GatewayTransportError:
                raise
            except (ValueError, OSError) as decode_error:  # noqa: BLE001
                raise GatewayTransportError(_reason(decode_error),
                                            details={"address": self.address}) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise GatewayTransportError(_reason(error),
                                        details={"address": self.address}) from None
        try:
            return self._document(json.loads(raw))
        except GatewayTransportError:
            raise
        except (ValueError, OSError) as error:  # noqa: BLE001
            raise GatewayTransportError(_reason(error),
                                        details={"address": self.address}) from None


def transport_for(target: Mapping[str, Any], *, factory: Callable[[Mapping], Any] | None = None,
                  manager: Any = None, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> Any | None:
    """Open the one transport that reaches ``target``, or ``None`` when unwired.

    A caller-supplied ``factory`` (the historical ``remote_fn`` seam) wins; next
    comes an already-managed peer connection; last a plain HTTP address.  A target
    with neither is not reachable and the caller reports ``gateway_unreachable``.
    """
    if factory is not None:
        try:
            return factory(dict(target))
        except GatewayTransportError:
            raise
        except Exception as error:  # noqa: BLE001 - a transport that cannot open
            raise GatewayTransportError(_reason(error),
                                        details={"gateway": target.get("id")}) from None
    peer = dict(target.get("peer") or {})
    if manager is not None and peer:
        key = str(peer.get("connection") or peer.get("profile")
                  or peer.get("id") or target.get("id") or "")
        if key:
            return ManagerInstructionTransport(manager, key)
    address = str(peer.get("address") or target.get("address") or "")
    if address.startswith(("http://", "https://")):
        return HttpInstructionTransport(address, token=peer.get("token"), timeout=timeout)
    return None


def forward_instruction(target: Mapping[str, Any], instruction: Mapping[str, Any], *,
                        factory: Callable[[Mapping], Any] | None = None,
                        manager: Any = None,
                        timeout: float = DEFAULT_TIMEOUT_SECONDS) -> dict:
    """Submit one instruction once and return the peer's answer unchanged."""
    transport = transport_for(target, factory=factory, manager=manager, timeout=timeout)
    if transport is None:
        raise GatewayTransportError(
            f"gateway {target.get('id')!r} is not reachable from this runtime: "
            "no transport is wired to it",
            details={"gateway": target.get("id"), "known": target.get("known")})
    try:
        answer = (transport.submit_instruction(dict(instruction))
                  if hasattr(transport, "submit_instruction")
                  else transport(dict(instruction)))
    except GatewayTransportError:
        raise
    except Exception as error:  # noqa: BLE001 - transport failure is a protocol error
        raise GatewayTransportError(_reason(error),
                                    details={"gateway": target.get("id")}) from None
    if not isinstance(answer, Mapping) or answer.get("status") not in {"ok", "error"}:
        raise GatewayTransportError("the target gateway returned no usable response",
                                    details={"gateway": target.get("id")})
    return dict(answer)
