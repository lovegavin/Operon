"""Compatibility import for the shared metadata-only planning implementation."""
import sys
from operonsi.planning import graph_models as _implementation
sys.modules[__name__] = _implementation
