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
