"""Shared error envelope for the v0 HTTP API.

Every non-2xx answer is ``{"schema": "error/1", "error": {...}}``. The HTTP
status of a code comes from :mod:`operonsi.error_codes` where possible; the small
table below pins the codes this adapter raises itself.
"""

from __future__ import annotations

from typing import Any

ERROR_SCHEMA = "error/1"

_STATUS: dict[str, int] = {
    "invalid_request": 400,
    "invalid_argument": 400,
    "invalid_credentials": 401,
    "unauthorized": 401,
    "not_logged_in": 401,
    "invalid_token": 401,
    "forbidden": 403,
    "permission_denied": 403,
    "account_disabled": 403,
    "account_locked": 423,
    "unknown_command": 404,
    "command_unknown": 404,
    "receipt_unknown": 404,
    "usage_error": 400,
    "unknown_argument": 400,
    "file_required": 400,
    "ticket_required": 403,
    "invalid_elevated": 403,
    "elevated_expired": 403,
    "elevated_used": 403,
    "elevated_purpose_mismatch": 403,
    "owner_immutable": 403,
    "account_changed": 409,
    "account_exists": 409,
    "account_unknown": 404,
    "role_invalid": 400,
    "scope_invalid": 400,
    "transfer_quota_exceeded": 413,
    "ticket_invalid": 403,
    "internal_error": 500,
    "storage_quota_exceeded": 413,
    "file_changed": 409,
    "upload_failed": 409,
    "not_text": 400,
}


def http_status(code: str, default: int = 400) -> int:
    """Best-effort status for ``code`` without hard-failing on unknown codes."""
    if code in _STATUS:
        return _STATUS[code]
    try:  # the CLI table is authoritative where it knows the code
        from operonsi import error_codes

        status = error_codes.http_status(code) if code in error_codes.ERROR_CODES else default
    except Exception:  # pragma: no cover - defensive
        return default
    return status if isinstance(status, int) else default


class ApiError(Exception):
    """An HTTP-level failure with a stable machine code."""

    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        status: int | None = None,
        detail: Any = None,
    ) -> None:
        super().__init__(message or code)
        self.code = str(code)
        self.message = str(message or code)
        self.status = int(status) if status is not None else http_status(self.code)
        self.detail = detail

    def document(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail is not None:
            error["detail"] = self.detail
        return {"schema": ERROR_SCHEMA, "error": error}
