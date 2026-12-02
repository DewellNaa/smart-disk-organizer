"""Safe Windows Recycle Bin deletion using native Win32 SHFileOperationW."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import datetime
import os
import sys
from pathlib import Path
from typing import Dict, Any

from .safety import guard_target
from .system import append_history, format_size, get_dir_size, has_denied_descendant, run_cmd

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.wintypes.HWND),
        ("wFunc", ctypes.wintypes.UINT),
        ("pFrom", ctypes.wintypes.LPCWSTR),
        ("pTo", ctypes.wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", ctypes.wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.wintypes.LPCWSTR),
    ]


def _win32_send_to_recycle_bin(path: str) -> tuple[bool, str]:
    """Send a file or folder to the Windows Recycle Bin natively via Shell32."""
    try:
        op = _SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        # Double-null terminated string required by SHFileOperationW
        op.pFrom = os.path.abspath(path) + "\0\0"
        op.pTo = None
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if res == 0 and not op.fAnyOperationsAborted:
            return True, "Sent to Recycle Bin (SHFileOperationW)"
        return False, f"SHFileOperationW returned code {res}"
    except Exception as exc:
        return False, str(exc)


def _powershell_recycle_fallback(path: str, is_dir: bool) -> tuple[bool, str]:
    ps_type = "DeleteDirectory" if is_dir else "DeleteFile"
    escaped = path.replace("'", "''")
    ps_cmd = (
        "Add-Type -AssemblyName Microsoft.VisualBasic; "
        f"[Microsoft.VisualBasic.FileIO.FileSystem]::{ps_type}('{escaped}', 'OnlyErrorDialogs', 'SendToRecycleBin')"
    )
    _, err, code = run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd])
    if code == 0:
        return True, "Sent to Recycle Bin (VB FileIO fallback)"
    return False, err or f"PowerShell exited with {code}"


def safe_recycle(
    target_path: str | Path,
    reason: str = "User requested cleanup",
    write_memo: bool = True,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Safely send a file or directory to Windows Recycle Bin with VHDX guard and audit log."""
    abs_path = os.path.abspath(str(target_path))
    if not os.path.exists(abs_path):
        return {"ok": False, "path": abs_path, "error": "Target does not exist"}

    allowed, reason = guard_target(abs_path, action="recycle")
    if not allowed:
        return {"ok": False, "path": abs_path, "error": reason}

    is_dir = os.path.isdir(abs_path)
    if is_dir:
        has_vhd, vhd_path = has_denied_descendant(abs_path)
        if has_vhd:
            return {
                "ok": False,
                "path": abs_path,
                "error": f"Blocked: contains virtual disk image ({vhd_path})",
            }

    size_bytes = get_dir_size(abs_path) if is_dir else os.path.getsize(abs_path)
    result: Dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "path": abs_path,
        "is_dir": is_dir,
        "size_bytes": size_bytes,
        "size_str": format_size(size_bytes),
        "reason": reason,
    }

    if dry_run:
        result["message"] = f"[DRY-RUN] Would recycle {abs_path} ({format_size(size_bytes)})"
        return result

    if sys.platform == "win32":
        ok, msg = _win32_send_to_recycle_bin(abs_path)
        if not ok:
            # Never fall back to interactive VisualBasic 'OnlyErrorDialogs' UI,
            # which pops up blocking Windows "File In Use" modals on locked temp files.
            msg = f"已自动跳过（文件正被其他程序占用或无权限）: {msg}"
    else:
        return {"ok": False, "path": abs_path, "error": "Native Recycle Bin requires Windows"}

    if not ok:
        result["ok"] = False
        result["error"] = msg
        return result

    if write_memo:
        parent_dir = os.path.dirname(abs_path)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        memo_path = os.path.join(parent_dir, f"_recycle_memo_{ts}.txt")
        try:
            with open(memo_path, "w", encoding="utf-8") as f:
                f.write("=== Safe Recycle Recovery Memo ===\n")
                f.write(f"Time   : {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"Target : {abs_path}\n")
                f.write(f"Type   : {'Directory' if is_dir else 'File'}\n")
                f.write(f"Size   : {format_size(size_bytes)}\n")
                f.write(f"Reason : {reason}\n\n")
                f.write("How to restore:\n")
                f.write("1. Open Windows Recycle Bin on Desktop.\n")
                f.write(f"2. Locate '{os.path.basename(abs_path)}' -> Right-click -> Restore.\n")
            result["memo_path"] = memo_path
        except Exception:
            pass

    append_history(
        "recycle",
        f"Recycled {os.path.basename(abs_path)} ({format_size(size_bytes)})",
        {"path": abs_path, "size_bytes": size_bytes, "reason": reason},
    )
    result["message"] = msg
    return result
