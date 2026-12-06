"""Zero-dependency clean-environment EXE smoke test for CI releases.

Usage:
    python tools/ci_smoke_exe.py <path-to-turbo-zip> [--expected-version 2.3.2]

Unpacks the compiled portable ZIP into an isolated TemporaryDirectory, launches
SmartDiskOrganizer.exe with a stripped Windows PATH (no Python/uv/Everything on PATH),
and verifies startup, CSRF/Host/Origin security, core scan engines (including fallback),
safety guards, and graceful beacon shutdown.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _find_listening_port(pid: int) -> Optional[int]:
    """Find the TCP loopback port owned by ``pid`` using built-in netstat."""
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
        ).stdout
    except Exception:
        return None
    pid_str = str(pid)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[-1] == pid_str and "LISTENING" in parts[3].upper():
            local_addr = parts[1]
            if local_addr.startswith(("127.0.0.1:", "0.0.0.0:", "[::1]:")):
                try:
                    return int(local_addr.rsplit(":", 1)[1])
                except ValueError:
                    continue
    return None


def _http_call(
    base: str,
    method: str,
    path: str,
    body: Any = None,
    headers: Optional[Dict[str, str]] = None,
    raw_bytes: Optional[bytes] = None,
    timeout: int = 60,
) -> Tuple[Optional[int], str]:
    data = raw_bytes
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(base + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip_path", help="Path to SmartDiskOrganizer-*-turbo-win64.zip")
    ap.add_argument("--expected-version", default=None)
    args = ap.parse_args()

    zip_path = Path(args.zip_path).resolve()
    if not zip_path.is_file():
        print(f"[FAIL] ZIP not found: {zip_path}", file=sys.stderr)
        return 2

    expected_ver = args.expected_version
    if not expected_ver:
        m = re.search(r"-v?(\d+\.\d+\.\d+)-", zip_path.name)
        expected_ver = m.group(1) if m else "2.3.2"

    results: List[Tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name}" + (f"  ({detail})" if detail else ""))

    with tempfile.TemporaryDirectory(prefix="sdo-ci-smoke-", ignore_cleanup_errors=True) as tmp_str:
        tmp = Path(tmp_str)
        app_dir = tmp / "app"
        profile = tmp / "profile"
        local_app = profile / "AppData" / "Local"
        roaming_app = profile / "AppData" / "Roaming"
        temp_dir = local_app / "Temp"
        state_dir = profile / ".smart-disk-organizer"
        sandbox = tmp / "sandbox"

        for d in (
            app_dir,
            profile / "Downloads",
            profile / "Desktop",
            local_app,
            roaming_app,
            temp_dir,
            state_dir,
            sandbox,
        ):
            d.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(app_dir)

        exe = app_dir / "SmartDiskOrganizer.exe"
        check("exe extracted", exe.is_file(), str(exe.name))
        if not exe.is_file():
            return 1

        # Strip PATH down to bare Windows system dirs to simulate a clean PC without Python/uv/Everything.
        clean_env: Dict[str, str] = {}
        for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "OS", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"):
            if k in os.environ:
                clean_env[k] = os.environ[k]
        clean_env["PATH"] = r"C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem"
        clean_env["USERPROFILE"] = clean_env["HOME"] = str(profile)
        clean_env["LOCALAPPDATA"] = str(local_app)
        clean_env["APPDATA"] = str(roaming_app)
        clean_env["TEMP"] = clean_env["TMP"] = str(temp_dir)
        clean_env["SDO_HOME"] = str(state_dir)
        clean_env["SDO_NO_BROWSER"] = "1"

        proc = subprocess.Popen([str(exe)], cwd=str(app_dir), env=clean_env)
        try:
            port: Optional[int] = None
            base = ""
            deadline = time.time() + 45
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                p = _find_listening_port(proc.pid)
                if p:
                    st, _ = _http_call(f"http://127.0.0.1:{p}", "GET", "/api/ping", timeout=5)
                    if st == 200:
                        port = p
                        base = f"http://127.0.0.1:{p}"
                        break
                time.sleep(0.4)

            check("clean-PATH boot & /api/ping", port is not None, f"port={port}")
            if port is None:
                return 1

            st_root, html = _http_call(base, "GET", "/", timeout=10)
            m_tok = re.search(r'<meta\s+name="sdo-token"\s+content="([^"]+)"', html)
            token = m_tok.group(1) if m_tok else ""
            check("session CSRF token injected", st_root == 200 and len(token) >= 32, f"len={len(token)}")
            if not token:
                return 1

            auth_hdr = {"X-SDO-Token": token}

            st_info, raw_info = _http_call(base, "GET", "/api/info", timeout=15)
            info = json.loads(raw_info) if st_info == 200 else {}
            check("/api/info version match", st_info == 200 and info.get("version") == expected_ver, f"got={info.get('version')}")

            # Security checks (all 4 must return 403)
            clean_body = {"execute": False, "playwright": False, "edge": False, "include_ai_models": False}
            st_no_tok, _ = _http_call(base, "POST", "/api/clean", body=clean_body, timeout=15)
            check("security: reject missing token", st_no_tok == 403, f"HTTP {st_no_tok}")

            st_bad_tok, _ = _http_call(base, "POST", "/api/clean", body=clean_body, headers={"X-SDO-Token": "bad"}, timeout=15)
            check("security: reject invalid token", st_bad_tok == 403, f"HTTP {st_bad_tok}")

            st_origin, _ = _http_call(
                base, "POST", "/api/clean", body=clean_body,
                headers={"X-SDO-Token": token, "Origin": "https://evil.example"}, timeout=15,
            )
            check("security: reject forged Origin", st_origin == 403, f"HTTP {st_origin}")

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                conn.putrequest("GET", "/api/info", skip_host=True)
                conn.putheader("Host", "evil.example")
                conn.endheaders()
                st_host = conn.getresponse().status
            finally:
                conn.close()
            check("security: reject forged Host", st_host == 403, f"HTTP {st_host}")

            # Functional: Czkawka dedupe
            dedupe_dir = sandbox / "dedupe"
            dedupe_dir.mkdir(parents=True, exist_ok=True)
            (dedupe_dir / "a.bin").write_bytes(b"Z" * 16384)
            (dedupe_dir / "b.bin").write_bytes(b"Z" * 16384)
            st_dd, raw_dd = _http_call(
                base, "POST", "/api/dedupe", body={"path": str(dedupe_dir), "min_size_mb": 0}, headers=auth_hdr, timeout=120,
            )
            dd = json.loads(raw_dd) if st_dd == 200 else {}
            check(
                "dedupe uses bundled czkawka",
                st_dd == 200 and dd.get("engine") == "czkawka" and dd.get("group_count", 0) >= 1,
                f"engine={dd.get('engine')}, groups={dd.get('group_count')}",
            )

            # Functional: installers default Downloads/Desktop scan
            probe_exe = profile / "Downloads" / "setup_probe.exe"
            probe_exe.write_bytes(b"MZ" + b"\x00" * (2 * 1024 * 1024))
            st_in, raw_in = _http_call(
                base, "POST", "/api/installers", body={"min_size_mb": 1, "execute": False}, headers=auth_hdr, timeout=60,
            )
            inst = json.loads(raw_in) if st_in == 200 else {}
            paths_out = inst.get("paths") or []
            check(
                "installers default Downloads/Desktop scan",
                st_in == 200 and inst.get("count", 0) >= 1 and len(paths_out) >= 2,
                f"count={inst.get('count')}, paths={len(paths_out)}",
            )

            # Functional: radar (Everything C: when installed locally; parallel_scandir fallback on clean CI)
            _, raw_eng = _http_call(base, "GET", "/api/engines", timeout=15)
            eng_info = json.loads(raw_eng) if raw_eng.strip().startswith("{") else {}
            has_everything = bool((eng_info.get("everything") or {}).get("available"))
            if has_everything:
                st_rd, raw_rd = _http_call(
                    base, "POST", "/api/radar", body={"drives": "C:", "min_size_mb": 100, "top_n": 10}, headers=auth_hdr, timeout=60,
                )
                rd = json.loads(raw_rd) if st_rd == 200 else {}
                check(
                    "radar scan (Everything MFT)",
                    st_rd == 200 and rd.get("count", 0) >= 1,
                    f"engine={rd.get('engine')}, count={rd.get('count')}",
                )
            else:
                radar_dir = sandbox / "radar"
                radar_dir.mkdir(parents=True, exist_ok=True)
                (radar_dir / "big.bin").write_bytes(b"R" * (2 * 1024 * 1024))
                st_rd, raw_rd = _http_call(
                    base, "POST", "/api/radar", body={"drives": str(radar_dir), "min_size_mb": 1, "top_n": 10}, headers=auth_hdr, timeout=60,
                )
                rd = json.loads(raw_rd) if st_rd == 200 else {}
                check(
                    "radar scan (parallel_scandir fallback)",
                    st_rd == 200 and rd.get("engine") == "parallel_scandir" and rd.get("count", 0) >= 1,
                    f"engine={rd.get('engine')}, count={rd.get('count')}",
                )

            # Functional: treemap HTML report generation
            st_tm, raw_tm = _http_call(
                base, "POST", "/api/treemap", body={"path": str(sandbox), "open_browser": False}, headers=auth_hdr, timeout=60,
            )
            tm = json.loads(raw_tm) if st_tm == 200 else {}
            out_path = tm.get("output_path") or ""
            check("treemap HTML generation", st_tm == 200 and tm.get("ok") is True and Path(out_path).is_file(), out_path)

            # Safety guard: refuse C:\ recycle
            st_rc, raw_rc = _http_call(
                base, "POST", "/api/recycle", body={"path": "C:\\"}, headers=auth_hdr, timeout=30,
            )
            rc = json.loads(raw_rc) if st_rc == 200 else {}
            check("safety guard refuses C:\\ recycle", st_rc == 200 and rc.get("ok") is False, str(rc.get("error", ""))[:80])

            # Graceful shutdown via sendBeacon query token
            tok_q = urllib.parse.quote(token)
            st_sd, raw_sd = _http_call(base, "POST", f"/api/shutdown?token={tok_q}", raw_bytes=b"", timeout=15)
            exited = False
            exit_code: Optional[int] = None
            sd_deadline = time.time() + 15
            while time.time() < sd_deadline:
                if proc.poll() is not None:
                    exited = True
                    exit_code = proc.returncode
                    break
                time.sleep(0.25)
            check(
                "graceful beacon shutdown (exit code 0)",
                st_sd == 200 and '"ok": true' in raw_sd.lower() and exited and exit_code == 0,
                f"HTTP {st_sd}, exited={exited}, code={exit_code}",
            )
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()

    failed = [r for r in results if not r[1]]
    print(f"\nSUMMARY: {len(results) - len(failed)}/{len(results)} PASS, {len(failed)} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
