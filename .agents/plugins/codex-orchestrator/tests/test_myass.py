"""Run with unittest discovery; no real accounts or external network required."""
import base64
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import desktop_review
import myass_store as store


class TestStore(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "桌面项目"
        self.repo.mkdir()
        self.home = self.root / "MyAss"
        original = os.environ.get("MYASS_ROOT")
        os.environ["MYASS_ROOT"] = str(self.home)
        if original is None:
            self.addCleanup(os.environ.pop, "MYASS_ROOT", None)
        else:
            self.addCleanup(os.environ.__setitem__, "MYASS_ROOT", original)
        self.note = dict(cwd=str(self.repo), kind="engineering", title="保留筛选",
                         decision="按部门恢复筛选", evidence="返回后显示华东", limits="本机演示")

    def test_revisions_and_recall(self):
        self.assertFalse(store.recall(str(self.repo))["notes"])
        self.assertFalse(self.home.exists())
        first = store.capture(**self.note)
        duplicate = store.capture(**self.note)
        self.assertFalse(duplicate["created"])
        self.assertEqual(first["path"], duplicate["path"])
        newer = store.capture(**{**self.note, "decision": "改用路由保存"})
        self.assertTrue(newer["updated"])
        self.assertEqual(newer["id"], first["id"])
        self.assertNotEqual(first["path"], newer["path"])
        rows = store.recall(str(self.repo), "路由")["notes"]
        self.assertEqual(len(rows), 1)
        self.assertIn(Path(first["path"]).name, rows[0]["content"])
        self.assertFalse(store.recall(str(self.repo), "按部门恢复")["notes"])
        self.assertTrue(Path(newer["path"]).is_relative_to(self.home / "knowledge"))
        self.assertFalse(list(self.repo.iterdir()))

    def test_same_folder_name_different_projects(self):
        second = self.root / "other" / self.repo.name
        second.mkdir(parents=True)
        store.capture(**self.note)
        self.assertEqual(store.recall(str(second))["notes"], [])

    def test_same_project_worktree(self):
        def git(*args):
            result = subprocess.run(["git", "-c", "user.email=test@example.test", "-c", "user.name=Test",
                            "-c", "commit.gpgsign=false", *args], cwd=self.repo,
                           capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        git("init")
        git("commit", "--allow-empty", "-m", "Test base")
        wt = self.root / "wt"
        git("worktree", "add", "--detach", str(wt))
        (wt / "sub").mkdir()
        saved = store.capture(**self.note)
        self.assertEqual(saved["project"], store.recall(str(wt / "sub"))["project"])
        self.assertEqual(saved["path"], store.recall(str(wt))["notes"][0]["path"])

    def test_block_invalid_notes_and_secrets(self):
        for args in ({"decision": "api_key=TEST_ONLY_1234"}, {"cwd": "."}, {"title": "two\nlines"},
                     {"kind": "../anywhere"}, {"evidence": "  "}, {"limits": "x"*3501}):
            with self.assertRaises(ValueError):
                store.capture(**{**self.note, **args})
        self.assertFalse(self.home.exists())

    def test_concurrent_duplicates(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            notes = list(pool.map(lambda _: store.capture(**self.note), range(5)))
        self.assertEqual(sum(n["created"] for n in notes), 1)
        self.assertEqual(len(set(n["path"] for n in notes)), 1)

    def test_block_invalid_review_targets(self):
        for url in ["https://example.org/", "file:///x", "http://localhost:80/",
                    "http://localhost:7441/?secret=test", "http://one@localhost:7441/"]:
            with self.assertRaises(ValueError):
                desktop_review.review(str(self.repo),url)
        with self.assertRaises(ValueError):
            desktop_review.review(str(self.repo),"http://127.0.0.1:7441/",width=390)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "desktop extras not installed")
    def test_desktop_and_visible_result(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("""<button onclick="this.textContent='复测通过'">复测</button>""".encode())
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        result, image = desktop_review.review(str(self.repo), f"http://127.0.0.1:{server.server_port}/",
                                              [{"action":"click","text":"复测"},
                                               {"action":"visible","text":"复测通过"}])
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["width"], 1440)
        first, last = Path(result["first"]), Path(result["last"])
        self.assertNotEqual(first.read_bytes(), last.read_bytes())
        self.assertEqual(last.read_bytes(), base64.b64decode(image["data"]))
        self.assertTrue(last.is_relative_to(self.home / "evidence"))
        snapshots = set(last.parent.glob("*.png"))
        transient, picture = desktop_review.review(str(self.repo), f"http://127.0.0.1:{server.server_port}/",
                                                   width=1280, save=False)
        self.assertNotIn("last", transient)
        self.assertTrue(picture["data"])
        self.assertEqual(snapshots, set(last.parent.glob("*.png")))
