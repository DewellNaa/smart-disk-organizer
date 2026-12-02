"""Low-level Windows filesystem utilities, reconciliation, and audit history."""

from __future__ import annotations

import ctypes
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Windows File Attributes Flags
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000

SYSTEM_EXCLUDED_DIRS = {
    "$recycle.bin",
    "system volume information",
    "recovery",
    "msocache",
    "config.msi",
    "windows",
    "$windows.~bt",
    "$windows.~ws",
    "perflogs",
}

VHD_EXTENSIONS = {".vhdx", ".vmdk", ".qcow2", ".vdi"}


def configure_utf8_io() -> None:
    """Ensure UTF-8 stdout/stderr on Windows terminals."""
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
            sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except Exception:
            pass


def get_sdo_home() -> Path:
    """Return persistent config/audit home directory (~/.smart-disk-organizer)."""
    env_home = os.environ.get("SDO_HOME")
    base = Path(env_home) if env_home else Path.home() / ".smart-disk-organizer"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_ledger_dir() -> Path:
    d = get_sdo_home() / "ledgers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_history_path() -> Path:
    return get_sdo_home() / "history.jsonl"


def append_history(event_type: str, summary: str, data: Optional[Dict[str, Any]] = None) -> None:
    """Append a structured audit record to history.jsonl."""
    entry = {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "event": event_type,
        "summary": summary,
        "data": data or {},
    }
    try:
        with get_history_path().open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_history(limit: int = 30) -> List[Dict[str, Any]]:
    path = get_history_path()
    if not path.exists():
        return []
    entries: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except Exception:
        return []
    return entries[-limit:] if limit > 0 else entries


def is_admin() -> bool:
    if sys.platform != "win32":
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def format_size(bytes_val: Optional[int | float]) -> str:
    if bytes_val is None or bytes_val < 0:
        return "N/A"
    gb = bytes_val / (1024 ** 3)
    mb = bytes_val / (1024 ** 2)
    kb = bytes_val / 1024
    if gb >= 1.0:
        return f"{gb:6.2f} GB"
    if mb >= 1.0:
        return f"{mb:6.1f} MB"
    if kb >= 1.0:
        return f"{kb:6.1f} KB"
    return f"{int(bytes_val):6d} B "


def render_bar(ratio: float, width: int = 20) -> str:
    """Render a compact Unicode progress/usage bar."""
    clamped = max(0.0, min(1.0, ratio))
    filled = int(round(clamped * width))
    return "█" * filled + "░" * (width - filled)


def run_cmd(cmd_list: List[str], timeout: Optional[int] = None) -> Tuple[str, str, int]:
    try:
        kwargs: Dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            cmd_list,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=timeout,
            **kwargs,
        )
        return proc.stdout.strip(), proc.stderr.strip(), proc.returncode
    except subprocess.TimeoutExpired:
        return "", "Command timed out", -2
    except Exception as e:
        return "", str(e), -1


def is_junction_or_reparse(entry_or_path: Any) -> bool:
    """Safely detect NTFS Junctions, symlinks, and other reparse points."""
    try:
        if hasattr(entry_or_path, "is_symlink"):
            if entry_or_path.is_symlink():
                return True
            st = entry_or_path.stat(follow_symlinks=False)
            attrs = getattr(st, "st_file_attributes", 0)
            return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
        p = str(entry_or_path)
        if os.path.islink(p):
            return True
        st = os.lstat(p)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    except Exception:
        return False


def is_offline_cloud_file(entry: Any) -> bool:
    """Avoid triggering OneDrive/iCloud placeholder downloads while scanning."""
    try:
        st = entry.stat(follow_symlinks=False)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(
            attrs
            & (
                FILE_ATTRIBUTE_OFFLINE
                | FILE_ATTRIBUTE_RECALL_ON_OPEN
                | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
            )
        )
    except Exception:
        return False


def get_dir_size(path: str | Path, max_depth: Optional[int] = None, current_depth: int = 0) -> int:
    total = 0
    p = str(path)
    if not os.path.exists(p):
        return 0
    if os.path.isfile(p):
        try:
            return os.path.getsize(p)
        except Exception:
            return 0
    if max_depth is not None and current_depth > max_depth:
        return 0
    try:
        with os.scandir(p) as it:
            for entry in it:
                try:
                    if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                        continue
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                    elif entry.is_dir(follow_symlinks=False):
                        total += get_dir_size(entry.path, max_depth, current_depth + 1)
                except Exception:
                    pass
    except Exception:
        pass
    return total


def get_fixed_drives() -> List[str]:
    drives: List[str] = []
    if sys.platform == "win32":
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            if bitmask & 1:
                root = f"{letter}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                    drives.append(letter)
            bitmask >>= 1
    return drives or ["C"]


def get_drive_space(drive: str = "C") -> Tuple[int, int, int]:
    """Return (total_bytes, used_bytes, free_bytes) for a drive."""
    letter = drive.strip().upper().replace(":", "").replace("\\", "")
    root = f"{letter}:\\" if sys.platform == "win32" else "/"
    try:
        import shutil

        usage = shutil.disk_usage(root)
        return usage.total, usage.used, usage.free
    except Exception:
        return 0, 0, 0


def get_drive_free_bytes(drive: str = "C") -> int:
    _, _, free_b = get_drive_space(drive)
    return free_b


def get_largest_non_system_drive() -> Optional[str]:
    candidates = []
    for d in get_fixed_drives():
        if d.upper() == "C":
            continue
        _, _, free_b = get_drive_space(d)
        candidates.append((free_b, d))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def has_denied_descendant(dir_path: str | Path) -> Tuple[bool, str]:
    """Prevent moving/deleting directories containing live VM/WSL virtual disks."""
    p = str(dir_path)
    if not os.path.exists(p):
        return False, ""
    try:
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if not is_junction_or_reparse(os.path.join(root, d))]
            for f in files:
                if os.path.splitext(f.lower())[1] in VHD_EXTENSIONS:
                    return True, os.path.join(root, f)
    except Exception:
        pass
    return False, ""


def has_nested_pnpm_junctions(dir_path: str | Path, max_dirs: int = 300) -> bool:
    """Detect directories containing nested .pnpm junction trees (unsafe to bulk-move)."""
    p = str(dir_path)
    visited = 0
    try:
        for root, dirs, _ in os.walk(p):
            visited += 1
            if visited > max_dirs:
                break
            if ".pnpm" in dirs:
                return True
    except Exception:
        pass
    return False


def create_junction(link_path: str | Path, target_path: str | Path) -> Tuple[bool, str]:
    if sys.platform != "win32":
        try:
            os.symlink(str(target_path), str(link_path), target_is_directory=True)
            return True, f"symlink created: {link_path} -> {target_path}"
        except Exception as e:
            return False, str(e)
    out, err, code = run_cmd(["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)])
    return code == 0, out or err


def remove_junction(link_path: str | Path) -> Tuple[bool, str]:
    """Safely remove an NTFS Junction without touching target contents."""
    p = str(link_path)
    if sys.platform != "win32":
        try:
            os.unlink(p)
            return True, "unlinked"
        except Exception as e:
            return False, str(e)
    out, err, code = run_cmd(["cmd", "/c", "rmdir", p])
    return code == 0, out or err


class DiskReconciliation:
    """Atomic before/after free-space reconciliation context manager."""

    def __init__(self, task_name: str, drive: str = "C", quiet: bool = False):
        self.task_name = task_name
        self.drive = drive.strip().upper().replace(":", "").replace("\\", "")
        self.quiet = quiet
        self.before_bytes = 0
        self.after_bytes = 0
        self.diff_bytes = 0
        self.elapsed_sec = 0.0
        self._start: Optional[datetime.datetime] = None

    def __enter__(self) -> "DiskReconciliation":
        self._start = datetime.datetime.now()
        self.before_bytes = get_drive_free_bytes(self.drive)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.after_bytes = get_drive_free_bytes(self.drive)
        self.diff_bytes = self.after_bytes - self.before_bytes
        self.elapsed_sec = (
            (datetime.datetime.now() - self._start).total_seconds() if self._start else 0.0
        )

        if not self.quiet:
            print("\n" + "=" * 70)
            print(f"[Reconciliation] {self.task_name} (Drive {self.drive}:)")
            print("=" * 70)
            print(f"  Before Free : {format_size(self.before_bytes)}")
            print(f"  After Free  : {format_size(self.after_bytes)}")
            if self.diff_bytes > 0:
                print(f"  Net Reclaimed: +{format_size(self.diff_bytes)}")
            elif self.diff_bytes == 0:
                print("  Net Reclaimed: 0 B (files may be in Recycle Bin or locked)")
            else:
                print(f"  Warning: Free space decreased by {format_size(abs(self.diff_bytes))}")
            print(f"  Elapsed     : {self.elapsed_sec:.2f}s")
            print("=" * 70 + "\n")

        append_history(
            "reconciliation",
            self.task_name,
            {
                "drive": self.drive,
                "before_bytes": self.before_bytes,
                "after_bytes": self.after_bytes,
                "diff_bytes": self.diff_bytes,
                "elapsed_sec": round(self.elapsed_sec, 2),
            },
        )
