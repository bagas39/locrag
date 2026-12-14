# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from locrag.hooks import handle_pre_read


class TestHooks(unittest.TestCase):
    def _make_big_file(self, path: Path, lines: int = 200):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(f"x_{i} = {i}" for i in range(lines)) + "\n", encoding="utf-8")

    def test_antigravity_and_claude_pre_read_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".locrag").mkdir()
            big = root / "src" / "big.py"
            small = root / "src" / "small.py"
            self._make_big_file(big, 200)
            self._make_big_file(small, 40)

            # Antigravity >150 lines without slice -> deny
            res_ag = handle_pre_read({
                "workspacePaths": [str(root)],
                "cwd": str(root),
                "toolCall": {"args": {"Path": str(big)}},
            })
            self.assertEqual(res_ag["decision"], "deny")
            self.assertIn("locrag", res_ag["reason"])

            # Antigravity <=150 line slice -> allow
            res_ag_slice = handle_pre_read({
                "workspacePaths": [str(root)],
                "cwd": str(root),
                "toolCall": {"args": {"Path": str(big), "StartLine": 10, "EndLine": 50}},
            })
            self.assertEqual(res_ag_slice["decision"], "allow")

            # Claude Code >150 lines without limit -> hookSpecificOutput deny
            res_cc = handle_pre_read({
                "hook_event_name": "PreToolUse",
                "cwd": str(root),
                "tool_input": {"file_path": str(big)},
            })
            self.assertEqual(res_cc["hookSpecificOutput"]["permissionDecision"], "deny")

            # Claude Code small file -> {} (allow)
            res_cc_small = handle_pre_read({
                "hook_event_name": "PreToolUse",
                "cwd": str(root),
                "tool_input": {"file_path": str(small)},
            })
            self.assertEqual(res_cc_small, {})

            # Claude Code sliced <=150 -> {} (allow)
            res_cc_slice = handle_pre_read({
                "hook_event_name": "PreToolUse",
                "cwd": str(root),
                "tool_input": {"file_path": str(big), "offset": 1, "limit": 80},
            })
            self.assertEqual(res_cc_slice, {})

    def test_legacy_rag_workspace_and_invalid_json_fail_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".rag").mkdir()
            big = root / "legacy.py"
            self._make_big_file(big, 180)
            res = handle_pre_read({
                "cwd": str(root),
                "toolCall": {"args": {"Path": str(big)}},
            })
            self.assertEqual(res["decision"], "deny")

        repo_src = str(Path(__file__).resolve().parent.parent / "src")
        env = os.environ.copy()
        env["PYTHONPATH"] = repo_src
        proc = subprocess.run(
            [sys.executable, "-m", "locrag", "hook", "pre-read"],
            input="{broken json",
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout), {"decision": "allow"})


if __name__ == "__main__":
    unittest.main()
