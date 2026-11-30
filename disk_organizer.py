#!/usr/bin/env python3
"""Backwards-compatible v1.0 wrapper for Smart Disk Organizer (sdo) v2.0."""

from __future__ import annotations

import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sdo.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
