"""Safety-guard and audit-contract tests (v2.3 hardening)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from sdo.cli import main as cli_main  # noqa: E402
from sdo.config import add_to_whitelist, remove_from_whitelist  # noqa: E402
from sdo.core.recycler import safe_recycle  # noqa: E402
from sdo.core.safety import guard_target, is_filesystem_root  # noqa: E402
from sdo.core.system import append_history, read_history  # noqa: E402


class TestSafetyGuards(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._old_home = os.environ.get("SDO_HOME")
        os.environ["SDO_HOME"] = str(self.tmp / "sdo_home")
        self.home = Path(os.environ["SDO_HOME"])

    def tearDown(self) -> None:
        if self._old_home is None:
            os.environ.pop("SDO_HOME", None)
        else:
            os.environ["SDO_HOME"] = self._old_home
        self._tmp.cleanup()

    def test_filesystem_root_never_allowed(self) -> None:
        root = os.path.abspath(os.sep)
        self.assertTrue(is_filesystem_root(root))
        allowed, reason = guard_target(root)
        self.assertFalse(allowed)
        self.assertIn("root", reason.lower())
        # safe_recycle itself must refuse the root, even in dry-run.
        res = safe_recycle(root, dry_run=True)
        self.assertFalse(res["ok"])
        self.assertIn("root", res["error"].lower())

    def test_sdo_home_is_protected(self) -> None:
        allowed, reason = guard_target(self.home)
        self.assertFalse(allowed)
        self.assertIn("home", reason.lower())
        ledger = self.home / "ledgers"
        self.assertFalse(guard_target(ledger)[0])

    def test_whitelisted_path_is_blocked(self) -> None:
        keep = self.tmp / "keep"
        keep.mkdir()
        add_to_whitelist(str(keep))
        try:
            allowed, reason = guard_target(keep / "file.txt")
            self.assertFalse(allowed)
            self.assertIn("whitelisted", reason.lower())
            res = safe_recycle(keep / "file.txt", dry_run=True)
            self.assertFalse(res["ok"])
        finally:
            remove_from_whitelist(str(keep))

    def test_protected_system_directory_name(self) -> None:
        windows = self.tmp / "Windows"
        windows.mkdir()
        allowed, reason = guard_target(windows)
        self.assertFalse(allowed)
        self.assertIn("protected", reason.lower())

    def test_reparse_point_target_is_blocked(self) -> None:
        link = self.tmp / "a_junction"
        with patch("sdo.core.safety.is_junction_or_reparse", return_value=True):
            allowed, reason = guard_target(link)
        self.assertFalse(allowed)
        self.assertIn("junction", reason.lower())

    def test_normal_temp_directory_is_allowed(self) -> None:
        target = self.tmp / "project" / "node_modules"
        target.mkdir(parents=True)
        allowed, reason = guard_target(target)
        self.assertTrue(allowed, reason)

    def test_safe_recycle_dry_run_does_not_delete(self) -> None:
        target = self.tmp / "dummy.bin"
        target.write_bytes(b"data")
        res = safe_recycle(target, dry_run=True, write_memo=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["dry_run"])
        self.assertTrue(target.exists())
        self.assertEqual(res["size_bytes"], 4)

    def test_safe_recycle_refuses_before_size_scan(self) -> None:
        target = self.tmp / "anything"
        target.write_text("x", encoding="utf-8")
        with patch("sdo.core.recycler.guard_target", return_value=(False, "Blocked: test")):
            res = safe_recycle(target, dry_run=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "Blocked: test")
        self.assertTrue(target.exists())


class TestAuditContract(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_home = os.environ.get("SDO_HOME")
        os.environ["SDO_HOME"] = str(Path(self._tmp.name) / "sdo_home")

    def tearDown(self) -> None:
        if self._old_home is None:
            os.environ.pop("SDO_HOME", None)
        else:
            os.environ["SDO_HOME"] = self._old_home
        self._tmp.cleanup()

    def test_history_entries_are_json_and_bounded(self) -> None:
        for i in range(5):
            append_history("evt", f"event-{i}", {"n": i})
        entries = read_history(limit=2)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[-1]["summary"], "event-4")
        self.assertEqual(entries[-1]["data"]["n"], 4)
        self.assertTrue(all("timestamp" in e for e in entries))

    def test_json_cli_commands_emit_valid_json(self) -> None:
        from io import StringIO

        for argv in (["whitelist", "list", "--json"], ["history", "--json"], ["diagnose", "--json"]):
            buf = StringIO()
            with patch("sys.stdout", buf):
                rc = cli_main(argv)
            self.assertEqual(rc, 0, argv)
            text = buf.getvalue()
            self.assertTrue(text.strip(), argv)
            # CLI emits pretty-printed JSON (indent=2), possibly with a trailing
            # newline. Parse it as a whole document.
            json.loads(text)


class TestGuiCsrfGuards(unittest.TestCase):
    def setUp(self) -> None:
        import threading
        from http.server import ThreadingHTTPServer
        from sdo.gui import _AppState, _make_handler

        self.state = _AppState(auto_shutdown=False)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.port = self.server.server_address[1]
        self.state.port = self.port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None, host: str | None = None):
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest(method, path, skip_host=host is not None)
            if host is not None:
                conn.putheader("Host", host)
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def test_index_injects_session_token(self) -> None:
        status, html = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(f'<meta name="sdo-token" content="{self.state.session_token}" />', html)
        self.assertNotIn("__SDO_SESSION_TOKEN__", html)

    def test_rejects_forged_host_header(self) -> None:
        status, _ = self._req("GET", "/api/info", host="evil.example")
        self.assertEqual(status, 403)

    def test_post_requires_valid_token_and_origin(self) -> None:
        payload = b'{"action":"list"}'
        base_hdr = {"Content-Type": "application/json"}

        st_missing, _ = self._req("POST", "/api/whitelist", payload, base_hdr)
        self.assertEqual(st_missing, 403)

        st_wrong, _ = self._req("POST", "/api/whitelist", payload, {**base_hdr, "X-SDO-Token": "wrong"})
        self.assertEqual(st_wrong, 403)

        st_origin, _ = self._req(
            "POST", "/api/whitelist", payload,
            {**base_hdr, "X-SDO-Token": self.state.session_token, "Origin": "https://evil.example"},
        )
        self.assertEqual(st_origin, 403)

        st_ok, _ = self._req(
            "POST", "/api/whitelist", payload,
            {**base_hdr, "X-SDO-Token": self.state.session_token, "Origin": f"http://127.0.0.1:{self.port}"},
        )
        self.assertEqual(st_ok, 200)

    def test_shutdown_accepts_query_token_for_beacon(self) -> None:
        st, raw = self._req("POST", f"/api/shutdown?token={self.state.session_token}", b"")
        self.assertEqual(st, 200)
        self.assertIn('"ok": true', raw)


if __name__ == "__main__":
    unittest.main()
