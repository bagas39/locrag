# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from locrag.stats import load_stats

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(REPO_ROOT / "src")


class TestStats(unittest.TestCase):
    def _run_cli(self, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "locrag", *args],
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_stats_recording_opt_out_reset_and_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            repo.mkdir()
            (repo / "app.py").write_text(
                "\n".join(f"def fn_{i}():\n    return {i}" for i in range(40)) + "\n",
                encoding="utf-8",
            )
            stats_file = tmp_path / "stats.json"
            cfg_file = tmp_path / "config.json"
            cfg_file.write_text('{"provider": "none"}\n', encoding="utf-8")

            env = os.environ.copy()
            env["PYTHONPATH"] = SRC_DIR
            env["LOCRAG_CONFIG_PATH"] = str(cfg_file)
            env["LOCRAG_STATS_PATH"] = str(stats_file)
            env.pop("LOCRAG_NO_STATS", None)

            self.assertEqual(self._run_cli(["scan", "--path", str(repo)], env).returncode, 0)
            self.assertEqual(self._run_cli(["outline", "app.py", "--path", str(repo)], env).returncode, 0)
            self.assertEqual(
                self._run_cli(["get", "app.py", "--symbol", "fn_1", "--raw", "--path", str(repo)], env).returncode,
                0,
            )
            self.assertEqual(self._run_cli(["refs", "fn_1", "--path", str(repo)], env).returncode, 0)
            self.assertEqual(
                self._run_cli(["search", "fn_1", "--mode", "keyword", "--compact", "--path", str(repo)], env).returncode,
                0,
            )

            data = load_stats(stats_file)
            self.assertEqual(data["total_queries"], 5)
            self.assertGreater(data["total_saved_tokens"], 0)
            for cmd in ("scan", "outline", "get", "refs", "search"):
                self.assertEqual(data["by_command"][cmd]["queries"], 1)

            r_card = self._run_cli(["stats"], env)
            self.assertEqual(r_card.returncode, 0, r_card.stderr)
            self.assertIn("locrag stats (local savings)", r_card.stdout)
            self.assertIn("$0.00 (local)", r_card.stdout)

            r_json = self._run_cli(["stats", "--json"], env)
            self.assertEqual(r_json.returncode, 0, r_json.stderr)
            parsed = json.loads(r_json.stdout)
            self.assertEqual(parsed["total_queries"], 5)

            # Verify LOCRAG_NO_STATS=1 does not increment stats
            env_disabled = env.copy()
            env_disabled["LOCRAG_NO_STATS"] = "1"
            self.assertEqual(self._run_cli(["scan", "--path", str(repo)], env_disabled).returncode, 0)
            self.assertEqual(load_stats(stats_file)["total_queries"], 5)

            # Verify MCP locrag_stats tool
            mcp_reqs = "\n".join([
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "locrag_stats", "arguments": {}}}),
            ]) + "\n"
            r_mcp = subprocess.run(
                [sys.executable, "-m", "locrag", "mcp"],
                input=mcp_reqs,
                text=True,
                capture_output=True,
                env=env,
                check=False,
            )
            self.assertEqual(r_mcp.returncode, 0, r_mcp.stderr)
            mcp_lines = [json.loads(ln) for ln in r_mcp.stdout.splitlines() if ln.strip()]
            self.assertIn("locrag stats (local savings)", mcp_lines[1]["result"]["content"][0]["text"])

            # Verify --reset clears stats
            r_reset = self._run_cli(["stats", "--reset"], env)
            self.assertEqual(r_reset.returncode, 0, r_reset.stderr)
            self.assertFalse(stats_file.exists())


if __name__ == "__main__":
    unittest.main()
