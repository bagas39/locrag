# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
import os
from pathlib import Path
import tempfile
import unittest

from locrag.config import GlobalConfig, ProjectConfig, validate_project_dir
from locrag.indexer import collect_project_files, find_stale_files_fast, sync_index


class TestConfigAndIndexer(unittest.TestCase):
    def test_gitignore_binary_and_lockfile_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".gitignore").write_text("ignored_dir/\n*.log\n!keep.log\n", encoding="utf-8")
            (root / ".git" / "info").mkdir(parents=True)
            (root / ".git" / "info" / "exclude").write_text("local_only/\n", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
            (root / "cli" / "lib").mkdir(parents=True)
            (root / "cli" / "lib" / "helper.mjs").write_text("export const ok = true;\n", encoding="utf-8")
            (root / "ignored_dir").mkdir()
            (root / "ignored_dir" / "secret.py").write_text("x = 1\n", encoding="utf-8")
            (root / "local_only").mkdir()
            (root / "local_only" / "notes.py").write_text("y = 2\n", encoding="utf-8")
            (root / "debug.log").write_text("err\n", encoding="utf-8")
            (root / "keep.log").write_text("ok\n", encoding="utf-8")
            (root / "package-lock.json").write_text("{}\n", encoding="utf-8")
            (root / "bin.dat").write_bytes(b"\x00\x01\x02\x03")

            cfg = ProjectConfig(str(root))
            rels = [rel for _, rel in collect_project_files(str(root), cfg)]
            self.assertIn("src/app.py", rels)
            self.assertIn("cli/lib/helper.mjs", rels)
            self.assertIn("keep.log", rels)
            self.assertNotIn("ignored_dir/secret.py", rels)
            self.assertNotIn("local_only/notes.py", rels)
            self.assertNotIn("debug.log", rels)
            self.assertNotIn("package-lock.json", rels)
            self.assertNotIn("bin.dat", rels)

    def test_global_config_persistence_and_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "locrag_cfg.json"
            old = os.environ.get("LOCRAG_CONFIG_PATH")
            old_prov = os.environ.get("LOCRAG_PROVIDER")
            try:
                os.environ["LOCRAG_CONFIG_PATH"] = str(cfg_path)
                os.environ.pop("LOCRAG_PROVIDER", None)
                cfg = GlobalConfig(provider="openai-compat", openai_base_url="http://127.0.0.1:9999/v1")
                cfg.save()

                loaded = GlobalConfig.load()
                self.assertEqual(loaded.provider, "openai-compat")
                self.assertEqual(loaded.openai_base_url, "http://127.0.0.1:9999/v1")

                os.environ["LOCRAG_PROVIDER"] = "none"
                overridden = GlobalConfig.load()
                self.assertEqual(overridden.provider, "none")
            finally:
                if old is None:
                    os.environ.pop("LOCRAG_CONFIG_PATH", None)
                else:
                    os.environ["LOCRAG_CONFIG_PATH"] = old
                if old_prov is None:
                    os.environ.pop("LOCRAG_PROVIDER", None)
                else:
                    os.environ["LOCRAG_PROVIDER"] = old_prov

    def test_validate_project_dir_rejects_home(self):
        with self.assertRaises(SystemExit):
            validate_project_dir(str(Path.home()))

    def test_keyword_only_sync_and_stale_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_py = root / "app.py"
            app_py.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")

            db, changed, _logs = sync_index(
                str(root),
                keyword_only=True,
                quiet_if_clean=True,
                log_stream=None,
            )
            try:
                self.assertEqual(changed, 1)
                files_cnt, chunks_cnt, syms_cnt = db.get_stats()
                self.assertEqual((files_cnt, chunks_cnt, syms_cnt), (1, 1, 1))

                app_py.write_text("def greet():\n    return 'updated_value_here'\n", encoding="utf-8")
                os.utime(app_py, (os.path.getatime(app_py), os.path.getmtime(app_py) + 2.0))
                cfg = ProjectConfig(str(root))
                stale, deleted, _ = find_stale_files_fast(str(root), cfg, db)
                self.assertEqual(len(stale), 1)
                self.assertEqual(len(deleted), 0)
            finally:
                db.close()

    def test_two_layer_sync_saves_layer1_when_provider_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "mod.py").write_text("def compute_tax(v: float) -> float:\n    return v * 0.1\n", encoding="utf-8")
            off_cfg = GlobalConfig(provider="ollama", ollama_url="http://127.0.0.1:1")

            db, changed, logs = sync_index(
                str(root),
                if_online=True,
                quiet_if_clean=False,
                global_cfg=off_cfg,
                log_stream=None,
            )
            try:
                self.assertGreaterEqual(changed, 1)
                self.assertEqual(db.get_stats(), (1, 1, 1))
                self.assertEqual(len(db.get_chunks_missing_embeddings()), 1)
                self.assertTrue(any("pending embeddings" in line for line in logs))
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
