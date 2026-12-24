"""Tests for external engine discovery, adapters, and graceful fallback."""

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

from sdo.core import dedupe  # noqa: E402
from sdo.core import external_engines as eng  # noqa: E402
from sdo.core import radar  # noqa: E402


class TestEngineDiscovery(unittest.TestCase):
    def test_status_shape(self) -> None:
        status = eng.engines_status()
        self.assertIn("everything", status)
        self.assertIn("czkawka", status)
        for info in status.values():
            self.assertIsInstance(info["available"], bool)
            self.assertIsInstance(info["engine"], str)

    def test_everything_status_reports_ipc_offline(self) -> None:
        with patch.object(eng, "find_everything_cli", return_value="fake_es.exe"), \
             patch.object(eng, "run_cmd", return_value=("", "Error 8: Everything IPC not found.", 8)):
            status = eng.engines_status()
        self.assertFalse(status["everything"]["available"])
        self.assertFalse(status["everything"]["ipc_ok"])
        self.assertIn("IPC offline", status["everything"]["engine"])

    def test_no_czkawka_returns_none(self) -> None:
        with patch.object(eng, "find_czkawka_cli", return_value=None):
            self.assertIsNone(eng.czkawka_duplicates("C:\\", 1024))

    def test_no_everything_returns_none(self) -> None:
        with patch.object(eng, "find_everything_cli", return_value=None):
            self.assertIsNone(eng.everything_large_files(["C:\\"], 1024))


class TestCzkawkaAdapter(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.fake_json = self.tmp / "dupes.json"
        payload = {
            "1048576": [[
                {"path": str(self.tmp / "a.bin"), "size": 1048576, "hash": "abc123"},
                {"path": str(self.tmp / "b.bin"), "size": 1048576, "hash": "abc123"},
            ]]
        }
        self.fake_json.write_text(json.dumps(payload), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parses_czkawka_json_shape(self) -> None:
        import subprocess

        def fake_run(cmd, **kwargs):
            target = Path(cmd[cmd.index("-C") + 1])
            target.write_text(self.fake_json.read_text(encoding="utf-8"), encoding="utf-8")

            class P:
                returncode = 0
                stdout = ""
                stderr = ""
            return P()

        with patch.object(eng, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
             patch.object(subprocess, "run", side_effect=fake_run):
            res = eng.czkawka_duplicates(self.tmp, 1024)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["engine"], "czkawka")
        self.assertEqual(res["group_count"], 1)
        self.assertEqual(res["groups"][0]["copies"], 2)
        self.assertEqual(res["groups"][0]["wasted_bytes"], 1048576)

    def test_never_passes_delete_method_other_than_none(self) -> None:
        import subprocess
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            target = Path(cmd[cmd.index("-C") + 1])
            target.write_text("{}", encoding="utf-8")

            class P:
                returncode = 0
                stdout = ""
                stderr = ""
            return P()

        with patch.object(eng, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
             patch.object(subprocess, "run", side_effect=fake_run):
            eng.czkawka_duplicates(self.tmp, 1024)
        cmd = captured["cmd"]
        self.assertEqual(cmd[cmd.index("-D") + 1], "NONE")
        self.assertIn("-H", cmd)

    def test_same_size_different_hashes_stay_separate_groups(self) -> None:
        import subprocess

        payload = {
            "1048576": [
                [
                    {"path": str(self.tmp / "a1.bin"), "size": 1048576, "hash": "hash1111"},
                    {"path": str(self.tmp / "a2.bin"), "size": 1048576, "hash": "hash1111"},
                ],
                [
                    {"path": str(self.tmp / "b1.bin"), "size": 1048576, "hash": "hash2222"},
                    {"path": str(self.tmp / "b2.bin"), "size": 1048576, "hash": "hash2222"},
                ],
            ]
        }

        def fake_run(cmd, **kwargs):
            target = Path(cmd[cmd.index("-C") + 1])
            target.write_text(json.dumps(payload), encoding="utf-8")

            class P:
                returncode = 0
                stdout = ""
                stderr = ""
            return P()

        with patch.object(eng, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
             patch.object(subprocess, "run", side_effect=fake_run):
            res = eng.czkawka_duplicates(self.tmp, 1024, whitelist=[])
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["group_count"], 2)
        file_sets = [set(g["files"]) for g in res["groups"]]
        self.assertIn({str(self.tmp / "a1.bin"), str(self.tmp / "a2.bin")}, file_sets)
        self.assertIn({str(self.tmp / "b1.bin"), str(self.tmp / "b2.bin")}, file_sets)

    def test_czkawka_respects_whitelist(self) -> None:
        import subprocess

        keep_dir = self.tmp / "keep"
        keep_dir.mkdir()
        payload = {
            "1048576": [
                [
                    {"path": str(keep_dir / "a1.bin"), "size": 1048576, "hash": "hash1"},
                    {"path": str(self.tmp / "a2.bin"), "size": 1048576, "hash": "hash1"},
                ],
                [
                    {"path": str(self.tmp / "b1.bin"), "size": 1048576, "hash": "hash2"},
                    {"path": str(self.tmp / "b2.bin"), "size": 1048576, "hash": "hash2"},
                ],
            ]
        }

        def fake_run(cmd, **kwargs):
            target = Path(cmd[cmd.index("-C") + 1])
            target.write_text(json.dumps(payload), encoding="utf-8")

            class P:
                returncode = 0
                stdout = ""
                stderr = ""
            return P()

        with patch.object(eng, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
             patch.object(subprocess, "run", side_effect=fake_run):
            res = eng.czkawka_duplicates(self.tmp, 1024, whitelist=[str(keep_dir)])
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["group_count"], 1)
        self.assertEqual(
            res["groups"][0]["files"],
            sorted([str(self.tmp / "b1.bin"), str(self.tmp / "b2.bin")]),
        )

    def test_frozen_onedir_discovers_root_sibling_engines(self) -> None:
        exe_file = self.tmp / "SmartDiskOrganizer.exe"
        exe_file.write_bytes(b"MZ")
        internal_dir = self.tmp / "_internal"
        internal_dir.mkdir()
        cz_file = self.tmp / "czkawka_cli.exe"
        cz_file.write_bytes(b"MZ")

        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "executable", str(exe_file)), \
             patch.object(sys, "_MEIPASS", str(internal_dir), create=True), \
             patch.object(eng.shutil, "which", return_value=None):
            found = eng.find_czkawka_cli()
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(Path(found).resolve(), cz_file.resolve())


class TestEverythingAdapter(unittest.TestCase):
    def test_parses_bare_json_array(self) -> None:
        payload = json.dumps([
            {"filename": "C:\\big.bin", "size": 2048},
            {"filename": "D:\\small.bin", "size": 1024},
        ])

        def fake_run_cmd(cmd, timeout=None):
            return payload, "", 0

        with patch.object(eng, "find_everything_cli", return_value="fake_es.exe"), \
             patch.object(eng, "run_cmd", side_effect=fake_run_cmd):
            res = eng.everything_large_files(["C:\\"], 512, top_n=2)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["engine"], "everything")
        self.assertEqual(res["count"], 2)
        self.assertEqual(res["items"][0]["path"], "C:\\big.bin")
        self.assertEqual(res["items"][0]["size_bytes"], 2048)

    def test_multiple_paths_queried_separately(self) -> None:
        calls = []

        def fake_run_cmd(cmd, timeout=None):
            calls.append(cmd)
            return "[]", "", 0

        with patch.object(eng, "find_everything_cli", return_value="fake_es.exe"), \
             patch.object(eng, "run_cmd", side_effect=fake_run_cmd):
            eng.everything_large_files(["C:\\", "D:\\"], 512)
        self.assertEqual(len(calls), 2)
        self.assertIn("-path", calls[0])
        self.assertIn("-path", calls[1])

    def test_everything_result_includes_total_bytes_and_str(self) -> None:
        payload = json.dumps([
            {"filename": "C:\\big.bin", "size": 2048},
            {"filename": "D:\\small.bin", "size": 1024},
        ])

        def fake_run_cmd(cmd, timeout=None):
            return payload, "", 0

        with patch.object(eng, "find_everything_cli", return_value="fake_es.exe"), \
             patch.object(eng, "run_cmd", side_effect=fake_run_cmd):
            res = eng.everything_large_files(["C:\\"], 512, top_n=2)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["total_bytes"], 3072)
        self.assertIsInstance(res["total_str"], str)
        self.assertIn("elapsed_sec", res)

    def test_everything_ipc_error_returns_none_and_falls_back(self) -> None:
        def fake_run_cmd(cmd, timeout=None):
            return "", "Error 8: Everything IPC not found.", 8

        with patch.object(eng, "find_everything_cli", return_value="fake_es.exe"), \
             patch.object(eng, "run_cmd", side_effect=fake_run_cmd):
            self.assertIsNone(eng.everything_large_files(["C:\\"], 512))
            with patch.object(radar, "scan_large_files_everything", return_value=None):
                res = radar.scan_radar(drives=["Z:\\not_a_drive"], min_size_mb=999999, top_n=1)
        self.assertEqual(res["engine"], "parallel_scandir")

    def test_bare_and_colon_drives_normalize_to_drive_roots(self) -> None:
        calls = []

        def fake_run_cmd(cmd, timeout=None):
            calls.append(cmd)
            return json.dumps([{"filename": "C:\\big.bin", "size": 2048}]), "", 0

        for drives in (["C", "D"], ["C:", "D:"]):
            calls.clear()
            with patch.object(eng, "find_everything_cli", return_value="fake_es.exe"), \
                 patch.object(eng, "run_cmd", side_effect=fake_run_cmd):
                res = eng.everything_large_files(drives, 512, top_n=5)
            self.assertIsNotNone(res)
            assert res is not None
            self.assertIn("scanned_files", res)
            self.assertEqual(calls[0][calls[0].index("-path") + 1], "C:\\")
            self.assertEqual(calls[1][calls[1].index("-path") + 1], "D:\\")


class TestTreemapRetention(unittest.TestCase):
    def test_auto_saved_reports_capped_at_max(self) -> None:
        from sdo.core import treemap

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sample = root / "sample"
            sample.mkdir()
            (sample / "data.bin").write_bytes(b"a" * 2048)
            sdo_home = root / "sdo_home"
            with patch.dict(os.environ, {"SDO_HOME": str(sdo_home)}):
                for _ in range(treemap.MAX_TREEMAP_REPORTS + 2):
                    res = treemap.generate_treemap_html(sample, open_browser=False)
                    self.assertTrue(res["ok"])
            reports = list((sdo_home / "reports").glob("treemap_*.html"))
            self.assertEqual(len(reports), treemap.MAX_TREEMAP_REPORTS)


class TestFallback(unittest.TestCase):
    def test_dedupe_falls_back_when_czkawka_absent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "a.bin").write_bytes(b"x" * (1024 * 1024))
            (d / "b.bin").write_bytes(b"x" * (1024 * 1024))
            with patch.object(dedupe, "czkawka_duplicates", return_value=None):
                res = dedupe.find_duplicates(d, min_size_mb=0.5)
            self.assertEqual(res["engine"], "python")
            self.assertEqual(res["group_count"], 1)

    def test_radar_falls_back_when_both_engines_absent(self) -> None:
        with patch.object(radar, "everything_large_files", return_value=None), \
             patch.object(radar, "scan_large_files_everything", return_value=None):
            res = radar.scan_radar(drives=["Z:\\not_a_drive"], min_size_mb=999999, top_n=1)
            self.assertEqual(res["engine"], "parallel_scandir")


class TestSimilarMedia(unittest.TestCase):
    def test_image_scan_is_read_only_and_parses_groups(self) -> None:
        import subprocess
        from sdo.core import similar

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "hero.png"
            p2 = root / "hero_small.webp"
            p1.write_bytes(b"a" * 2048)
            p2.write_bytes(b"b" * 1024)
            captured = {}
            payload = [[
                {"path": str(p1), "size": 2048, "width": 1600, "height": 1600, "similarity": "High"},
                {"path": str(p2), "size": 1024, "width": 800, "height": 800, "similarity": "High"},
            ]]

            def fake_run(cmd, **kwargs):
                captured["cmd"] = cmd
                target = Path(cmd[cmd.index("-C") + 1])
                target.write_text(json.dumps(payload), encoding="utf-8")

                class P:
                    returncode = 0
                    stdout = ""
                    stderr = ""
                return P()

            out_html = root / "report.html"
            with patch.object(eng, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
                 patch.object(similar, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
                 patch.object(subprocess, "run", side_effect=fake_run):
                res = similar.find_similar_media(root, kind="image", html_report=True, out_path=out_html)

            self.assertTrue(res["ok"])
            self.assertTrue(res["read_only"])
            self.assertEqual(res["group_count"], 1)
            self.assertEqual(res["groups"][0]["reclaimable_bytes"], 1024)
            self.assertEqual(captured["cmd"][captured["cmd"].index("-D") + 1], "NONE")
            self.assertTrue(out_html.exists())
            html_text = out_html.read_text(encoding="utf-8")
            self.assertIn("1600x1600", html_text)
            self.assertIn("WEBP", html_text)
            self.assertIn("只读预览", html_text)

    def test_video_scan_passes_tolerance_and_none_delete(self) -> None:
        import subprocess

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            captured = {}

            def fake_run(cmd, **kwargs):
                captured["cmd"] = cmd
                target = Path(cmd[cmd.index("-C") + 1])
                target.write_text("[]", encoding="utf-8")

                class P:
                    returncode = 0
                    stdout = ""
                    stderr = ""
                return P()

            with patch.object(eng, "find_czkawka_cli", return_value="fake_czkawka.exe"), \
                 patch.object(subprocess, "run", side_effect=fake_run):
                res = eng.czkawka_similar_media(root, kind="video", tolerance=12)

            self.assertIsNotNone(res)
            cmd = captured["cmd"]
            self.assertEqual(cmd[1], "video")
            self.assertEqual(cmd[cmd.index("-D") + 1], "NONE")
            self.assertEqual(cmd[cmd.index("-t") + 1], "12")

    def test_invalid_kind_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            eng.czkawka_similar_media("C:\\", kind="audio")


if __name__ == "__main__":
    unittest.main()
