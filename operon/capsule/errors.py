"""Typed capsule errors with normative protocol codes."""

CAPSULE_PATH_REJECTED = "capsule_path_rejected"
CAPSULE_IDENTITY_MISMATCH = "capsule_identity_mismatch"
CAPSULE_CONTENT_VIOLATION = "capsule_content_violation"
CAPSULE_MANIFEST_INVALID = "capsule_manifest_invalid"
MANIFEST_DUPLICATE_KEY = "manifest_duplicate_key"
NEEDS_SLOT = "needs_slot"


class CapsuleError(Exception):
    """A capsule contract violation.

    ``code`` is the normative error token from CAPSULE-MANIFEST-v1, so callers and the
    CF fixtures can assert it without string matching the message.
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
