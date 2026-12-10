"""Error type shared by the asset store, manifest verification and locks."""

from __future__ import annotations


class AssetError(Exception):
    """A stable machine-readable asset error (``code`` matches ASSET-MANIFEST-v1 §6)."""

    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}
