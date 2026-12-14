# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(REPO_ROOT / "src")
LAUNCHER_MJS = str(REPO_ROOT / ".claude-plugin" / "mcp-launcher.mjs")


class TestMcpServer(unittest.TestCase):
    def _exercise_server(self, cmd: list[str], extra_env: dict[str, str]):
        env = os.environ.copy()
        env.update(extra_env)
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "locrag_scan", "arguments": {"path": str(REPO_ROOT)}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "locrag_outline",
                    "arguments": {"path": str(REPO_ROOT), "target": "src/locrag/vectors.py"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "locrag_get",
                    "arguments": {
                        "path": str(REPO_ROOT),
                        "target": "src/locrag/vectors.py",
                        "symbols": ["has_numpy", "pack_vector"],
                        "raw": True,
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "locrag_refs",
                    "arguments": {"path": str(REPO_ROOT), "symbol": "has_numpy", "dir": "src/locrag"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "locrag_search",
                    "arguments": {
                        "path": str(REPO_ROOT),
                        "query": "cosine_similarities",
                        "mode": "keyword",
                        "compact": True,
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "locrag_status", "arguments": {"path": str(REPO_ROOT)}},
            },
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "locrag_map", "arguments": {"path": str(REPO_ROOT), "dir": "src/locrag"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "locrag_find", "arguments": {"path": str(REPO_ROOT), "symbol": "has_numpy", "dir": "src/locrag"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "locrag_context", "arguments": {"path": str(REPO_ROOT), "task": "cosine_similarities", "mode": "keyword", "dir": "src/locrag"}},
            },
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            cmd,
            input=stdin_payload,
            text=True,
            capture_output=True,
            env=env,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        by_id = {r["id"]: r for r in responses}
        self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "locrag")
        tool_names = [t["name"] for t in by_id[2]["result"]["tools"]]
        self.assertEqual(len(tool_names), 12)
        self.assertIn("locrag_scan", tool_names)
        self.assertIn("locrag_get", tool_names)
        self.assertIn("locrag_context", tool_names)
        self.assertIn("locrag_dupes", tool_names)
        self.assertIn("locrag_map", tool_names)
        self.assertIn("locrag_find", tool_names)
        for req_id in range(3, 12):
            res = by_id[req_id]["result"]
            self.assertFalse(res["isError"], res)
            self.assertTrue(len(res["content"][0]["text"]) > 0)
        self.assertIn("def has_numpy()", by_id[5]["result"]["content"][0]["text"])
        self.assertIn("def pack_vector(", by_id[5]["result"]["content"][0]["text"])
        self.assertIn("vectors.py", by_id[10]["result"]["content"][0]["text"])

    def test_python_mcp_module(self):
        self._exercise_server(
            [sys.executable, "-m", "locrag", "mcp"],
            {"PYTHONPATH": SRC_DIR, "LOCRAG_PROVIDER": "none", "LOCRAG_NO_STATS": "1"},
        )

    def test_node_mcp_launcher(self):
        self._exercise_server(
            ["node", LAUNCHER_MJS],
            {"LOCRAG_PROVIDER": "none", "LOCRAG_NO_STATS": "1"},
        )


if __name__ == "__main__":
    unittest.main()
