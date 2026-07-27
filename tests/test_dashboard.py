import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from morning_report.dashboard import (
    approve_report,
    create_dashboard_server,
    dashboard_snapshot,
    export_report,
    render_dashboard,
)
from morning_report.storage import atomic_write_json


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temporary.name)
        (self.data_dir / "reports").mkdir()
        (self.data_dir / "snapshots").mkdir()
        self.report = self.data_dir / "reports" / "morning_report_20260725.md"
        self.report.write_text("# LED 晨报\n\n<script>alert('x')</script>", encoding="utf-8")
        atomic_write_json(self.data_dir / "snapshots" / "materials_20260725_080000.json", [{}, {}, {}])
        atomic_write_json(self.data_dir / "source_health.json", {
            "Official": {"ok": True, "item_count": 3},
            "Broken": {"ok": False, "item_count": 0},
            "Old profile source": {"ok": True, "item_count": 99},
        })
        self.profile = {
            "id": "led",
            "display_name": "LED 显示行业",
            "sources": [{"name": "Official"}, {"name": "Broken"}],
        }

    def tearDown(self):
        self.temporary.cleanup()

    def test_approval_and_export_are_explicit_local_steps(self):
        approved = approve_report(self.data_dir, self.report.name)
        self.assertEqual(approved["status"], "approved")

        exported = export_report(self.data_dir, self.report.name)
        self.assertTrue(exported.is_file())
        self.assertEqual(exported.read_text(encoding="utf-8"), self.report.read_text(encoding="utf-8"))

        state = dashboard_snapshot(self.data_dir, self.profile)
        self.assertEqual(state["review_status"], "exported")
        self.assertEqual(state["export_name"], exported.name)

    def test_export_requires_approval(self):
        with self.assertRaisesRegex(ValueError, "Approve"):
            export_report(self.data_dir, self.report.name)

    def test_report_change_invalidates_approval(self):
        approve_report(self.data_dir, self.report.name)
        self.report.write_text("# changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed"):
            export_report(self.data_dir, self.report.name)

    def test_report_path_cannot_escape_report_directory(self):
        outside = self.data_dir / "outside.md"
        outside.write_text("private", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid report"):
            approve_report(self.data_dir, "../outside.md")

    def test_report_name_must_match_an_enumerated_report(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            approve_report(self.data_dir, "missing.md")

    def test_symlinked_report_cannot_escape_report_directory(self):
        outside = self.data_dir / "outside.md"
        outside.write_text("private", encoding="utf-8")
        link = self.data_dir / "reports" / "linked.md"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("Creating symlinks is not available on this Windows configuration")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            approve_report(self.data_dir, "linked.md")

    def test_dashboard_escapes_report_and_shows_truthful_feedback(self):
        page = render_dashboard(self.data_dir, self.profile, "session-token")
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert", page)
        self.assertIn("3", page)
        self.assertIn("1/2", page)
        self.assertNotIn("2/2", page)
        self.assertIn("仅保存在这台电脑", page)
        self.assertIn("不会自动发送或发布", page)

    def test_server_requires_random_session_token_and_sets_browser_guards(self):
        server, private_url = create_dashboard_server(self.data_dir, self.profile)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(private_url, timeout=3) as response:
                page = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIn("LED 显示行业晨报工作台", page)

            host, port = server.server_address
            with self.assertRaises(HTTPError) as denied:
                urlopen(f"http://{host}:{port}/", timeout=3)
            self.assertEqual(denied.exception.code, 403)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
