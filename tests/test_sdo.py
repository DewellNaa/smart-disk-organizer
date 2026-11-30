"""Unit tests for Smart Disk Organizer (sdo) v2.0."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from sdo.cli import main as cli_main  # noqa: E402
from sdo.config import add_to_whitelist, is_whitelisted, load_taxonomy_config, remove_from_whitelist  # noqa: E402
from sdo.core.compress import analyze_folder_compressibility  # noqa: E402
from sdo.core.dedupe import find_duplicates  # noqa: E402
from sdo.core.organizer import analyze_drive, organize_drive, rollback_ledger  # noqa: E402
from sdo.core.purge import scan_dormant_artifacts  # noqa: E402
from sdo.core.radar import scan_installers  # noqa: E402
from sdo.core.system import append_history, is_junction_or_reparse, read_history  # noqa: E402


from unittest.mock import MagicMock, patch
from sdo.core.treemap import generate_treemap_html, scan_tree_concurrent  # noqa: E402
from sdo.core.vhdx import build_diskpart_script, compact_vhdx  # noqa: E402


class TestSmartDiskOrganizerV2(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._old_home = os.environ.get("SDO_HOME")
        os.environ["SDO_HOME"] = str(self.tmp_dir / ".sdo_home")

    def tearDown(self) -> None:
        if self._old_home is None:
            os.environ.pop("SDO_HOME", None)
        else:
            os.environ["SDO_HOME"] = self._old_home
        self._tmp.cleanup()

    def test_taxonomy_config_load_example(self) -> None:
        cfg = load_taxonomy_config(ROOT / "taxonomy.example.json")
        self.assertIn("01_Workspaces", cfg["taxonomy"])
        self.assertIn(".crdownload", cfg["active_download_extensions"])

    def test_whitelist_roundtrip(self) -> None:
        protected = self.tmp_dir / "keep_me"
        protected.mkdir()
        add_to_whitelist(str(protected))
        self.assertTrue(is_whitelisted(protected))
        self.assertTrue(is_whitelisted(protected / "nested" / "file.txt"))
        remove_from_whitelist(str(protected))
        self.assertFalse(is_whitelisted(protected))

    def test_organize_and_rollback_with_collision_and_download_guard(self) -> None:
        drive_sim = self.tmp_dir / "sim_drive"
        drive_sim.mkdir()

        # Folder matching 01_Workspaces (junction_required=True)
        proj = drive_sim / "my_projects"
        proj.mkdir()
        (proj / "readme.txt").write_text("hello", encoding="utf-8")

        # Active download should be skipped
        active_dl = drive_sim / "installer.crdownload"
        active_dl.write_text("partial", encoding="utf-8")

        # File matching 05_Downloads_Inbox
        dl_dir = drive_sim / "downloads_box"
        dl_dir.mkdir()
        (dl_dir / "a.txt").write_text("data", encoding="utf-8")

        # Dry-run analyze
        ana = analyze_drive(str(drive_sim))
        self.assertTrue(ana["ok"])
        self.assertEqual(ana["planned_count"], 2)
        skipped_names = {s["name"] for s in ana["skipped"]}
        self.assertIn("installer.crdownload", skipped_names)

        # Execute organize
        res = organize_drive(str(drive_sim), execute=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["succeeded"], 2)

        moved_proj = drive_sim / "01_Workspaces" / "my_projects"
        self.assertTrue(moved_proj.is_dir())
        self.assertTrue(is_junction_or_reparse(proj))
        # Reading through original path works transparently via Junction
        self.assertEqual((proj / "readme.txt").read_text(encoding="utf-8"), "hello")

        # Rollback
        rb = rollback_ledger(res["ledger_path"])
        self.assertTrue(rb["ok"])
        self.assertEqual(rb["reverted"], 2)
        self.assertTrue(proj.is_dir())
        self.assertFalse(is_junction_or_reparse(proj))
        self.assertFalse(moved_proj.exists())

    def test_purge_dormant_artifacts(self) -> None:
        ws = self.tmp_dir / "ws"
        old_proj = ws / "old_app"
        nm = old_proj / "node_modules"
        nm.mkdir(parents=True)
        pkg = old_proj / "package.json"
        pkg.write_text('{"name":"old"}', encoding="utf-8")
        (nm / "bundle.bin").write_bytes(b"x" * (2 * 1024 * 1024))

        # Backdate package.json by 45 days
        old_time = time.time() - 45 * 86400
        os.utime(pkg, (old_time, old_time))

        hits = scan_dormant_artifacts(ws, min_days=30, min_size_mb=1.0)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["artifact"], "node_modules")
        self.assertGreaterEqual(hits[0]["dormant_days"], 44.0)

    def test_dedupe_3_stage(self) -> None:
        dup_dir = self.tmp_dir / "dupes"
        dup_dir.mkdir()
        payload = b"ABCD" * (300 * 1024)  # ~1.2 MB
        (dup_dir / "copy1.bin").write_bytes(payload)
        (dup_dir / "copy2.bin").write_bytes(payload)
        (dup_dir / "unique.bin").write_bytes(b"EFGH" * (300 * 1024))

        res = find_duplicates(dup_dir, min_size_mb=1.0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["group_count"], 1)
        self.assertEqual(res["groups"][0]["copies"], 2)
        self.assertEqual(res["total_wasted_bytes"], len(payload))

    def test_installers_hunter(self) -> None:
        dl = self.tmp_dir / "dl"
        dl.mkdir()
        (dl / "setup_v2.exe").write_bytes(b"M" * (2 * 1024 * 1024))
        (dl / "notes.txt").write_text("keep", encoding="utf-8")

        res = scan_installers(paths=[str(dl)], min_size_mb=1.0, execute=False)
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["hits"][0]["name"], "setup_v2.exe")

    def test_compressibility_analysis(self) -> None:
        cdir = self.tmp_dir / "comp"
        cdir.mkdir()
        (cdir / "text.log").write_text("hello world\n" * 5000, encoding="utf-8")
        (cdir / "video.mp4").write_bytes(b"0" * 5000)

        res = analyze_folder_compressibility(cdir)
        self.assertTrue(res["ok"])
        self.assertEqual(res["compressible_files"], 1)
        self.assertEqual(res["skipped_files"], 1)

    def test_history_and_cli_smoke(self) -> None:
        append_history("test", "smoke event", {"k": 1})
        hist = read_history(limit=5)
        self.assertEqual(len(hist), 1)
        self.assertEqual(cli_main(["whitelist", "list", "--json"]), 0)
        self.assertEqual(cli_main(["history", "--json"]), 0)
        self.assertEqual(cli_main(["compact-vhdx", "--json"]), 0)

    def test_vhdx_dry_run_and_diskpart_script(self) -> None:
        fake_vhdx = self.tmp_dir / "ext4.vhdx"
        fake_vhdx.write_bytes(b"0" * 4096)
        script = build_diskpart_script(str(fake_vhdx))
        self.assertIn("attach vdisk readonly", script)
        self.assertIn("compact vdisk", script)

        res = compact_vhdx(fake_vhdx, execute=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["size_bytes"], 4096)

    def test_ai_fallback_classifier_mocked(self) -> None:
        drive_sim = self.tmp_dir / "ai_drive"
        drive_sim.mkdir()
        mystery = drive_sim / "BlenderRenders2026"
        mystery.mkdir()

        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(
            {"choices": [{"message": {"content": '{"BlenderRenders2026": "04_Media_Entertainment"}'}}]}
        ).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp):
            ana = analyze_drive(str(drive_sim), use_ai=True)
            self.assertTrue(ana["ok"])
            self.assertEqual(ana["ai_classified_count"], 1)
            media_names = [it["name"] for it in ana["plan"]["04_Media_Entertainment"]]
            self.assertIn("BlenderRenders2026", media_names)

    def test_concurrent_treemap_html_generation(self) -> None:
        tdir = self.tmp_dir / "tm_root"
        (tdir / "alpha").mkdir(parents=True)
        (tdir / "beta").mkdir(parents=True)
        (tdir / "alpha" / "big.bin").write_bytes(b"A" * 100_000)
        (tdir / "beta" / "small.txt").write_text("hello", encoding="utf-8")

        out_html = self.tmp_dir / "report.html"
        res = generate_treemap_html(tdir, output_path=out_html, max_depth=3, workers=4, open_browser=False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["total_files"], 2)
        self.assertGreaterEqual(res["total_bytes"], 100_005)
        self.assertTrue(out_html.exists())
        html_text = out_html.read_text(encoding="utf-8")
        self.assertIn("squarify", html_text)
        self.assertIn("big.bin", html_text)


if __name__ == "__main__":
    unittest.main()
