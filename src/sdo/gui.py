"""Embedded Web GUI & Desktop App Launcher for Smart Disk Organizer (sdo).

Zero external dependencies: uses Python stdlib ThreadingHTTPServer + Microsoft Edge/Chrome
standalone `--app` window mode (with automatic browser fallback).
"""

from __future__ import annotations

import ctypes
import datetime
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .config import add_to_whitelist, load_whitelist, remove_from_whitelist
from .core.cleaner import clean_dev_caches, clean_edge_versions, clean_playwright
from .core.compress import compress_folder, set_compactos
from .core.dedupe import find_duplicates
from .core.diagnose import diagnose
from .core.organizer import rollback_ledger
from .core.purge import purge_artifacts
from .core.radar import scan_installers, scan_radar
from .core.recycler import safe_recycle
from .core.relocate import relocate_directory, scan_appdata
from .core.system import (
    SYSTEM_EXCLUDED_DIRS,
    format_size,
    get_dir_size,
    get_drive_space,
    get_fixed_drives,
    is_junction_or_reparse,
    read_history,
)
from .core.treemap import generate_treemap_html
from .core.updater import check_latest_release


def _is_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _load_ui_html() -> bytes:
    candidates: List[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(getattr(sys, "_MEIPASS")) / "sdo" / "gui_ui.html")
        candidates.append(Path(getattr(sys, "_MEIPASS")) / "gui_ui.html")
    candidates.append(Path(__file__).resolve().with_name("gui_ui.html"))
    for p in candidates:
        if p.exists():
            return p.read_bytes()
    raise FileNotFoundError("gui_ui.html not found in package or PyInstaller bundle.")


def _quick_paths() -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    for d in get_fixed_drives():
        items.append({"label": f"{d} 盘", "path": f"{d}:\\"})
    home = Path.home()
    for label, sub in [("桌面", "Desktop"), ("下载", "Downloads"), ("用户目录", "")]:
        p = home / sub if sub else home
        if p.exists():
            items.append({"label": label, "path": str(p)})
    return items


def _scan_dir_children_fast(dir_path: str, top_n: int = 10, depth: int = 2) -> List[Dict[str, Any]]:
    """Fast multi-threaded top-level directory sizer for interactive Sunburst UI."""
    from concurrent.futures import ThreadPoolExecutor

    entries: List[tuple[str, str, bool]] = []
    try:
        with os.scandir(dir_path) as it:
            for e in it:
                try:
                    if is_junction_or_reparse(e):
                        continue
                    low = e.name.lower()
                    if low in SYSTEM_EXCLUDED_DIRS or low.startswith("$"):
                        continue
                    is_d = e.is_dir(follow_symlinks=False)
                    entries.append((e.name, e.path, is_d))
                except OSError:
                    continue
    except OSError:
        return []

    def _measure(item: tuple[str, str, bool]) -> Optional[Dict[str, Any]]:
        name, path, is_d = item
        try:
            sz = get_dir_size(path, max_depth=depth) if is_d else os.path.getsize(path)
            if sz <= 0:
                return None
            return {
                "name": name,
                "path": path,
                "is_dir": is_d,
                "size_bytes": sz,
                "size_str": format_size(sz),
            }
        except OSError:
            return None

    rows: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(12, max(2, len(entries)))) as pool:
        for res in pool.map(_measure, entries):
            if res:
                rows.append(res)

    rows.sort(key=lambda x: x["size_bytes"], reverse=True)
    return rows[:top_n]


def _build_sunburst_data(target_path: str = "") -> Dict[str, Any]:
    """Return 2-ring hierarchical storage data for the DaisyDisk-style interactive Sunburst."""
    target = (target_path or "").strip()
    if not target:
        drives_out: List[Dict[str, Any]] = []
        total_used = 0
        total_cap = 0
        for d in get_fixed_drives():
            root = f"{d}:\\"
            tot, used, free = get_drive_space(d)
            if tot <= 0:
                continue
            total_used += used
            total_cap += tot
            kids = _scan_dir_children_fast(root, top_n=7, depth=2)
            drives_out.append(
                {
                    "name": f"{d}:",
                    "path": root,
                    "is_dir": True,
                    "size_bytes": used,
                    "size_str": format_size(used),
                    "total_bytes": tot,
                    "free_bytes": free,
                    "used_pct": round((used / tot) * 100, 1),
                    "children": kids,
                }
            )
        return {
            "ok": True,
            "name": "本地计算机",
            "path": "",
            "parent": None,
            "size_bytes": total_used,
            "size_str": format_size(total_used),
            "total_bytes": total_cap,
            "children": drives_out,
        }

    if not os.path.exists(target):
        return {"ok": False, "error": f"路径不存在: {target}"}

    norm = os.path.abspath(target)
    parent: Optional[str] = os.path.dirname(norm.rstrip("\\/"))
    if not parent or parent == norm or len(norm) <= 3:
        parent = ""  # zoom back to "This PC"

    kids = _scan_dir_children_fast(norm, top_n=12, depth=2)
    # Populate 2nd ring (top 4 grandchildren for top 5 folders)
    for k in kids[:5]:
        if k["is_dir"]:
            k["children"] = _scan_dir_children_fast(k["path"], top_n=4, depth=1)

    total_sz = sum(k["size_bytes"] for k in kids)
    return {
        "ok": True,
        "name": os.path.basename(norm.rstrip("\\/")) or norm,
        "path": norm,
        "parent": parent,
        "size_bytes": total_sz,
        "size_str": format_size(total_sz),
        "children": kids,
    }


def _list_ledgers() -> List[Dict[str, str]]:
    ledger_dir = Path.home() / ".smart-disk-organizer" / "ledgers"
    if not ledger_dir.exists():
        return []
    rows: List[Dict[str, str]] = []
    for p in sorted(ledger_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
        mtime = datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        rows.append({"name": p.name, "path": str(p), "mtime": mtime})
    return rows


def _reveal_in_explorer(path_str: str) -> Dict[str, Any]:
    target = Path(path_str)
    if not target.exists():
        return {"ok": False, "error": f"路径不存在: {path_str}"}
    if os.name == "nt":
        if target.is_dir():
            subprocess.Popen(["explorer.exe", str(target)])
        else:
            subprocess.Popen(["explorer.exe", "/select,", str(target)])
    return {"ok": True}


def _find_app_browser() -> Optional[str]:
    if os.name != "nt":
        return None
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return shutil.which("chrome") or shutil.which("msedge")


def _launch_desktop_window(url: str) -> None:
    browser = _find_app_browser()
    if browser:
        param_str = f"--app={url} --window-size=1220,820"
        try:
            if os.name == "nt":
                rc = ctypes.windll.shell32.ShellExecuteW(None, "open", browser, param_str, None, 1)
                if rc > 32:
                    return
            subprocess.Popen([browser, f"--app={url}", "--window-size=1220,820"], close_fds=True)
            return
        except Exception:
            pass
    webbrowser.open(url)


class _AppState:
    def __init__(self, auto_shutdown: bool = True) -> None:
        self.session_token: str = secrets.token_urlsafe(32)
        self.ui_html: bytes = _load_ui_html().replace(
            b"__SDO_SESSION_TOKEN__", self.session_token.encode("ascii")
        )
        self.auto_shutdown = auto_shutdown
        self.seen_client = False
        self.last_ping = time.monotonic()
        self.shutdown_requested_at: Optional[float] = None
        self.active_requests = 0
        self._lock = threading.Lock()
        self.server: Optional[ThreadingHTTPServer] = None
        self.port: int = 0

    def begin_request(self) -> None:
        with self._lock:
            self.active_requests += 1
            self.last_ping = time.monotonic()

    def end_request(self) -> None:
        with self._lock:
            self.active_requests = max(0, self.active_requests - 1)
            self.last_ping = time.monotonic()

    def touch(self) -> None:
        with self._lock:
            self.seen_client = True
            self.last_ping = time.monotonic()
            self.shutdown_requested_at = None

    def request_shutdown(self) -> None:
        if self.auto_shutdown:
            with self._lock:
                self.shutdown_requested_at = time.monotonic()


def _make_handler(state: _AppState):
    class SdoGuiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return  # Keep stdout/stderr completely quiet for --noconsole EXE

        def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _drain_body(self, limit: int = 65536) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if 0 < length <= limit:
                    self.rfile.read(length)
            except Exception:
                pass

        def _is_allowed_host(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            if not host:
                return True
            if host.startswith("["):
                hostname, _, rest = host[1:].partition("]")
                port = rest[1:] if rest.startswith(":") else ""
            else:
                hostname, _, port = host.partition(":")
            if hostname not in {"127.0.0.1", "localhost", "::1"}:
                return False
            if state.port > 0 and port and port != str(state.port):
                return False
            return True

        def _check_post_auth(self, parsed: urllib.parse.ParseResult) -> Optional[str]:
            origin = (self.headers.get("Origin") or "").strip()
            if origin:
                p = urllib.parse.urlparse(origin)
                if (p.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}:
                    return "Cross-origin request blocked"
                if state.port > 0 and p.port != state.port:
                    return "Cross-origin request blocked"
            provided = (self.headers.get("X-SDO-Token") or "").strip()
            if not provided:
                provided = urllib.parse.parse_qs(parsed.query).get("token", [""])[0].strip()
            if not provided or not hmac.compare_digest(provided, state.session_token):
                return "Invalid or missing session token"
            return None

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if not self._is_allowed_host():
                self._send_json({"error": "Forbidden host"}, status=HTTPStatus.FORBIDDEN)
                return
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            state.begin_request()
            try:
                if path in ("/", "/index.html"):
                    state.last_ping = time.monotonic()
                    state.shutdown_requested_at = None
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(state.ui_html)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(state.ui_html)
                    return

                if path == "/api/ping":
                    state.touch()
                    self._send_json({"ok": True})
                    return

                if path == "/api/info":
                    state.last_ping = time.monotonic()
                    self._send_json(
                        {
                            "version": __version__,
                            "is_admin": _is_admin(),
                            "quick_paths": _quick_paths(),
                        }
                    )
                    return

                if path == "/api/check-update":
                    self._send_json(check_latest_release(__version__))
                    return

                if path == "/api/sunburst":
                    target = qs.get("path", [""])[0]
                    self._send_json(_build_sunburst_data(target))
                    return

                if path == "/api/diagnose":
                    full = qs.get("full", ["0"])[0] == "1"
                    self._send_json(diagnose(full=full))
                    return

                if path == "/api/appdata":
                    min_mb = float(qs.get("min_size_mb", ["300"])[0])
                    self._send_json(scan_appdata(min_size_mb=min_mb))
                    return

                if path == "/api/whitelist":
                    self._send_json(load_whitelist())
                    return

                if path == "/api/ledgers":
                    self._send_json(_list_ledgers())
                    return

                if path == "/api/history":
                    self._send_json(read_history(limit=50))
                    return

                if path == "/api/engines":
                    from .core.external_engines import engines_status
                    self._send_json(engines_status())
                    return

                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            finally:
                state.end_request()

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if not self._is_allowed_host():
                self._drain_body()
                self._send_json({"error": "Forbidden host"}, status=HTTPStatus.FORBIDDEN)
                return
            auth_err = self._check_post_auth(parsed)
            if auth_err:
                self._drain_body()
                self._send_json({"error": auth_err}, status=HTTPStatus.FORBIDDEN)
                return
            path = parsed.path
            state.begin_request()
            try:
                if path == "/api/shutdown":
                    state.request_shutdown()
                    self._send_json({"ok": True})
                    return

                body = self._read_json()

                if path == "/api/reveal":
                    self._send_json(_reveal_in_explorer(body.get("path", "")))
                    return

                if path == "/api/recycle":
                    p = body.get("path", "")
                    res = safe_recycle(p, reason="GUI user requested cleanup", write_memo=True, dry_run=False)
                    self._send_json(res)
                    return

                if path == "/api/compactos":
                    res = set_compactos(bool(body.get("enable", True)))
                    self._send_json(res)
                    return

                if path == "/api/clean":
                    execute = bool(body.get("execute", False))
                    res: Dict[str, Any] = {
                        "dev_caches": clean_dev_caches(
                            dry_run=not execute,
                            include_ai_models=bool(body.get("include_ai_models", False)),
                        )
                    }
                    if body.get("playwright", False):
                        res["playwright"] = clean_playwright(dry_run=not execute)
                    if body.get("edge", False):
                        res["edge"] = clean_edge_versions(dry_run=not execute)
                    self._send_json(res)
                    return

                if path == "/api/installers":
                    raw_paths = body.get("paths") or ([body["path"]] if body.get("path") else None)
                    if isinstance(raw_paths, str):
                        raw_paths = [raw_paths]
                    res = scan_installers(
                        paths=raw_paths,
                        min_size_mb=float(body.get("min_size_mb", 5.0)),
                        execute=bool(body.get("execute", False)),
                    )
                    self._send_json(res)
                    return

                if path == "/api/radar":
                    drives_raw = str(body.get("drives", "") or "").strip()
                    drvs = [x.strip() for x in re.split(r"[,;\s]+", drives_raw) if x.strip()] if drives_raw else None
                    res = scan_radar(
                        drives=drvs,
                        min_size_mb=float(body.get("min_size_mb", 300.0)),
                        top_n=int(body.get("top_n", 40)),
                    )
                    self._send_json(res)
                    return

                if path == "/api/treemap":
                    res = generate_treemap_html(
                        str(body.get("path", "")),
                        open_browser=bool(body.get("open_browser", True)),
                    )
                    self._send_json(res)
                    return

                if path == "/api/purge":
                    res = purge_artifacts(
                        str(body.get("path", "")),
                        min_days=int(body.get("days", 30)),
                        min_size_mb=float(body.get("min_size_mb", 20.0)),
                        execute=bool(body.get("execute", False)),
                    )
                    self._send_json(res)
                    return

                if path == "/api/dedupe":
                    res = find_duplicates(
                        str(body.get("path", "")),
                        min_size_mb=float(body.get("min_size_mb", 10.0)),
                        max_groups=50,
                    )
                    self._send_json(res)
                    return

                if path == "/api/relocate":
                    res = relocate_directory(
                        str(body.get("path", "")),
                        dry_run=not bool(body.get("execute", False)),
                    )
                    self._send_json(res)
                    return

                if path == "/api/compress":
                    res = compress_folder(
                        str(body.get("path", "")),
                        algorithm=str(body.get("algo", "lzx")),
                        execute=bool(body.get("execute", False)),
                    )
                    self._send_json(res)
                    return

                if path == "/api/whitelist":
                    action = body.get("action", "list")
                    target = str(body.get("path", "")).strip()
                    if action == "add" and target:
                        wl = add_to_whitelist(target)
                    elif action == "remove" and target:
                        wl = remove_from_whitelist(target)
                    else:
                        wl = load_whitelist()
                    self._send_json(wl)
                    return

                if path == "/api/rollback":
                    res = rollback_ledger(str(body.get("ledger", "")))
                    self._send_json(res)
                    return

                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            finally:
                state.end_request()

    return SdoGuiHandler


def _watchdog_loop(state: _AppState) -> None:
    while state.server is not None:
        time.sleep(0.8)
        now = time.monotonic()
        if state.active_requests > 0:
            continue
        if state.shutdown_requested_at is not None and (now - state.shutdown_requested_at) >= 2.5:
            state.server.shutdown()
            return
        if state.auto_shutdown and state.seen_client and (now - state.last_ping) >= 600.0:
            state.server.shutdown()
            return


def launch_gui(port: int = 0, open_window: bool = True, auto_shutdown: bool = True) -> int:
    """Start the local SDO GUI server and open it in a standalone desktop app window."""
    state = _AppState(auto_shutdown=auto_shutdown)
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(state))
    state.server = server
    actual_port = server.server_address[1]
    state.port = actual_port
    url = f"http://127.0.0.1:{actual_port}/"

    if open_window and os.environ.get("SDO_NO_BROWSER") != "1":
        threading.Timer(0.25, lambda: _launch_desktop_window(url)).start()

    if auto_shutdown:
        t = threading.Thread(target=_watchdog_loop, args=(state,), daemon=True)
        t.start()

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main() -> int:
    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
