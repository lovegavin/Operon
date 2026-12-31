"""Shared error codes for the CLI, HTTP API, MCP and receipts."""

from __future__ import annotations

#: code -> (http status, stable one-line meaning)
ERROR_CODES: dict[str, tuple[int, str]] = {
    # lifecycle
    "not_initialized": (409, "the root has not completed first boot"),
    "already_initialized": (409, "the root already has an owner account"),
    "clock_skew": (409, "client/server clock difference exceeds the allowance"),
    # identity and authorization
    "permission_denied": (403, "the actor lacks the capability for this command"),
    "account_disabled": (403, "the account is disabled"),
    "authentication_failed": (401, "the supplied credential did not verify"),
    "ticket_expired": (403, "the human-signed ticket has expired"),
    "ticket_consumed": (409, "the one-shot ticket was already used"),
    "ticket_binding_mismatch": (403, "the ticket is bound to another account or root"),
    "ticket_plan_mismatch": (403, "the ticket does not cover this command or payload"),
    # target and transport
    "root_identity_mismatch": (409, "the remote root identity differs from its profile"),
    "remote_identity_mismatch": (409, "the peer presented an unexpected identity"),
    "remote_unauthorized": (401, "the remote session token is missing, invalid or revoked"),
    "remote_unsupported_channel": (409, "the channel build is not in this release"),
    "protocol_mismatch": (409, "peer speaks a different protocol revision"),
    # plans, capsules, graphs
    "plan_invalid": (422, "the plan fails schema or semantic validation"),
    "plan_stale": (409, "the submitted plan is not the current envelope version"),
    "capsule_invalid": (422, "the capsule manifest fails validation"),
    "graph_invalid": (422, "the graph fails schema validation"),
    "env_lock_invalid": (422, "the environment lock does not match its lockfile"),
    "ui_schema_invalid": (422, "the module ui.json fails schema validation"),
    "ticket_required": (403, "this command needs a one-shot ticket"),
    "ticket_unknown": (403, "the one-shot ticket is unknown or revoked"),
    "root_busy": (409, "a plan is running; retry when the root is idle"),
    "invalid_retention": (422, "the retention window is not a whole number of days"),
    "backup_target_invalid": (422, "the backup destination is missing, not empty or not a directory"),
    "backup_invalid": (422, "the backup directory is missing files or fails verification"),
    "restore_target_not_empty": (409, "restore needs an empty data directory"),
    "shared_mount_invalid": (422, "the shared mount name or path is invalid"),
    "shared_mount_exists": (409, "a shared mount with that name is already recorded"),
    "shared_mount_unknown": (404, "no shared mount has that name"),
    "uninstall_confirmation_required": (409, "uninstall requires --yes"),
    "uninstall_invalid": (422, "uninstall options conflict or the root is busy"),
    "tls_unavailable": (409, "the cryptography package is not available"),
    "operator_unknown": (404, "no installed operator has that id"),
    "module_unknown_command": (422, "the module has no command with that name"),
    "module_unsupported": (409, "third-party modules are not installable in 1.0.0"),
    # slots and libraries
    "slot_protocol_unavailable": (409, "no installed slot satisfies the required protocol"),
    "slot_manifest_invalid": (422, "the slot manifest fails validation"),
    "library_invalid": (422, "the library wheel or manifest fails validation"),
    "no_capable_tree": (409, "no installed execution tree satisfies the capsule"),
    # assets
    "asset_path_denied": (403, "the asset reference resolves outside allowed roots"),
    "asset_unavailable_on_target": (409, "a local asset reference does not exist on the executing root"),
    "asset_plan_invalid": (422, "the asset plan fails validation"),
    "asset_plan_read_only": (409, "the historical resolution is read-only"),
    "asset_schema_invalid": (422, "the asset declaration fails validation"),
    "asset_plan_id_mismatch": (422, "the plan identity or content digest is invalid"),
    "asset_plan_not_found": (404, "no saved asset plan with this id"),
    "asset_plan_exists": (409, "a saved asset plan already has this identity"),
    "asset_plan_changed": (409, "the asset plan changed while saving"),
    "asset_plan_incomplete": (422, "the plan omits a required asset"),
    "asset_assembly_failed": (409, "the asset store could not assemble the requested requirements"),
    # runs and receipts
    "run_not_found": (404, "no run exists with that identifier"),
    "receipt_not_found": (404, "no receipt exists with that identifier"),
    "run_conflict": (409, "the run journal and the requested action disagree"),
    # persistence
    "data_unwritable": (500, "the data root cannot be written"),
    "audit_unwritable": (500, "the audit log cannot be appended"),
    "data_schema_unsupported": (409, "persisted data was written by an unsupported schema"),
    "backup_invalid": (422, "the archive is not a valid OperonSI backup"),
    "export_invalid": (422, "the archive is not a valid OperonSI export"),
}

#: CLI exit status for a failure carrying the given code.
EXIT_CODES: dict[str, int] = {
    "not_initialized": 3,
    "already_initialized": 3,
    "clock_skew": 3,
    "permission_denied": 4,
    "account_disabled": 4,
    "authentication_failed": 4,
    "ticket_expired": 4,
    "ticket_consumed": 4,
    "ticket_binding_mismatch": 4,
    "ticket_plan_mismatch": 4,
    "root_identity_mismatch": 5,
    "remote_identity_mismatch": 5,
    "remote_unauthorized": 5,
    "remote_unsupported_channel": 5,
    "protocol_mismatch": 5,
    "data_unwritable": 6,
    "audit_unwritable": 6,
    "data_schema_unsupported": 6,
    "ticket_required": 4,
    "ticket_unknown": 4,
    "root_busy": 4,
    "invalid_retention": 2,
    "backup_target_invalid": 2,
    "backup_invalid": 4,
    "restore_target_not_empty": 2,
    "shared_mount_invalid": 2,
    "shared_mount_exists": 2,
    "shared_mount_unknown": 2,
    "uninstall_confirmation_required": 2,
    "uninstall_invalid": 2,
    "tls_unavailable": 4,
    "operator_unknown": 2,
}

MESSAGE_MAX = 240


def describe(code: str) -> str:
    """Return the stable human meaning for ``code``."""

    return ERROR_CODES.get(code, (500, "unknown error"))[1]


def http_status(code: str) -> int:
    return ERROR_CODES.get(code, (500, ""))[0]


__all__ = ["ERROR_CODES", "EXIT_CODES", "MESSAGE_MAX", "describe", "http_status"]
