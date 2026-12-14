"""Exercise the MyAss dispatch policy and the history contract without user credentials."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from test_codex_async_mcp import FAKE_CODEX_SCRIPT, McpStdioClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import codex_async_mcp as bridge

SID = "00000000-abcd-7000-aaaa-123456789012"
URL = "codex://threads/" + SID


class TestDispatch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.cwd = base / "测试项目"
        self.cwd.mkdir()
        self.home = base / "home"
        self.home.mkdir()
        self.jobs = base / "MyAss/runtime/jobs"
        self.exe = base / "fake_codex.py"
        self.exe.write_text(FAKE_CODEX_SCRIPT.replace("sess-fast-001", SID), encoding="utf-8")
        self.env = {
            "CODEX_EXE_PATH": str(self.exe), "CODEX_RUNNER_CMD": "",
            "CODEX_HOME": str(self.home), "MYASS_DEFAULT_MODEL": bridge.ASTRA,
            "MYASS_ROOT": str(base / "MyAss"), "CODEX_JOBS_ROOT": str(self.jobs),
            "CODEX_DEFAULT_CWD": str(self.cwd), "FAKE_CODEX_MODE": "normal",
        }
        self.config = self.home / "config.toml"
        self.original = 'model = "gpt-6.3-astra"\nmodel_reasoning_effort = "ultra"\n'
        self.config.write_text(self.original, encoding="utf-8")
        self.client = McpStdioClient(self.env)
        self.addCleanup(self.client.close)

    def call(self, name, **args):
        result, error = self.client.call_tool("codex_" + name, args)
        self.assertFalse(error, result)
        return result

    def run_job(self, prompt="只读检查", *, resume=False, **kwargs):
        request = {"prompt": prompt, "cwd": str(self.cwd), **kwargs}
        if resume:
            request["session_id"] = SID
        start = self.call("resume" if resume else "start", **request)
        result = self.call("wait", job_id=start["job_id"], wait_seconds=10, return_on_new_event=False)
        self.assertEqual(result["status"], "completed")
        meta = json.loads((self.jobs / start["job_id"] / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["reasoning_effort"], start["reasoning_effort"])
        self.assertIn(f'model_reasoning_effort="{start["reasoning_effort"]}"', meta["command"])
        self.assertEqual(result["effort_source"], start["effort_source"])
        self.assertTrue(result["effort_reason"])
        return result

    def test_auto_config_untouched_and_links_consistent(self):
        self.assertEqual(self.call("list_models")["effective"]["reasoning_effort"], "auto")
        result = self.run_job()
        self.assertEqual((result["reasoning_effort"], result["effort_source"]), ("medium", "auto"))
        self.assertEqual(result["desktop_url"], URL)
        self.assertEqual(self.call("status", job_id=result["job_id"])["desktop_url"], URL)
        self.assertEqual(self.call("list_jobs")["jobs"][0]["desktop_url"], URL)
        self.assertEqual(Path(result["progress_file"]).read_text(encoding="utf-8").count(URL), 1)
        self.assertEqual(self.config.read_text(encoding="utf-8"), self.original)

    def test_explicit_preference_and_rework(self):
        job = self.run_job(task_level="architecture")
        self.assertEqual((job["reasoning_effort"], job["effort_source"]), ("max", "gemini"))
        rework = self.run_job(resume=True)
        self.assertEqual((rework["reasoning_effort"], rework["effort_source"]), ("max", "resume"))
        self.assertEqual(rework["desktop_url"], URL)
        self.call("set_defaults", reasoning_effort="xhigh")
        fixed = self.run_job(task_level="simple")
        self.assertEqual((fixed["reasoning_effort"], fixed["effort_source"]), ("xhigh", "prefs"))
        explicit = self.run_job(task_level="creative", reasoning_effort="low")
        self.assertEqual((explicit["reasoning_effort"], explicit["effort_source"]), ("low", "override"))

    def test_ephemeral_link_is_never_emitted(self):
        result = self.run_job(ephemeral=True)
        self.assertFalse(result["desktop_url"])
        self.assertNotIn("codex://", Path(result["progress_file"]).read_text(encoding="utf-8"))

    def test_configured_catalog_caps_automatic_levels(self):
        cache = {"models": [{"slug": bridge.ASTRA, "visibility": "list",
                             "supported_reasoning_levels": [{"effort": "high"}, {"effort": "medium"}]}]}
        (self.home / "models_cache.json").write_text(json.dumps(cache), encoding="utf-8")
        job = self.run_job(task_level="creative")
        self.assertEqual(job["reasoning_effort"], "high")
        self.assertIn("high", job["effort_reason"])
        for key, value in [("task_level", "impossible"), ("reasoning_effort", "ultra")]:
            result, error = self.client.call_tool("codex_start", {"cwd": str(self.cwd), "prompt": "test", key: value})
            self.assertTrue(error, result)

    def test_stale_snapshot_is_read_only_and_scoped(self):
        name = "20261001-200500-abcdef"
        for project, job_id in [(self.cwd, name), (self.home, "20261001-200600-ab1111")]:
            d = self.jobs / job_id
            d.mkdir(parents=True)
            meta = {"job_id": job_id, "cwd": str(project), "pid": 2147483647, "session_id": SID,
                    "status": "running", "command": ["codex", "exec", "-"], "model": bridge.ASTRA}
            (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        path = self.jobs / name / "meta.json"
        before = path.read_bytes()
        self.assertEqual(self.call("list_jobs")["count"], 0)
        scoped = self.call("list_jobs", cwd=str(self.cwd))
        self.assertEqual(scoped["count"], 1)
        job = scoped["jobs"][0]
        self.assertEqual((job["job_id"], job["status"], job["recorded_status"]), (name, "stale", "running"))
        self.assertEqual(self.call("status", job_id=name)["desktop_url"], URL)
        self.assertNotIn("command", job)
        self.assertEqual(before, path.read_bytes())
        response = self.client.request("tools/call", {"name": "codex_cancel", "arguments": {"job_id": name}})
        self.assertEqual(response["error"]["code"], -32602)
        self.assertIn("Unknown job_id", response["error"]["message"])
        self.assertEqual(before, path.read_bytes())
