"""Local PDF library for scholark-1: index, identify, and search local PDFs."""

import os
import sys

LIBS_DIR = os.path.expanduser("~/.cache/scholark-1/libs")


def ensure_libs_path() -> None:
    """Append the optional-deps side-directory (fastembed) to sys.path.

    Packages installed via enable_semantic_search live here so they survive
    uvx venv rebuilds.
    """
    if os.path.isdir(LIBS_DIR) and LIBS_DIR not in sys.path:
        sys.path.append(LIBS_DIR)
