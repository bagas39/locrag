# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(REPO_ROOT / "src")


def _embed_text(text: str) -> list[float]:
    low = text.lower()
    return [
        float(low.count("auth") + low.count("token") + 0.1),
        float(low.count("invoice") + low.count("tax") + 0.1),
        float(low.count("cache") + low.count("redis") + 0.1),
        1.0,
    ]


class _MockProviderHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/api/tags":
            body = {"models": [{"name": "nomic-embed-text"}, {"name": "qwen2.5-coder"}]}
        elif self.path == "/v1/models":
            body = {"data": [{"id": "text-embed-v1"}, {"id": "local-coder"}]}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if self.path == "/api/embed":
            inp = payload.get("input", [])
            items = inp if isinstance(inp, list) else [inp]
            body = {"embeddings": [_embed_text(x) for x in items]}
        elif self.path == "/api/generate":
            body = {"response": "Verified in src/auth.py lines 1-6."}
        elif self.path == "/v1/embeddings":
            inp = payload.get("input", [])
            items = inp if isinstance(inp, list) else [inp]
            body = {
                "data": [{"index": i, "embedding": _embed_text(x)} for i, x in enumerate(items)]
            }
        elif self.path == "/v1/chat/completions":
            body = {"choices": [{"message": {"content": "Handled via OpenAI-compat endpoint."}}]}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TestSearchAndCli(unittest.TestCase):
    def _run_cli(self, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "locrag", *args],
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def _create_sample_repo(self, root: Path):
        (root / "src").mkdir()
        (root / "src" / "auth.py").write_text(
            "def verify_auth_token(token: str) -> bool:\n"
            "    if not token:\n"
            "        return False\n"
            "    return token.startswith('ok_')\n",
            encoding="utf-8",
        )
        (root / "src" / "billing.py").write_text(
            "from src.auth import verify_auth_token\n\n"
            "def calculate_invoice_tax(amount: float, token: str) -> float:\n"
            "    if not verify_auth_token(token):\n"
            "        raise ValueError('unauthorized')\n"
            "    return amount * 0.11\n",
            encoding="utf-8",
        )
        # Add a >260 line file to test --max-lines guard
        lines = ["class GiantService:"]
        for i in range(1, 30):
            lines.append(f"    def step_{i}(self):")
            lines.extend([f"        v_{k} = {k}" for k in range(10)])
        (root / "src" / "giant.py").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_zero_ollama_cli_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root)
            cfg_file = Path(tmp) / "global_cfg.json"

            env = os.environ.copy()
            env["PYTHONPATH"] = SRC_DIR
            env["LOCRAG_CONFIG_PATH"] = str(cfg_file)
            env["LOCRAG_NO_STATS"] = "1"

            r_setup = self._run_cli(["setup", "--provider", "none", "--non-interactive"], env)
            self.assertEqual(r_setup.returncode, 0, r_setup.stderr)
            self.assertTrue(cfg_file.is_file())

            r_scan = self._run_cli(["scan", "--path", str(root)], env)
            self.assertEqual(r_scan.returncode, 0, r_scan.stderr)
            self.assertIn("3 active text files", r_scan.stdout)

            r_out = self._run_cli(["outline", "src/auth.py", "--path", str(root)], env)
            self.assertEqual(r_out.returncode, 0, r_out.stderr)
            self.assertIn("verify_auth_token", r_out.stdout)

            r_get_sym = self._run_cli(["get", "auth.py", "--symbol", "verify_auth_token", "--raw", "--path", str(root)], env)
            self.assertEqual(r_get_sym.returncode, 0, r_get_sym.stderr)
            self.assertTrue(r_get_sym.stdout.startswith("def verify_auth_token"))

            r_get_shorthand = self._run_cli(["get", "src/billing.py:3-6", "--path", str(root)], env)
            self.assertEqual(r_get_shorthand.returncode, 0, r_get_shorthand.stderr)
            self.assertIn("calculate_invoice_tax", r_get_shorthand.stdout)

            r_get_fallback = self._run_cli(["get", "billing.py", "--symbol", "unauthorized", "--path", str(root)], env)
            self.assertEqual(r_get_fallback.returncode, 0, r_get_fallback.stderr)
            self.assertIn("Word-match fallback", r_get_fallback.stdout)

            r_guard = self._run_cli(["get", "giant.py", "--symbol", "GiantService", "--path", str(root)], env)
            self.assertEqual(r_guard.returncode, 0, r_guard.stderr)
            self.assertIn("exceeds limit 250", r_guard.stdout)

            r_refs = self._run_cli(["refs", "verify_auth_token", "--path", str(root)], env)
            self.assertEqual(r_refs.returncode, 0, r_refs.stderr)
            self.assertIn("calculate_invoice_tax", r_refs.stdout)

            r_kw = self._run_cli(["search", "invoice tax", "--mode", "keyword", "--compact", "--path", str(root)], env)
            self.assertEqual(r_kw.returncode, 0, r_kw.stderr)
            self.assertIn("billing.py", r_kw.stdout)

            r_stat = self._run_cli(["status", "--path", str(root)], env)
            self.assertEqual(r_stat.returncode, 0, r_stat.stderr)
            self.assertIn("DISABLED", r_stat.stdout)

            r_bench = self._run_cli(["bench", "--path", str(root)], env)
            self.assertEqual(r_bench.returncode, 0, r_bench.stderr)
            self.assertIn("Total across workflow", r_bench.stdout)

    def test_mocked_ollama_and_openai_compat_end_to_end(self):
        server = HTTPServer(("127.0.0.1", 0), _MockProviderHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "repo"
                root.mkdir()
                self._create_sample_repo(root)
                cfg_file = Path(tmp) / "global_cfg.json"

                env = os.environ.copy()
                env["PYTHONPATH"] = SRC_DIR
                env["LOCRAG_CONFIG_PATH"] = str(cfg_file)

                # 1. Ollama provider end-to-end
                r_set1 = self._run_cli(
                    ["setup", "--provider", "ollama", "--ollama-url", f"http://127.0.0.1:{port}", "--non-interactive"],
                    env,
                )
                self.assertEqual(r_set1.returncode, 0, r_set1.stderr)

                r_idx1 = self._run_cli(["index", "--path", str(root)], env)
                self.assertEqual(r_idx1.returncode, 0, r_idx1.stderr)
                self.assertIn("[OK] Indexed", r_idx1.stdout)

                r_srch1 = self._run_cli(["search", "verify auth token", "--mode", "hybrid", "--path", str(root)], env)
                self.assertEqual(r_srch1.returncode, 0, r_srch1.stderr)
                self.assertIn("HYBRID", r_srch1.stdout)
                self.assertIn("auth.py", r_srch1.stdout)

                r_ask1 = self._run_cli(["ask", "how are tokens verified?", "--path", str(root)], env)
                self.assertEqual(r_ask1.returncode, 0, r_ask1.stderr)
                self.assertIn("Verified in src/auth.py", r_ask1.stdout)

                # 2. Switch to OpenAI-compatible provider -> auto re-index + hybrid search + ask
                r_set2 = self._run_cli(
                    [
                        "setup",
                        "--provider",
                        "openai-compat",
                        "--openai-base-url",
                        f"http://127.0.0.1:{port}/v1",
                        "--openai-embed-model",
                        "text-embed-v1",
                        "--non-interactive",
                    ],
                    env,
                )
                self.assertEqual(r_set2.returncode, 0, r_set2.stderr)

                r_srch2 = self._run_cli(["search", "invoice tax", "--mode", "hybrid", "--path", str(root)], env)
                self.assertEqual(r_srch2.returncode, 0, r_srch2.stderr)
                self.assertIn("billing.py", r_srch2.stdout)

                r_ask2 = self._run_cli(["ask", "where is tax calculated?", "--path", str(root)], env)
                self.assertEqual(r_ask2.returncode, 0, r_ask2.stderr)
                self.assertIn("OpenAI-compat", r_ask2.stdout)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
