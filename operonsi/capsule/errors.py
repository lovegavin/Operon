"""Typed capsule errors with normative protocol codes."""

CAPSULE_PATH_REJECTED = "capsule_path_rejected"
CAPSULE_IDENTITY_MISMATCH = "capsule_identity_mismatch"
CAPSULE_CONTENT_VIOLATION = "capsule_content_violation"
CAPSULE_MANIFEST_INVALID = "capsule_manifest_invalid"
MANIFEST_DUPLICATE_KEY = "manifest_duplicate_key"
NEEDS_SLOT = "needs_slot"
CAPSULE_NOT_FOUND = "capsule_not_found"
CAPSULE_EXISTS = "capsule_exists"
CAPSULE_ID_INVALID = "capsule_id_invalid"
CAPSULE_ARCHIVE_INVALID = "capsule_archive_invalid"
CAPSULE_ARCHIVE_TOO_LARGE = "capsule_archive_too_large"
CAPSULE_MANIFEST_PATH_TRAVERSAL = "capsule_manifest_path_traversal"
CAPSULE_OPERATOR_MISSING = "capsule_operator_missing"
CAPSULE_STEP_INVALID = "capsule_step_invalid"
CAPSULE_ASSET_PLAN_INVALID = "capsule_asset_plan_invalid"
CAPSULE_NOT_ACCEPTED = "capsule_not_accepted"
CAPSULE_ACCEPTED = "capsule_accepted"
CAPSULE_RUN_FAILED = "capsule_run_failed"
CAPSULE_REMOTE_FAILED = "capsule_remote_failed"
CAPSULE_CONNECTION_FAILED = "capsule_connection_failed"
CAPSULE_HAS_RESULTS = "capsule_has_results"
CAPSULE_RETURN_INVALID = "capsule_return_invalid"
PLAN_NOT_READY = "plan_not_ready"
LIBRARY_MISSING = "library_missing"
GRAPH_BINDING_REQUIRED = "graph_binding_required"
GRAPH_SHA256_MISMATCH = "graph_sha256_mismatch"
LIBRARY_NOT_INSTALLED = "library_not_installed"
LIBRARY_VERSION_MISMATCH = "library_version_mismatch"
OPERATOR_UNKNOWN = "operator_unknown"
OPERATOR_AMBIGUOUS = "operator_ambiguous"
VERSION_MISMATCH = "version_mismatch"


class CapsuleError(Exception):
    """A capsule contract violation.

    ``code`` is the normative error token from CAPSULE-MANIFEST-v1, so callers and the
    CF fixtures can assert it without string matching the message.
    """

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": self.details}
