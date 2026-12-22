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

REQUIRED_ANNOTATION_KEYS = (
    "title",
    "readOnlyHint",
    "destructiveHint",
    "idempotentHint",
    "openWorldHint",
)


class TestMcpServer(unittest.TestCase):
    def _exercise_server(self, cmd: list[str], extra_env: dict[str, str], protocol_version: str = "2024-11-05"):
        env = os.environ.copy()
        env.update(extra_env)
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": protocol_version, "capabilities": {}, "clientInfo": {"name": "test"}},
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
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "locrag_stats", "arguments": {"as_json": True}},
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
        self.assertEqual(by_id[1]["result"]["protocolVersion"], protocol_version)

        tools_by_name = {t["name"]: t for t in by_id[2]["result"]["tools"]}
        self.assertEqual(len(tools_by_name), 12)
        for tool_name, tool in tools_by_name.items():
            self.assertTrue(tool.get("title"), f"{tool_name} missing title")
            self.assertTrue(len(tool.get("description", "")) > 40, f"{tool_name} description too short")
            ann = tool.get("annotations", {})
            for key in REQUIRED_ANNOTATION_KEYS:
                self.assertIn(key, ann, f"{tool_name} missing annotation {key}")
            out_schema = tool.get("outputSchema", {})
            self.assertEqual(out_schema.get("type"), "object", f"{tool_name} missing outputSchema object")
            self.assertTrue(out_schema.get("required"), f"{tool_name} missing outputSchema required")

        for ro_tool in ("locrag_outline", "locrag_get", "locrag_refs", "locrag_dupes", "locrag_map", "locrag_find", "locrag_status"):
            self.assertTrue(tools_by_name[ro_tool]["annotations"]["readOnlyHint"], ro_tool)
            self.assertFalse(tools_by_name[ro_tool]["annotations"]["destructiveHint"], ro_tool)
        self.assertTrue(tools_by_name["locrag_stats"]["annotations"]["destructiveHint"])
        self.assertFalse(tools_by_name["locrag_stats"]["annotations"]["idempotentHint"])

        call_tool_names = {
            3: "locrag_scan",
            4: "locrag_outline",
            5: "locrag_get",
            6: "locrag_refs",
            7: "locrag_search",
            8: "locrag_status",
            9: "locrag_map",
            10: "locrag_find",
            11: "locrag_context",
            12: "locrag_stats",
        }
        for req_id, tool_name in call_tool_names.items():
            res = by_id[req_id]["result"]
            self.assertFalse(res["isError"], res)
            self.assertTrue(len(res["content"][0]["text"]) > 0)
            structured = res.get("structuredContent")
            self.assertIsInstance(structured, dict, f"{tool_name} missing structuredContent")
            for req_key in tools_by_name[tool_name]["outputSchema"]["required"]:
                self.assertIn(req_key, structured, f"{tool_name} structuredContent missing {req_key}")
        self.assertIn("def has_numpy()", by_id[5]["result"]["content"][0]["text"])
        self.assertIn("def pack_vector(", by_id[5]["result"]["content"][0]["text"])
        self.assertIn("vectors.py", by_id[10]["result"]["content"][0]["text"])

    def test_python_mcp_module(self):
        self._exercise_server(
            [sys.executable, "-m", "locrag", "mcp"],
            {"PYTHONPATH": SRC_DIR, "LOCRAG_PROVIDER": "none", "LOCRAG_NO_STATS": "1"},
            protocol_version="2024-11-05",
        )

    def test_python_mcp_protocol_2025_06_18(self):
        self._exercise_server(
            [sys.executable, "-m", "locrag", "mcp"],
            {"PYTHONPATH": SRC_DIR, "LOCRAG_PROVIDER": "none", "LOCRAG_NO_STATS": "1"},
            protocol_version="2025-06-18",
        )

    def test_node_mcp_launcher(self):
        self._exercise_server(
            ["node", LAUNCHER_MJS],
            {"LOCRAG_PROVIDER": "none", "LOCRAG_NO_STATS": "1"},
            protocol_version="2025-06-18",
        )


if __name__ == "__main__":
    unittest.main()
