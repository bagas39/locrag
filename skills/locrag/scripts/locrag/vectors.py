# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Vector serialization and cosine similarity with optional NumPy acceleration."""

from array import array
import math
from typing import Sequence

try:
    import numpy as np
except ImportError:
    np = None


def has_numpy() -> bool:
    return np is not None


def pack_vector(vec: Sequence[float]) -> bytes:
    if not vec:
        return b""
    if np is not None:
        arr = np.asarray(vec, dtype=np.float32)
        return arr.tobytes()
    arr = array("f", (float(x) for x in vec))
    return arr.tobytes()


def unpack_vector(blob: bytes | None) -> list[float]:
    if not blob:
        return []
    if np is not None:
        return np.frombuffer(blob, dtype=np.float32).tolist()
    arr = array("f")
    arr.frombytes(blob)
    return list(arr)


def zero_vector(dim: int) -> list[float]:
    if dim <= 0:
        return []
    return [0.0] * dim


def is_zero_blob(blob: bytes | None) -> bool:
    if not blob:
        return True
    if np is not None:
        vec = np.frombuffer(blob, dtype=np.float32)
        return vec.size == 0 or not bool(np.any(vec))
    arr = array("f")
    arr.frombytes(blob)
    return len(arr) == 0 or not any(v != 0.0 for v in arr)


def _cosine_pure_python(blobs: Sequence[bytes], query_vec: Sequence[float]) -> list[float]:
    q_list = [float(x) for x in query_vec]
    q_dim = len(q_list)
    if q_dim == 0:
        return [0.0] * len(blobs)
    q_norm = math.sqrt(sum(x * x for x in q_list))
    if q_norm == 0.0:
        return [0.0] * len(blobs)
    q_unit = [x / q_norm for x in q_list]

    scores: list[float] = []
    for blob in blobs:
        if not blob or len(blob) != q_dim * 4:
            scores.append(0.0)
            continue
        arr = array("f")
        arr.frombytes(blob)
        v_norm_sq = sum(v * v for v in arr)
        if v_norm_sq <= 0.0:
            scores.append(0.0)
            continue
        dot = sum(a * b for a, b in zip(arr, q_unit))
        scores.append(dot / math.sqrt(v_norm_sq))
    return scores


def cosine_similarities(blobs: Sequence[bytes], query_vec: Sequence[float]) -> list[float]:
    if not blobs:
        return []
    q_dim = len(query_vec)
    if q_dim == 0:
        return [0.0] * len(blobs)

    if np is None:
        return _cosine_pure_python(blobs, query_vec)

    expected_bytes = q_dim * 4
    valid_indices: list[int] = []
    valid_rows = []
    for idx, blob in enumerate(blobs):
        if blob and len(blob) == expected_bytes:
            valid_indices.append(idx)
            valid_rows.append(np.frombuffer(blob, dtype=np.float32))

    scores = [0.0] * len(blobs)
    if not valid_rows:
        return scores

    mat = np.vstack(valid_rows)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1e-10
    norm_mat = mat / norms

    q_arr = np.asarray(query_vec, dtype=np.float32)
    q_norm = float(np.linalg.norm(q_arr))
    if q_norm == 0.0:
        return scores
    norm_q = q_arr / q_norm
    dots = np.dot(norm_mat, norm_q)
    for pos, orig_idx in enumerate(valid_indices):
        scores[orig_idx] = float(dots[pos])
    return scores


def average_unit_vectors(blobs: Sequence[bytes]) -> list[float]:
    """Average normalized non-zero vectors of matching dimension and return a unit vector."""
    valid_vecs: list[list[float]] = []
    target_dim = 0
    for blob in blobs:
        if not blob or len(blob) % 4 != 0:
            continue
        vec = unpack_vector(blob)
        if not vec:
            continue
        if target_dim == 0:
            target_dim = len(vec)
        elif len(vec) != target_dim:
            continue
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            valid_vecs.append([v / norm for v in vec])

    if not valid_vecs or target_dim == 0:
        return []

    if np is not None:
        mean_vec = np.mean(np.asarray(valid_vecs, dtype=np.float32), axis=0)
        norm = float(np.linalg.norm(mean_vec))
        if norm <= 0.0:
            return []
        return (mean_vec / norm).tolist()

    acc = [0.0] * target_dim
    for vec in valid_vecs:
        for i, val in enumerate(vec):
            acc[i] += val
    norm = math.sqrt(sum(v * v for v in acc))
    if norm <= 0.0:
        return []
    return [v / norm for v in acc]


def pairwise_cosine_above(
    blobs: Sequence[bytes],
    threshold: float = 0.85,
    max_pairs: int = 200,
    group_ids: Sequence[str] | None = None,
) -> list[tuple[int, int, float]]:
    """Return sorted (idx_a, idx_b, score) pairs with idx_a < idx_b and cosine >= threshold."""
    if not blobs or len(blobs) < 2:
        return []

    dim_counts: dict[int, int] = {}
    for blob in blobs:
        if blob and len(blob) >= 4 and len(blob) % 4 == 0 and not is_zero_blob(blob):
            dim_counts[len(blob) // 4] = dim_counts.get(len(blob) // 4, 0) + 1
    if not dim_counts:
        return []

    target_dim = max(dim_counts.items(), key=lambda kv: kv[1])[0]
    expected_bytes = target_dim * 4
    valid_indices = [
        idx
        for idx, blob in enumerate(blobs)
        if blob and len(blob) == expected_bytes and not is_zero_blob(blob)
    ]
    n_valid = len(valid_indices)
    if n_valid < 2:
        return []

    pairs: list[tuple[int, int, float]] = []
    if np is not None:
        mat = np.vstack([np.frombuffer(blobs[idx], dtype=np.float32) for idx in valid_indices])
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1e-10
        norm_mat = mat / norms

        block_size = 512
        for start in range(0, n_valid, block_size):
            end = min(start + block_size, n_valid)
            # Multiply block [start:end] against rows [start:n_valid] to avoid allocating a huge N*N matrix.
            sim_block = norm_mat[start:end] @ norm_mat[start:].T
            rows_rel, cols_rel = np.where(sim_block >= threshold)
            for rr, cr in zip(rows_rel.tolist(), cols_rel.tolist()):
                i = start + rr
                j = start + cr
                if j <= i:
                    continue
                orig_a = valid_indices[i]
                orig_b = valid_indices[j]
                if group_ids is not None and group_ids[orig_a] == group_ids[orig_b]:
                    continue
                pairs.append((orig_a, orig_b, float(sim_block[rr, cr])))
    else:
        unit_vecs: list[list[float]] = []
        for idx in valid_indices:
            arr = array("f")
            arr.frombytes(blobs[idx])
            norm = math.sqrt(sum(v * v for v in arr))
            unit_vecs.append([v / norm for v in arr] if norm > 0.0 else [])

        for i in range(n_valid):
            va = unit_vecs[i]
            if not va:
                continue
            for j in range(i + 1, n_valid):
                orig_a = valid_indices[i]
                orig_b = valid_indices[j]
                if group_ids is not None and group_ids[orig_a] == group_ids[orig_b]:
                    continue
                vb = unit_vecs[j]
                if not vb:
                    continue
                score = sum(a * b for a, b in zip(va, vb))
                if score >= threshold:
                    pairs.append((orig_a, orig_b, float(score)))

    pairs.sort(key=lambda item: -item[2])
    return pairs[:max_pairs] if max_pairs > 0 else pairs
