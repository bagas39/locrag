# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""SQLite + FTS5 storage layer for file metadata, symbol ranges, chunks, and embeddings."""

import os
import re
import sqlite3

from .constants import SCHEMA_VERSION
from .vectors import is_zero_blob, pack_vector

_VECTOR_FILTER = "embedding IS NOT NULL AND length(embedding) > 0"


def tokenize_query(query: str) -> list[str]:
    tokens = [t for t in re.findall(r"[A-Za-z0-9_]+", query) if len(t) > 1]
    if not tokens:
        tokens = re.findall(r"[A-Za-z0-9_]+", query)
    seen = set()
    unique = []
    for t in tokens:
        tl = t.lower()
        if tl not in seen:
            seen.add(tl)
            unique.append(t)
    return unique


def is_code_identifier_token(tok: str) -> bool:
    return bool(re.search(r"[a-z][A-Z]", tok)) or ("_" in tok) or len(tok) >= 10


class CodebaseDatabase:
    def __init__(self, db_path: str, read_only: bool = False):
        self.db_path = db_path
        self.read_only = read_only
        if not read_only:
            os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.conn = sqlite3.connect(db_path, timeout=15.0)
        try:
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA busy_timeout = 15000")
            self.conn.execute("PRAGMA foreign_keys = ON")
            if not read_only:
                try:
                    self.conn.execute("PRAGMA journal_mode = WAL")
                    self.conn.execute("PRAGMA synchronous = NORMAL")
                except sqlite3.OperationalError:
                    pass
                self._init_schema()
        except Exception:
            try:
                self.conn.close()
            except Exception:
                pass
            raise

    def close(self):
        if getattr(self, "conn", None) is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def is_schema_current(self) -> bool:
        try:
            cur = self.conn.cursor()
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('meta', 'files', 'chunks', 'symbols', 'chunks_fts')"
            )
            if len(cur.fetchall()) < 5:
                return False
            cur.execute("SELECT value FROM meta WHERE key = 'schema_version'")
            row = cur.fetchone()
            return row is not None and row["value"] == SCHEMA_VERSION
        except sqlite3.Error:
            return False

    def _schema_needs_migration(self) -> bool:
        cur = self.conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'")
        if not cur.fetchone():
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='files'")
            return cur.fetchone() is not None
        cur.execute("SELECT value FROM meta WHERE key = 'schema_version'")
        row = cur.fetchone()
        return row is None or row["value"] != SCHEMA_VERSION

    def _init_schema(self):
        if self.is_schema_current():
            return
        if self._schema_needs_migration():
            with self.conn:
                for trig in ("chunks_ai", "chunks_ad"):
                    self.conn.execute(f"DROP TRIGGER IF EXISTS {trig}")
                for tbl in ("chunks_fts", "chunks", "symbols", "files", "meta"):
                    self.conn.execute(f"DROP TABLE IF EXISTS {tbl}")

        with self.conn:
            self.conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS files (
                    path TEXT PRIMARY KEY,
                    hash TEXT,
                    mtime REAL,
                    size INTEGER,
                    chunks_count INTEGER
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT,
                    start_line INTEGER,
                    end_line INTEGER,
                    symbol TEXT,
                    content TEXT,
                    embedding BLOB,
                    FOREIGN KEY(file_path) REFERENCES files(path) ON DELETE CASCADE
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS symbols (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT,
                    kind TEXT,
                    name TEXT,
                    qualified_name TEXT,
                    signature TEXT,
                    start_line INTEGER,
                    end_line INTEGER,
                    depth INTEGER,
                    FOREIGN KEY(file_path) REFERENCES files(path) ON DELETE CASCADE
                )
                """
            )
            self.conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    file_path,
                    symbol,
                    content,
                    start_line UNINDEXED,
                    end_line UNINDEXED,
                    content='chunks',
                    content_rowid='id',
                    tokenize="unicode61 tokenchars '_'"
                )
                """
            )
            self.conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                    INSERT INTO chunks_fts(rowid, file_path, symbol, content, start_line, end_line)
                    VALUES (new.id, new.file_path, new.symbol, new.content, new.start_line, new.end_line);
                END;
                """
            )
            self.conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                    INSERT INTO chunks_fts(chunks_fts, rowid, file_path, symbol, content, start_line, end_line)
                    VALUES ('delete', old.id, old.file_path, old.symbol, old.content, old.start_line, old.end_line);
                END;
                """
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )

    def get_meta(self, key: str) -> str | None:
        cur = self.conn.cursor()
        cur.execute("SELECT value FROM meta WHERE key = ?", (key,))
        row = cur.fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    def get_all_file_records(self) -> dict[str, tuple[str, float, int]]:
        cur = self.conn.cursor()
        cur.execute("SELECT path, hash, mtime, size FROM files")
        return {r["path"]: (r["hash"], float(r["mtime"] or 0.0), int(r["size"] or 0)) for r in cur.fetchall()}

    def update_file_stat(self, rel_path: str, mtime: float, size: int):
        with self.conn:
            self.conn.execute("UPDATE files SET mtime = ?, size = ? WHERE path = ?", (mtime, size, rel_path))

    def delete_file(self, rel_path: str):
        with self.conn:
            self.conn.execute("DELETE FROM chunks WHERE file_path = ?", (rel_path,))
            self.conn.execute("DELETE FROM symbols WHERE file_path = ?", (rel_path,))
            self.conn.execute("DELETE FROM files WHERE path = ?", (rel_path,))

    def insert_file(
        self,
        rel_path: str,
        file_hash: str,
        mtime: float,
        size: int,
        chunks_data: list,
        symbols_data: list,
    ):
        with self.conn:
            self.conn.execute("DELETE FROM chunks WHERE file_path = ?", (rel_path,))
            self.conn.execute("DELETE FROM symbols WHERE file_path = ?", (rel_path,))
            self.conn.execute(
                "INSERT OR REPLACE INTO files(path, hash, mtime, size, chunks_count) VALUES (?, ?, ?, ?, ?)",
                (rel_path, file_hash, mtime, size, len(chunks_data)),
            )
            for chunk in chunks_data:
                emb = chunk.get("embedding")
                if isinstance(emb, (bytes, bytearray)):
                    emb_blob = bytes(emb)
                elif emb:
                    emb_blob = pack_vector(emb)
                else:
                    emb_blob = b""
                self.conn.execute(
                    "INSERT INTO chunks(file_path, start_line, end_line, symbol, content, embedding) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        rel_path,
                        chunk["start_line"],
                        chunk["end_line"],
                        chunk.get("symbol", ""),
                        chunk["content"],
                        emb_blob,
                    ),
                )
            for sym in symbols_data:
                self.conn.execute(
                    "INSERT INTO symbols(file_path, kind, name, qualified_name, signature, start_line, end_line, depth) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rel_path,
                        sym["kind"],
                        sym["name"],
                        sym["qualified_name"],
                        sym["signature"],
                        sym["start_line"],
                        sym["end_line"],
                        sym["depth"],
                    ),
                )

    def get_chunks_missing_embeddings(self) -> list[dict]:
        """Return chunks whose embeddings have not been computed yet."""
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, file_path, symbol, content FROM chunks "
            "WHERE embedding IS NULL OR length(embedding) = 0 ORDER BY id"
        )
        return [
            {
                "id": r["id"],
                "file_path": r["file_path"],
                "symbol": r["symbol"] or "",
                "content": r["content"],
            }
            for r in cur.fetchall()
        ]

    def update_chunk_embeddings(self, updates: list[tuple[int, bytes]]):
        """Persist computed embedding blobs for existing chunks in one transaction."""
        if not updates:
            return
        with self.conn:
            self.conn.executemany(
                "UPDATE chunks SET embedding = ? WHERE id = ?",
                [(blob, cid) for cid, blob in updates],
            )

    def clear_all_embeddings(self):
        """Reset all stored chunk embeddings so Layer 2 can re-embed with a new model."""
        with self.conn:
            self.conn.execute("UPDATE chunks SET embedding = X''")

    def _build_symbol_where(
        self,
        sub_dir: str | None = None,
        exts: set[str] | None = None,
    ) -> tuple[list[str], list[str]]:
        where_clauses: list[str] = []
        params: list[str] = []
        if sub_dir:
            ns = sub_dir.replace("\\", "/").strip("/").lower()
            if ns:
                where_clauses.append("(lower(file_path) = ? OR lower(file_path) LIKE ?)")
                params.extend([ns, ns + "/%"])
        if exts:
            sorted_exts = sorted(exts)
            ext_parts = " OR ".join("lower(file_path) LIKE ?" for _ in sorted_exts)
            where_clauses.append(f"({ext_parts})")
            params.extend("%" + e.lower() for e in sorted_exts)
        return where_clauses, params

    def query_symbols(
        self,
        name: str | None = None,
        kind: str | None = None,
        sub_dir: str | None = None,
        exts: set[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        """Query extracted symbols stored in SQLite."""
        where_clauses, params = self._build_symbol_where(sub_dir=sub_dir, exts=exts)
        if kind:
            where_clauses.append("lower(kind) = ?")
            params.append(kind.lower())
        if name:
            where_clauses.append("(lower(name) LIKE ? OR lower(qualified_name) LIKE ?)")
            pat = f"%{name.lower()}%"
            params.extend([pat, pat])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        sql = (
            "SELECT file_path, kind, name, qualified_name, signature, start_line, end_line, depth "
            f"FROM symbols {where_sql} ORDER BY file_path, start_line, depth"
        )
        if limit and limit > 0:
            sql += " LIMIT ?"
            params.append(limit)
        cur = self.conn.cursor()
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def get_all_symbols(
        self,
        sub_dir: str | None = None,
        exts: set[str] | None = None,
    ) -> list[dict]:
        """Return all extracted symbols matching optional directory/extension filters."""
        return self.query_symbols(sub_dir=sub_dir, exts=exts, limit=0)

    def get_stats(self) -> tuple[int, int, int]:
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM files")
        total_files = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM chunks")
        total_chunks = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM symbols")
        total_symbols = cur.fetchone()[0]
        return total_files, total_chunks, total_symbols

    def count_vector_stats(self) -> tuple[int, int]:
        """Return (total_chunks, non_zero_embedded_chunks) without requiring NumPy."""
        total = 0
        non_zero = 0
        for row in self.conn.execute("SELECT embedding FROM chunks"):
            total += 1
            if not is_zero_blob(row["embedding"]):
                non_zero += 1
        return total, non_zero

    def load_all_chunks(self, include_embeddings: bool = True) -> tuple[list[dict], list[bytes] | None]:
        cur = self.conn.cursor()
        cols = "id, file_path, start_line, end_line, symbol, content" + (", embedding" if include_embeddings else "")
        cur.execute(f"SELECT {cols} FROM chunks")
        rows = cur.fetchall()
        if not rows:
            return [], ([] if include_embeddings else None)

        meta: list[dict] = []
        blobs: list[bytes] = []
        for r in rows:
            meta.append({
                "id": r["id"],
                "file_path": r["file_path"],
                "start_line": r["start_line"],
                "end_line": r["end_line"],
                "symbol": r["symbol"] or "",
                "content": r["content"],
            })
            if include_embeddings:
                blobs.append(bytes(r["embedding"] or b""))

        return meta, (blobs if include_embeddings else None)

    def search_keyword(
        self,
        query: str,
        limit: int = 30,
        exts: set[str] | None = None,
        sub_dir: str | None = None,
    ) -> list[dict]:
        tokens = tokenize_query(query)
        if not tokens:
            return []
        cur = self.conn.cursor()

        where_clauses = ["chunks_fts MATCH ?"]
        filter_params: list[str] = []
        if sub_dir:
            ns = sub_dir.replace("\\", "/").strip("/").lower()
            if ns:
                where_clauses.append("(lower(file_path) = ? OR lower(file_path) LIKE ?)")
                filter_params.extend([ns, ns + "/%"])
        if exts:
            sorted_exts = sorted(exts)
            ext_parts = " OR ".join("lower(file_path) LIKE ?" for _ in sorted_exts)
            where_clauses.append(f"({ext_parts})")
            filter_params.extend("%" + e.lower() for e in sorted_exts)

        sql = f"""
            SELECT rowid, file_path, symbol, start_line, end_line, content,
                   bm25(chunks_fts, 3.0, 2.5, 1.0) as rank
            FROM chunks_fts
            WHERE {' AND '.join(where_clauses)}
            ORDER BY rank
            LIMIT ?
        """
        rows: list[dict] = []
        seen_ids = set()

        def _row_to_dict(r, is_and: bool) -> dict:
            d = dict(r)
            d["is_and"] = is_and
            return d

        if len(tokens) > 1:
            and_query = " AND ".join(f'"{t}"' for t in tokens)
            try:
                cur.execute(sql, [and_query, *filter_params, limit])
                for r in cur.fetchall():
                    rows.append(_row_to_dict(r, True))
                    seen_ids.add(r["rowid"])
            except Exception:
                pass
        if len(rows) < limit:
            or_query = " OR ".join(f'"{t}"' for t in tokens)
            try:
                cur.execute(sql, [or_query, *filter_params, limit])
                is_single = len(tokens) == 1
                for r in cur.fetchall():
                    if r["rowid"] not in seen_ids:
                        rows.append(_row_to_dict(r, is_single))
                        seen_ids.add(r["rowid"])
                        if len(rows) >= limit:
                            break
            except Exception:
                pass
        return rows
