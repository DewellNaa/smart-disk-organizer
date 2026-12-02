"""Unit tests for v2.3.0 upgrades: fast_scan, updater, and GUI check-update endpoint."""

from __future__ import annotations

import io
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from sdo import __version__
from sdo.core.fast_scan import scan_large_files_parallel
from sdo.core.updater import check_latest_release, parse_version
from sdo.gui import _AppState, _make_handler


def test_parse_version_and_update_checker():
    assert parse_version("v2.3.0") == (2, 3, 0)
    assert parse_version("2.4") == (2, 4, 0)
    assert parse_version("2.10.1") > parse_version("2.3.0")

    fake_payload = json.dumps(
        {
            "tag_name": "v2.4.0",
            "html_url": "https://github.com/DewellNaa/smart-disk-organizer/releases/tag/v2.4.0",
            "body": "Faster MFT scanner",
        }
    ).encode("utf-8")

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with patch("urllib.request.urlopen", return_value=_FakeResp(fake_payload)):
        res = check_latest_release("2.3.0")
        assert res["ok"] is True
        assert res["has_update"] is True
        assert res["latest"] == "2.4.0"

    with patch("urllib.request.urlopen", side_effect=OSError("offline")):
        res_off = check_latest_release("2.3.0")
        assert res_off["ok"] is False
        assert "offline" in res_off["error"]


def test_parallel_large_file_scanner(tmp_path):
    sub = tmp_path / "nested"
    sub.mkdir()
    big = sub / "movie.mp4"
    big.write_bytes(b"x" * (2 * 1024 * 1024))  # 2 MB
    small = tmp_path / "note.txt"
    small.write_bytes(b"hello")

    res = scan_large_files_parallel([str(tmp_path)], min_size_mb=1.0, top_n=10)
    assert res["engine"] == "parallel_scandir"
    assert res["count"] == 1
    assert res["items"][0]["path"] == str(big)
    assert res["items"][0]["size_bytes"] == 2 * 1024 * 1024


def test_gui_check_update_and_info_endpoints():
    state = _AppState(auto_shutdown=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        info = json.loads(urllib.request.urlopen(base + "/api/info").read().decode("utf-8"))
        assert info["version"] == __version__

        with patch(
            "sdo.gui.check_latest_release",
            return_value={"ok": True, "current": "2.3.0", "latest": "2.3.0", "has_update": False},
        ):
            upd = json.loads(urllib.request.urlopen(base + "/api/check-update").read().decode("utf-8"))
            assert upd["ok"] is True
            assert upd["has_update"] is False
    finally:
        srv.shutdown()
        srv.server_close()
