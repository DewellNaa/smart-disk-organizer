"""Centralized safety guard for destructive operations.

All delete/move entry points must call :func:`guard_target` before touching the
filesystem.  The guard is intentionally strict: ambiguous paths are refused.
"""

from __future__ import annotations

import os
from typing import Tuple

from ..config import is_whitelisted, load_whitelist
from .system import SYSTEM_EXCLUDED_DIRS, get_sdo_home, is_junction_or_reparse


def is_filesystem_root(path: str | os.PathLike[str]) -> bool:
    """True for ``C:\\`` / ``/`` style roots that must never be recycled."""
    p = os.path.abspath(os.path.normpath(os.fspath(path)))
    return os.path.dirname(p) == p


def _first_component(path: str) -> str:
    p = os.path.abspath(os.path.normpath(path))
    drive, tail = os.path.splitdrive(p)
    if drive and tail:
        parts = [x for x in tail.split(os.sep) if x]
    else:
        parts = [x for x in p.split(os.sep) if x]
    return parts[0].lower() if parts else ""


def _own_home(path: str) -> bool:
    """Refuse to delete sdo's own config / audit / ledger directory."""
    p = os.path.normcase(os.path.abspath(os.path.normpath(path)))
    home = os.path.normcase(os.path.abspath(str(get_sdo_home())))
    return p == home or p.startswith(home + os.sep)


def guard_target(
    target: str | os.PathLike[str],
    action: str = "recycle",
    check_whitelist: bool = True,
) -> Tuple[bool, str]:
    """Return ``(allowed, reason)`` for a destructive action on ``target``.

    Refuses: filesystem roots, protected system locations, whitelisted paths,
    sdo's own home, and reparse points (Junctions / symlinks).
    """
    raw = os.fspath(target)
    path = os.path.abspath(os.path.normpath(raw))
    protected = {x.lower() for x in SYSTEM_EXCLUDED_DIRS}

    if is_filesystem_root(path):
        return False, f"Blocked {action}: filesystem root is never allowed ({path})"
    if _own_home(path):
        return False, f"Blocked {action}: sdo config/audit home is protected"

    if check_whitelist and is_whitelisted(path, load_whitelist()):
        return False, f"Blocked {action}: path is whitelisted"

    # The target itself must never be a protected system name or a reparse point.
    leaf = os.path.basename(path.rstrip(os.sep)).lower()
    if leaf in protected:
        return False, f"Blocked {action}: protected system directory ({leaf})"
    if is_junction_or_reparse(path):
        return False, f"Blocked {action}: target is a Junction/symlink/reparse point"

    # A first-level protected directory may only be acted on *inside* it,
    # never on the protected directory itself (e.g. C:\\Windows is banned,
    # C:\\Users\\me\\AppData\\Local\\Temp is fine).
    first = _first_component(path)
    if first in protected:
        drive, tail = os.path.splitdrive(path)
        components = [x for x in tail.split(os.sep) if x]
        if len(components) == 1:
            return False, f"Blocked {action}: protected system directory ({first})"

    return True, "ok"
