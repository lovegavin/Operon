"""Guard the optional MCP SDK version that the agent transport runs on.

The MCP server is built on :class:`mcp.server.fastmcp.FastMCP`.  The SDK is an
optional dependency of Operon (``mcp>=1.20,<2``) and different host installs
can carry different 1.x builds.  Route/ABI guarantees in the capsule protocol
say nothing about third-party SDK API drift, so the transport checks the SDK at
startup and reports a structured ``mcp_sdk_incompatible`` error instead of
failing later with an opaque missing-content-type error.

Operators never import this module or the MCP SDK; operator dependencies are
declared per environment lock and installed into the operator environment.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version as installed_version
from typing import Any, Callable, Mapping

SDK_MIN = (1, 20)
SDK_MAX_EXCLUSIVE = (2, 0)
SDK_RANGE_TEXT = "mcp>=1.20,<2"

# Content types the transport may forward to clients.  Missing entries do not
# make the SDK unusable, but content operations are reported as unavailable so
# callers can degrade instead of crashing mid-request.
CONTENT_TYPE_NAMES = (
    "Content",
    "TextContent",
    "ImageContent",
    "AudioContent",
    "EmbeddedResource",
)

LOWLEVEL_SERVER_MEMBERS = ("run", "create_initialization_options")


class McpSdkIncompatible(RuntimeError):
    """The installed MCP SDK cannot run this transport."""

    code = "mcp_sdk_incompatible"

    def __init__(self, message: str, *, report: "McpSdkReport | None" = None) -> None:
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class McpSdkReport:
    present: bool
    version: tuple[int, ...] | None
    content_types: tuple[str, ...]
    lowlevel_members: tuple[str, ...]
    detail: str

    @property
    def version_text(self) -> str:
        if not self.version:
            return "unknown"
        return ".".join(str(part) for part in self.version)

    @property
    def in_range(self) -> bool:
        if self.version is None:
            return False
        return SDK_MIN <= self.version < SDK_MAX_EXCLUSIVE

    @property
    def content_ops_available(self) -> bool:
        return "Content" in self.content_types

    @property
    def ok(self) -> bool:
        return self.present and self.in_range and not self.lowlevel_missing

    @property
    def lowlevel_missing(self) -> tuple[str, ...]:
        return tuple(
            name for name in LOWLEVEL_SERVER_MEMBERS if name not in self.lowlevel_members
        )

    def describe(self) -> str:
        parts = [
            f"mcp {self.version_text}" if self.present else "mcp missing",
            f"required {SDK_RANGE_TEXT}",
        ]
        if self.present and not self.in_range:
            parts.append("version outside the supported range")
        if self.lowlevel_missing:
            parts.append("missing lowlevel members: " + ", ".join(self.lowlevel_missing))
        if not self.content_ops_available:
            parts.append("content operations unavailable for this SDK build")
        if self.detail:
            parts.append(self.detail)
        return "; ".join(parts)


def _parse_version(text: str) -> tuple[int, ...] | None:
    parts: list[int] = []
    for chunk in str(text).split("."):
        if not chunk.isdigit():
            break
        parts.append(int(chunk))
    return tuple(parts) if parts else None


def _read_version() -> str:
    try:
        return installed_version("mcp")
    except PackageNotFoundError:
        module = import_module("mcp")
        return str(getattr(module, "__version__", "") or "")


def classify(
    *,
    version_text: str | None,
    types_module: Any | None,
    server_module: Any | None,
    detail: str = "",
) -> McpSdkReport:
    """Build a report from already-imported SDK objects (pure, for tests)."""
    present = version_text is not None or types_module is not None or server_module is not None
    content_types = tuple(
        name for name in CONTENT_TYPE_NAMES if types_module is not None and hasattr(types_module, name)
    )
    members = tuple(
        name
        for name in LOWLEVEL_SERVER_MEMBERS
        if server_module is not None and hasattr(server_module, name)
    )
    return McpSdkReport(
        present=present,
        version=_parse_version(version_text) if version_text else None,
        content_types=content_types,
        lowlevel_members=members,
        detail=detail,
    )


def probe(import_module: Callable[[str], Any] = import_module, version_lookup: Callable[[], str] = _read_version) -> McpSdkReport:
    """Inspect the installed MCP SDK without raising."""
    types_module = server_module = None
    detail = ""
    try:
        import_module("mcp.types")
        types_module = import_module("mcp.types")
        import_module("mcp.server.lowlevel")
        server_module = import_module("mcp.server.lowlevel").Server
    except Exception as error:  # pragma: no cover - exact import errors vary by SDK
        return McpSdkReport(
            present=False,
            version=None,
            content_types=(),
            lowlevel_members=(),
            detail=f"{type(error).__name__}: {error}",
        )
    try:
        version_text = version_lookup()
    except Exception:  # pragma: no cover - metadata is best effort
        version_text = None
    return classify(
        version_text=version_text,
        types_module=types_module,
        server_module=server_module,
        detail=detail,
    )


def require(report: McpSdkReport | None = None) -> McpSdkReport:
    """Return the report or raise a structured incompatibility error."""
    report = report or probe()
    if report.ok:
        return report
    remediation = (
        "Install a supported SDK on the host (pip install 'mcp>=1.20,<2'; "
        "the desktop app ships the tested build) and restart the MCP transport."
    )
    raise McpSdkIncompatible(
        f"MCP transport cannot start: {report.describe()}. {remediation}",
        report=report,
    )
