"""Compatibility entry point after removal of bundled narrative documentation.

OperonSI has one specification authority: the protocol set in ``docs/protocol``.
The former prose guides were not part of that authority and must not be
reintroduced inside the package.
"""
import hashlib

from . import __version__

_NOTICE = (
    "Narrative documentation is not bundled with OperonSI. The only specification "
    "is the complete protocol set under docs/protocol in the source repository."
)
TOPICS = {}
_RETIRED = frozenset(("bootstrap", "start", "operators", "canvas", "workflow",
                      "server", "jobs", "results", "api"))


def guide(topic='start', *, if_sha256=None):
    """Return a machine-readable notice instead of reading deleted guide prose."""
    if topic != 'index' and topic not in _RETIRED:
        raise ValueError("Unknown guide topic. Consult docs/protocol/.")
    digest = hashlib.sha256(_NOTICE.encode('utf-8')).hexdigest()
    result = {'topic': topic, 'version': __version__, 'sha256': digest}
    if topic == 'index':
        return {**result, 'topics': []}
    if if_sha256 == digest:
        return {**result, 'not_modified': True}
    return {**result, 'content': _NOTICE}


def instructions():
    """Return the protocol-only runtime notice."""
    return _NOTICE
