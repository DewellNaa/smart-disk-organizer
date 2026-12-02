"""Opt-in update checker against the project's GitHub Releases feed.

Standard library only.  Nothing here runs unless the user explicitly asks
for an update check, and every network/parse failure is converted into a
plain ``{"ok": False, "error": ...}`` result so the GUI never crashes.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Dict, Tuple

DEFAULT_REPO = "DewellNaa/smart-disk-organizer"
_RELEASE_API = "https://api.github.com/repos/{repo}/releases/latest"


def parse_version(value: str) -> Tuple[int, int, int]:
    """Parse a version like ``"v2.3.0"`` into ``(2, 3, 0)``.

    Missing components are zero-filled so releases such as ``2.3`` still
    compare correctly against a full ``x.y.z`` version.
    """
    parts = [int(n) for n in re.findall(r"\d+", str(value or ""))[:3]]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def check_latest_release(
    current_version: str,
    repo: str = DEFAULT_REPO,
    timeout: float = 4.0,
) -> Dict[str, Any]:
    """Return the latest GitHub release plus an ``has_update`` flag.

    Offline, timeout, 404 and malformed-payload cases all return
    ``{"ok": False, "error": "..."}`` instead of raising.
    """
    try:
        url = _RELEASE_API.format(repo=repo)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "SmartDiskOrganizer",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(request, timeout=max(0.1, float(timeout))) as response:
            payload = response.read().decode("utf-8", "replace")

        info = json.loads(payload)
        if not isinstance(info, dict):
            raise ValueError("Unexpected release payload")

        tag = str(info.get("tag_name") or "").strip()
        latest = tag[1:] if tag[:1] in ("v", "V") else tag
        return {
            "ok": True,
            "current": current_version,
            "latest": latest,
            "tag": tag,
            "has_update": parse_version(latest) > parse_version(current_version),
            "release_url": str(info.get("html_url") or ""),
            "notes": str(info.get("body") or "")[:2000],
        }
    except Exception as exc:  # network, timeout, HTTP error, JSON, missing keys
        return {"ok": False, "error": str(exc) or exc.__class__.__name__}
