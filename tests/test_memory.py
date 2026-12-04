"""Unit tests for agent-long-memory (CLI, core, skill scripts, sync, and MCP server)."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "sync"))


class TestAgentLongMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_a = self.tmp_path / "node_a.db"
        self.db_b = self.tmp_path / "node_b.db"
        self.env_a = os.environ.copy()
        self.env_a["AGENT_MEMORY_DB"] = str(self.db_a)
        self.env_a["PYTHONIOENCODING"] = "utf-8"

    def tearDown(self):
        self.tmp.cleanup()

    def _run_cli(self, args, env=None):
        return subprocess.run(
            [sys.executable, "-m", "long_memory", *args],
            cwd=str(REPO_ROOT),
            env=env or self.env_a,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )

    def test_trigram_fts_and_multiword_search(self):
        self._run_cli(["init"])
        conn = sqlite3.connect(self.db_a)
        fts_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='memories_fts'").fetchone()[0]
        conn.close()
        self.assertIn("trigram", fts_sql)

        self._run_cli([
            "remember", "config", "NAS定时同步配置",
            "通过SSH密钥每分钟合并桌面端和NAS记忆库",
            "--source", "codex", "--importance", "4", "--tags", "nas,sync",
        ])
        res = self._run_cli(["search", "NAS 同步", "--limit", "5"])
        self.assertIn("NAS定时同步配置", res.stdout)

    def test_unified_hash_and_skill_scripts(self):
        self._run_cli(["init"])
        self._run_cli(["remember", "error", "HashTest", "Unified SHA256 content", "--source", "antigravity"])
        r_skill = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "skills/long-term-memory/scripts/remember_memory.py"),
                "HashTest",
                "Unified SHA256 content",
                "--classification", "error",
                "--db", str(self.db_a),
            ],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        # Skill script should find and update the exact same row (id=1) instead of inserting id=2
        self.assertEqual(r_skill.stdout.strip(), "1")

        r_q = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "skills/long-term-memory/scripts/query_memory.py"),
                "Unified SHA256",
                "--db", str(self.db_a),
            ],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        rows = json.loads(r_q.stdout)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 1)

    def test_pii_redaction_and_soft_archive(self):
        self._run_cli(["init"])
        self._run_cli([
            "remember", "config", "SecretRedaction",
            "api key is sk-1234567890abcdefghij123456 and ghp_1234567890abcdefghij1234",
        ])
        conn = sqlite3.connect(self.db_a)
        row = conn.execute("SELECT id, content FROM memories WHERE topic='SecretRedaction'").fetchone()
        conn.close()
        self.assertNotIn("sk-123456", row[1])
        self.assertNotIn("ghp_123456", row[1])
        self.assertIn("[REDACTED-API-KEY]", row[1])
        self.assertIn("[REDACTED-TOKEN]", row[1])

        self._run_cli(["archive", str(row[0])])
        res_default = self._run_cli(["search", "SecretRedaction"])
        self.assertIn("没有找到", res_default.stdout)
        res_all = self._run_cli(["search", "SecretRedaction", "--include-archived"])
        self.assertIn("SecretRedaction", res_all.stdout)

    def test_two_node_sync_merge_convergence(self):
        import memory_sync_core as msc

        self._run_cli(["init"])
        self._run_cli(["remember", "decision", "NodeA", "Decision from node A", "--source", "codex"])

        env_b = self.env_a.copy()
        env_b["AGENT_MEMORY_DB"] = str(self.db_b)
        self._run_cli(["init"], env=env_b)
        self._run_cli(["remember", "project", "NodeB", "Project note from node B", "--source", "claude"], env=env_b)

        snap_a = msc.export_snapshot(self.db_a)
        snap_b = msc.export_snapshot(self.db_b)
        msc.merge_snapshot(self.db_a, snap_b, "node_b")
        msc.merge_snapshot(self.db_b, snap_a, "node_a")

        sum_a = msc.export_snapshot(self.db_a)["summary"]
        sum_b = msc.export_snapshot(self.db_b)["summary"]
        self.assertEqual(sum_a["unique_memories"], 2)
        self.assertEqual(sum_a["content_digest"], sum_b["content_digest"])
        self.assertEqual(sum_a["memory_state_digest"], sum_b["memory_state_digest"])

    def test_mcp_server_stdio_roundtrip(self):
        self._run_cli(["init"])
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {
                    "name": "memory_remember",
                    "arguments": {"category": "knowledge", "topic": "MCP_Test", "content": "MCP stdio works", "source": "claude"},
                },
            },
            {
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "memory_search", "arguments": {"query": "MCP stdio"}},
            },
            {
                "jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "memory_stats", "arguments": {}},
            },
            {
                "jsonrpc": "2.0", "id": 6, "method": "tools/call",
                "params": {"name": "memory_archive", "arguments": {"memory_id": 1}},
            },
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "mcp_server.py"), "--db", str(self.db_a)],
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(len(responses), 6)
        tools = [t["name"] for t in responses[1]["result"]["tools"]]
        self.assertIn("memory_search", tools)
        self.assertIn("memory_remember", tools)
        search_data = json.loads(responses[3]["result"]["content"][0]["text"])
        self.assertEqual(search_data["count"], 1)
        self.assertEqual(search_data["results"][0]["topic"], "MCP_Test")
        stats_data = json.loads(responses[4]["result"]["content"][0]["text"])
        self.assertEqual(stats_data["active"], 1)
        arch_data = json.loads(responses[5]["result"]["content"][0]["text"])
        self.assertTrue(arch_data["ok"])


if __name__ == "__main__":
    unittest.main()
