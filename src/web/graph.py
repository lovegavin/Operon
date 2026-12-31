"""Compatibility import for the shared metadata-only planning implementation."""
import sys
from operonsi.planning import graph_compiler as _implementation
sys.modules[__name__] = _implementation
