import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import job_insights


class JobInsightsTests(unittest.TestCase):
    def test_desktop_link_accepts_persistent_safe_ids_only(self):
        sid = "01234567-89ab-4cde-8f01-23456789abcd"
        self.assertEqual(job_insights.desktop_url(sid), f"codex://threads/{sid}")
        self.assertEqual(job_insights.desktop_url(sid, True), "")
        self.assertEqual(job_insights.desktop_url("bad/path"), "")

    def test_missing_running_pid_is_stale(self):
        value = job_insights.insights([{"job_id": "old", "status": "running", "pid": 2147483647,
                                        "session_id": "01234567-89ab-4cde-8f01-23456789abcd"}])["old"]
        self.assertEqual(value["effective_status"], "stale")
        self.assertIn("进程", value["status_reason"])

    def test_live_pid_is_not_called_stale(self):
        value = job_insights.insights([{"job_id": "here", "status": "running", "pid": os.getpid()}])["here"]
        self.assertNotEqual(value["effective_status"], "stale")

    def test_cli_returns_machine_readable_result(self):
        script = Path(job_insights.__file__)
        payload = json.dumps({"jobs": [{"job_id": "old", "status": "running", "pid": 2147483647}]})
        result = subprocess.run([sys.executable, str(script)], input=payload, text=True, encoding="utf-8",
                                capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["jobs"]["old"]["effective_status"], "stale")

    def test_completion_state_only_accepts_codex_session_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sessions"
            root.mkdir()
            item = root / "rollout.jsonl"
            item.write_text(json.dumps({"type": "event_msg", "payload": {"type": "task_complete"}}) + "\n", encoding="utf-8")
            self.assertEqual(job_insights._completion_state(str(item), root), ("completed", "子 Agent 本轮已结束"))
            outside = Path(tmp) / "outside.jsonl"
            outside.write_text(item.read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual(job_insights._completion_state(str(outside), root)[0], "unknown")


    def test_windows_pid_reuse_and_permission_uncertainty(self):
        job = {"job_id": "old", "pid": 984, "started_at": "2020-01-01T00:00:00+00:00", "status": "running"}
        with patch.object(job_insights.os, "name", "nt"):
            with patch.object(job_insights, "_windows_process_created_at", return_value=(1700000000, "alive")):
                self.assertEqual(job_insights._process_state(job["pid"], job["started_at"])[0], "reused")
            with patch.object(job_insights, "_windows_process_created_at", return_value=(None, "unknown")):
                self.assertEqual(job_insights._process_state(job["pid"], job["started_at"])[0], "unknown")

    def test_recursive_family_replay_and_ephemeral_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / "sessions").mkdir()
            ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(4)]
            db = sqlite3.connect(home / "state_5.sqlite")
            try:
                db.execute("CREATE TABLE threads (id, model, reasoning_effort, agent_nickname, agent_role, source, rollout_path)")
                db.execute("CREATE TABLE thread_spawn_edges (parent_thread_id, child_thread_id, status)")
                for i, sid in enumerate(ids):
                    rollout = home / "sessions" / (sid + ".jsonl")
                    event = {"type": "event_msg", "payload": {"type": "task_complete" if i == 1 else "turn_aborted"}}
                    rollout.write_text(json.dumps(event), encoding="utf-8")
                    source = {"subagent": {"thread_spawn": {"agent_path": "/root/tester"}}}
                    db.execute("INSERT INTO threads VALUES(?,?,?,?,?,?,?)",
                               (sid, "gpt-6.3-astra", "high", f"agent-{i}", "", json.dumps(source), str(rollout)))
                db.executemany("INSERT INTO thread_spawn_edges VALUES(?,?,?)",
                               [(ids[0], ids[1], "open"), (ids[1], ids[2], "open")])
                db.commit()
            finally:
                db.close()
            with patch.object(job_insights, "codex_home", return_value=home):
                records = job_insights.insights([{"job_id": "primary", "session_id": ids[0]},
                                                 {"job_id": "private", "session_id": ids[0], "ephemeral": True}])
            self.assertEqual(records["private"]["agents"], [])
            self.assertEqual(records["private"]["desktop_url"], "")
            agents = records["primary"]["agents"]
            self.assertEqual([(a["depth"], a["role"], a["status"]) for a in agents],
                             [(1, "tester", "completed"), (2, "tester", "cancelled")])
            self.assertEqual(agents[1]["parent_id"], ids[1])
            self.assertEqual(agents[0]["desktop_url"], "codex://threads/" + ids[1])
