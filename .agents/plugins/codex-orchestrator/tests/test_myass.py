"""Run with unittest discovery; no real accounts or external network required."""
import base64
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock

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

    @unittest.skipUnless(os.name == "nt", "Desktop registration only exists on Windows")
    def test_desktop_launch_is_process_scoped(self):
        from codex_async_mcp import _build_child_env
        marker = "CODEX_WINDOWS_REGISTERED_CORE"
        parent = "CODEX_INTERNAL_ORIGINATOR_OVERRIDE"
        saved = {key: os.environ.get(key) for key in (marker, parent)}
        try:
            os.environ[marker] = "desktop-only"
            os.environ[parent] = "Codex Desktop"
            child = _build_child_env()
            self.assertNotIn(marker, child)
            self.assertEqual(os.environ[marker], "desktop-only")
            self.assertEqual(child.get("CODEX_PERMISSION_PROFILE"), os.environ.get("CODEX_PERMISSION_PROFILE"))
            os.environ[parent] = "external"
            self.assertEqual(_build_child_env()[marker], "desktop-only")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_only_local_sandbox_modes(self):
        from codex_async_mcp import _myass_sandbox
        for invalid in ({"sandbox": "danger-full-access"}, {"sandbox": "read-only",
                        "extra_config": ['sandbox_mode="workspace-write"']},
                        {"extra_config": ['sandbox_mode="danger-full-access"']},
                        {"extra_config": ['sandbox_workspace_write.writable_roots=["D:/"]']}):
            with self.assertRaises(ValueError):
                _myass_sandbox("codex_start", invalid, self.home)
        self.assertEqual(_myass_sandbox("codex_start", {}, self.home), "workspace-write")

    def test_resume_validates_project_before_starting_worker(self):
        from codex_async_mcp import StdioMcpServer
        jobs = self.home / "runtime" / "jobs"
        directory = jobs / "20261010-112233-0acdef"
        directory.mkdir(parents=True)
        meta = {"session_id": "session-test", "cwd": str(self.repo), "sandbox": "workspace-write"}
        (directory / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        manager = Mock()
        manager._jobs_root.return_value = jobs
        server = StdioMcpServer(manager)
        args = {"cwd": str(self.repo), "session_id": "session-test", "prompt": "review"}
        # Only change the relevant key. Restoring all of os.environ on Windows
        # would drop inherited empty Git configuration values for later tests.
        key = "CODEX_JOBS_ROOT"
        if key in os.environ:
            self.addCleanup(os.environ.__setitem__, key, os.environ[key])
        else:
            self.addCleanup(os.environ.pop, key, None)
        os.environ[key] = str(jobs)
        with self.assertRaises(ValueError):
            server._dispatch_tool("codex_resume", {**args, "cwd": str(self.root)})
        manager.resume_job.assert_not_called()
        server._dispatch_tool("codex_resume", args)
        self.assertEqual(manager.resume_job.call_args.kwargs["sandbox_label"], "workspace-write")
        self.assertEqual(manager.resume_job.call_args.kwargs["extra_config"], ['sandbox_mode="workspace-write"'])

    def test_resume_cannot_widen_read_only_or_unknown_session(self):
        from codex_async_mcp import _myass_sandbox
        args = {"cwd": str(self.repo), "session_id": "session-test"}
        (self.home / "older").mkdir(parents=True)
        for saved in (False, True):
            if saved:
                meta = {**args, "sandbox": "read-only"}
                (self.home / "older" / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
            self.assertEqual(_myass_sandbox("codex_resume", args, self.home), "read-only")
            with self.assertRaises(ValueError):
                _myass_sandbox("codex_resume", {**args, "extra_config": ['sandbox_mode="workspace-write"']}, self.home)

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

    def test_grouping_and_storage_are_not_workspaces(self):
        for relative in ("", "lab", "knowledge", "runtime/jobs", "verification", "evidence/other"):
            path = self.home / relative
            path.mkdir(parents=True, exist_ok=True)
            with self.assertRaises(ValueError):
                store.recall(str(path))
            with self.assertRaises(ValueError):
                store.capture(**{**self.note, "cwd": str(path)})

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
