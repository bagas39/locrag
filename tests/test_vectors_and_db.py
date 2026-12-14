# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
from pathlib import Path
import tempfile
import unittest

from locrag.config import resolve_storage_dir
from locrag.db import CodebaseDatabase
import locrag.vectors as vectors


class TestVectorsAndDb(unittest.TestCase):
    def test_pure_python_and_numpy_vector_parity(self):
        orig_np = vectors.np
        sample_vecs = [
            [1.0, 0.0, 0.0, 0.5],
            [0.0, 1.0, 0.0, 0.0],
            [0.2, 0.8, 0.1, 0.0],
        ]
        query = [0.9, 0.1, 0.0, 0.4]

        try:
            # Force pure-Python path
            vectors.np = None
            self.assertFalse(vectors.has_numpy())
            blobs_py = [vectors.pack_vector(v) for v in sample_vecs] + [b""]
            scores_py = vectors.cosine_similarities(blobs_py, query)
            self.assertEqual(len(scores_py), 4)
            self.assertGreater(scores_py[0], scores_py[2])
            self.assertGreater(scores_py[2], scores_py[1])
            self.assertEqual(scores_py[3], 0.0)
            self.assertTrue(vectors.is_zero_blob(b""))
            self.assertTrue(vectors.is_zero_blob(vectors.pack_vector([0.0, 0.0, 0.0])))
            self.assertFalse(vectors.is_zero_blob(blobs_py[0]))

            # Compare with NumPy if available in this environment
            if orig_np is not None:
                vectors.np = orig_np
                scores_np = vectors.cosine_similarities(blobs_py, query)
                for a, b in zip(scores_py, scores_np):
                    self.assertAlmostEqual(a, b, places=5)
        finally:
            vectors.np = orig_np

    def test_dynamic_dimensions_and_keyword_only_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / ".locrag" / "codebase.db"
            with CodebaseDatabase(str(db_path)) as db:
                for dim_idx, dim in enumerate((384, 768, 1536), 1):
                    vec = [0.0] * dim
                    vec[0] = 1.0
                    db.insert_file(
                        f"file_{dim}.py",
                        f"hash_{dim}",
                        float(dim_idx),
                        100,
                        [
                            {
                                "start_line": 1,
                                "end_line": 10,
                                "symbol": f"fn_{dim}",
                                "content": f"def fn_{dim}():\n    return auth_token_check()\n",
                                "embedding": vec,
                            }
                        ],
                        [],
                    )

                db.insert_file(
                    "kw_only.py",
                    "hash_kw",
                    4.0,
                    50,
                    [
                        {
                            "start_line": 1,
                            "end_line": 5,
                            "symbol": "kw_fn",
                            "content": "def kw_fn():\n    return auth_token_check()\n",
                            "embedding": b"",
                        }
                    ],
                    [],
                )

                total, non_zero = db.count_vector_stats()
                self.assertEqual(total, 4)
                self.assertEqual(non_zero, 3)

                fts = db.search_keyword("auth_token_check", limit=10)
                self.assertEqual(len(fts), 4)

                missing = db.get_chunks_missing_embeddings()
                self.assertEqual(len(missing), 1)
                self.assertEqual(missing[0]["symbol"], "kw_fn")
                db.update_chunk_embeddings([(missing[0]["id"], vectors.pack_vector([0.0, 1.0, 0.0, 0.0]))])
                self.assertEqual(len(db.get_chunks_missing_embeddings()), 0)

    def test_average_and_pairwise_cosine(self):
        b1 = vectors.pack_vector([1.0, 0.0, 0.0, 0.0])
        b2 = vectors.pack_vector([0.98, 0.1, 0.0, 0.0])
        b3 = vectors.pack_vector([0.0, 1.0, 0.0, 0.0])
        avg = vectors.average_unit_vectors([b1, b2])
        self.assertGreater(avg[0], 0.99)
        pairs = vectors.pairwise_cosine_above([b1, b2, b3], threshold=0.90)
        self.assertEqual(len(pairs), 1)
        self.assertEqual((pairs[0][0], pairs[0][1]), (0, 1))
        self.assertGreaterEqual(pairs[0][2], 0.90)

    def test_legacy_rag_dir_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / ".rag"
            legacy.mkdir()
            (legacy / "config.json").write_text("{}", encoding="utf-8")

            resolved, is_legacy = resolve_storage_dir(str(root))
            self.assertTrue(is_legacy)
            self.assertEqual(Path(resolved), legacy.resolve())

            modern = root / ".locrag"
            modern.mkdir()
            resolved2, is_legacy2 = resolve_storage_dir(str(root))
            self.assertFalse(is_legacy2)
            self.assertEqual(Path(resolved2), modern.resolve())


if __name__ == "__main__":
    unittest.main()
