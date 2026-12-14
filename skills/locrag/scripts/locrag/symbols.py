# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Config-driven 3-engine symbol extractor and semantic-boundary chunker."""

import json
import os
import re

from .constants import (
    BUILTIN_ALIASES,
    BUILTIN_SYMBOL_RULES,
    CHUNK_OVERLAP_LINES,
    KNOWN_COMPOUND_SUFFIXES,
    MAX_CHUNK_CHARS,
    NON_FUNC_KEYWORDS,
    TARGET_CHUNK_LINES,
)


def get_compound_suffix(rel_path: str) -> str:
    low = os.path.basename(rel_path).lower()
    for suf in KNOWN_COMPOUND_SUFFIXES:
        if low.endswith(suf):
            return suf
    _, ext = os.path.splitext(low)
    return ext


def resolve_rule_for_file(rel_path: str, custom_rules: dict | None = None) -> tuple[dict | None, str]:
    low = rel_path.lower().replace("\\", "/")
    base = os.path.basename(low)

    if custom_rules:
        # Match longest suffix first so compound rules like .blade.php win over .php.
        for suf in sorted(custom_rules.keys(), key=len, reverse=True):
            sl = suf.lower()
            if base.endswith(sl) or low.endswith(sl):
                return custom_rules[suf], "config"

    candidates = []
    comp = get_compound_suffix(rel_path)
    _, simple_ext = os.path.splitext(base)
    if comp:
        candidates.append(comp)
    if simple_ext and simple_ext != comp:
        candidates.append(simple_ext)

    for ext in candidates:
        if ext in BUILTIN_SYMBOL_RULES:
            return BUILTIN_SYMBOL_RULES[ext], "built-in"
        alias = BUILTIN_ALIASES.get(ext)
        if alias and alias in BUILTIN_SYMBOL_RULES:
            return BUILTIN_SYMBOL_RULES[alias], "built-in"

    return None, "fallback"


def _mask_brace_language_lines(
    lines: list[str],
    allow_backticks: bool = False,
    hash_comments: bool = False,
    triple_quotes: bool = True,
    single_quotes: bool = True,
) -> list[str]:
    """Mask strings and comments while keeping original line numbers and brace columns intact."""
    masked_lines: list[str] = []
    in_block_comment = False
    in_triple_quote = False
    in_backtick = False

    for raw in lines:
        line = raw.rstrip("\r\n")
        n = len(line)
        out: list[str] = []
        i = 0
        in_single = False
        in_double = False

        while i < n:
            if in_block_comment:
                if line[i : i + 2] == "*/":
                    in_block_comment = False
                    out.extend("  ")
                    i += 2
                else:
                    out.append(" ")
                    i += 1
                continue

            if in_triple_quote:
                if line[i : i + 3] == '"""':
                    in_triple_quote = False
                    out.extend("   ")
                    i += 3
                else:
                    out.append(" ")
                    i += 1
                continue

            if in_double:
                if line[i] == "\\" and i + 1 < n:
                    out.extend("  ")
                    i += 2
                    continue
                if line[i] == '"':
                    in_double = False
                out.append(" ")
                i += 1
                continue

            if in_single:
                if line[i] == "\\" and i + 1 < n:
                    out.extend("  ")
                    i += 2
                    continue
                if line[i] == "'":
                    in_single = False
                out.append(" ")
                i += 1
                continue

            if in_backtick:
                if line[i] == "\\" and i + 1 < n:
                    out.extend("  ")
                    i += 2
                    continue
                if line[i] == "`":
                    in_backtick = False
                out.append(" ")
                i += 1
                continue

            ch = line[i]
            nxt2 = line[i : i + 2]
            nxt3 = line[i : i + 3]

            if nxt2 == "//":
                out.append(" " * (n - i))
                break
            if hash_comments and ch == "#" and nxt2 != "#[":
                out.append(" " * (n - i))
                break
            if nxt2 == "/*":
                in_block_comment = True
                out.extend("  ")
                i += 2
                continue
            if triple_quotes and nxt3 == '"""':
                in_triple_quote = True
                out.extend("   ")
                i += 3
                continue
            if ch == '"':
                in_double = True
                out.append(" ")
                i += 1
                continue
            if single_quotes and ch == "'":
                in_single = True
                out.append(" ")
                i += 1
                continue
            if allow_backticks and ch == "`":
                in_backtick = True
                out.append(" ")
                i += 1
                continue

            out.append(ch)
            i += 1

        masked_lines.append("".join(out))
    return masked_lines


def _clean_signature(raw_lines: list[str], decl_idx: int) -> str:
    sig_parts = []
    for k in range(decl_idx, min(decl_idx + 4, len(raw_lines))):
        part = raw_lines[k].strip()
        if not part:
            break
        if "{" in part:
            part = part.split("{", 1)[0].strip()
            if part:
                sig_parts.append(part)
            break
        sig_parts.append(part)
        if ")" in part and not part.endswith(","):
            break
    sig = " ".join(sig_parts).strip()
    return re.sub(r"\s+", " ", sig)[:120]


def _extract_match_name(m: re.Match, default_name: str = "") -> str:
    gd = m.groupdict()
    if "name" in gd:
        return (gd["name"] or default_name).strip()
    for g in m.groups():
        if g:
            return g.strip()
    return default_name


def _extract_brace_engine(content: str, rule: dict, include_props: bool = False) -> list[dict]:
    raw_lines = content.splitlines()
    masked_lines = _mask_brace_language_lines(
        raw_lines,
        allow_backticks=bool(rule.get("backticks", False)),
        hash_comments=bool(rule.get("hash_comments", False)),
        triple_quotes=bool(rule.get("triple_quotes", True)),
        single_quotes=bool(rule.get("single_quotes", True)),
    )
    ann_prefixes = tuple(rule.get("annotation_prefixes", ("@", "#[")))

    compiled_patterns = []
    for pat in rule.get("patterns", []):
        try:
            compiled_patterns.append((
                pat.get("kind", "symbol"),
                bool(pat.get("container", False)),
                bool(pat.get("prop", False)),
                bool(pat.get("inside_container", False)),
                bool(pat.get("allow_nested", False)),
                pat.get("default_name", ""),
                re.compile(pat["regex"]),
            ))
        except Exception:
            pass

    symbols: list[dict] = []
    scope_stack: list[dict] = []
    pending_annotations: list[int] = []
    pending_decl: dict | None = None
    brace_depth = 0
    paren_depth = 0
    brace_paren_stack: list[int] = []

    def _current_prefix(in_fun_body: bool) -> str:
        if in_fun_body:
            parts = [s["name"] for s in scope_stack]
        else:
            parts = [s["name"] for s in scope_stack if s["is_container"]]
        return ".".join(parts)

    def _finish_pending(end_line_1: int):
        nonlocal pending_decl
        if pending_decl is not None:
            pending_decl["end_line"] = max(pending_decl["start_line"], end_line_1)
            symbols.append(pending_decl)
            pending_decl = None

    for idx, masked in enumerate(masked_lines):
        line_no = idx + 1
        stripped = masked.strip()
        raw_stripped = raw_lines[idx].strip()

        if not stripped:
            if not raw_stripped:
                pending_annotations.clear()
            continue

        block_paren_depth = brace_paren_stack[-1] if brace_paren_stack else 0

        if (
            ann_prefixes
            and stripped.startswith(ann_prefixes)
            and paren_depth == block_paren_depth
            and pending_decl is None
            and "{" not in masked
            and "}" not in masked
            and masked.count("(") == masked.count(")")
        ):
            pending_annotations.append(line_no)
            continue

        in_fun_body = any(not s["is_container"] for s in scope_stack)
        has_container = any(s["is_container"] for s in scope_stack)
        detected = None

        if paren_depth == block_paren_depth:
            for kind, is_cont, is_prop, need_cont, allow_nested, def_name, rx in compiled_patterns:
                if is_prop and (not include_props or in_fun_body):
                    continue
                if not allow_nested and in_fun_body:
                    continue
                if need_cont and not has_container:
                    continue
                m = rx.match(stripped)
                if m:
                    name = _extract_match_name(m, def_name)
                    if not name or name.lower() in NON_FUNC_KEYWORDS:
                        continue
                    detected = (kind, name, is_cont, is_prop)
                    break

        if detected is not None:
            if pending_decl is not None:
                _finish_pending(line_no - 1)
            kind, name, is_cont, is_prop = detected
            start_l = pending_annotations[0] if pending_annotations else line_no
            pending_annotations.clear()
            prefix = _current_prefix(in_fun_body)
            qname = f"{prefix}.{name}" if prefix else name
            sig = _clean_signature(raw_lines, idx)
            decl_obj = {
                "kind": kind,
                "name": name,
                "qualified_name": qname,
                "signature": sig,
                "start_line": start_l,
                "decl_line": line_no,
                "end_line": line_no,
                "depth": len(scope_stack),
                "is_container": is_cont,
                "decl_paren_depth": block_paren_depth,
                "has_expr_eq": False,
            }
            if is_prop:
                symbols.append(decl_obj)
            else:
                pending_decl = decl_obj
        else:
            pending_annotations.clear()

        for pos, ch in enumerate(masked):
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth = max(0, paren_depth - 1)
            elif ch == "=":
                if pending_decl is not None and paren_depth == pending_decl["decl_paren_depth"]:
                    prev_ch = masked[pos - 1] if pos > 0 else ""
                    next_ch = masked[pos + 1] if pos + 1 < len(masked) else ""
                    if prev_ch not in ("=", "!", "<", ">") and next_ch not in ("=", ">"):
                        pending_decl["has_expr_eq"] = True
            elif ch == "{":
                if pending_decl is not None and paren_depth == pending_decl["decl_paren_depth"]:
                    pending_decl["target_depth"] = brace_depth
                    scope_stack.append(pending_decl)
                    pending_decl = None
                brace_paren_stack.append(paren_depth)
                brace_depth += 1
            elif ch == "}":
                if brace_paren_stack:
                    brace_paren_stack.pop()
                brace_depth = max(0, brace_depth - 1)
                while scope_stack and scope_stack[-1]["target_depth"] >= brace_depth:
                    finished = scope_stack.pop()
                    finished["end_line"] = line_no
                    symbols.append(finished)

        if pending_decl is not None and paren_depth == pending_decl["decl_paren_depth"]:
            tail = stripped.rstrip()
            nxt_masked = masked_lines[idx + 1].strip() if idx + 1 < len(masked_lines) else ""
            if pending_decl.get("has_expr_eq"):
                if (
                    not tail.endswith(("=", "=>", "+", "-", "*", "/", "&&", "||", "?", ":"))
                    and not nxt_masked.startswith(("{", ".", "?."))
                ):
                    _finish_pending(line_no)
            else:
                continues = (
                    nxt_masked.startswith("{")
                    or tail.endswith((")", ",", ":", "where", "="))
                    or (not pending_decl["is_container"] and "{" not in stripped and "=" not in stripped and ")" not in stripped)
                )
                if ";" in stripped:
                    _finish_pending(line_no)
                elif not continues and line_no > pending_decl["decl_line"]:
                    _finish_pending(line_no)
                elif pending_decl["is_container"] and not nxt_masked.startswith("{") and not tail.endswith((",", ":")):
                    if tail.endswith(")") or not nxt_masked:
                        _finish_pending(line_no)

    if pending_decl is not None:
        _finish_pending(len(raw_lines))
    while scope_stack:
        finished = scope_stack.pop()
        finished["end_line"] = len(raw_lines)
        symbols.append(finished)

    cleaned = [{
        "kind": s["kind"],
        "name": s["name"],
        "qualified_name": s["qualified_name"],
        "signature": s["signature"],
        "start_line": s["start_line"],
        "end_line": s["end_line"],
        "depth": s["depth"],
    } for s in symbols]
    cleaned.sort(key=lambda x: (x["start_line"], x["depth"], -x["end_line"]))
    return cleaned


def _scan_indent_language_lines(lines: list[str], comment_prefix: str = "#") -> list[tuple[str, bool]]:
    """Scan indentation-based languages while tracking triple quotes, brackets, and line continuations."""
    scanned: list[tuple[str, bool]] = []
    in_triple: str | None = None
    bracket_depth = 0
    trailing_backslash = False
    cp_len = len(comment_prefix) if comment_prefix else 0

    for raw in lines:
        starts_in_continuation = (in_triple is not None) or (bracket_depth > 0) or trailing_backslash
        trailing_backslash = False
        line = raw.rstrip("\r\n")
        n = len(line)
        out: list[str] = []
        i = 0
        in_single = False
        in_double = False
        hit_comment = False

        while i < n:
            if in_triple is not None:
                if line[i] == "\\" and i + 1 < n:
                    out.extend("  ")
                    i += 2
                    continue
                if line[i : i + 3] == in_triple:
                    in_triple = None
                    out.extend("   ")
                    i += 3
                else:
                    out.append(" ")
                    i += 1
                continue

            if in_double:
                if line[i] == "\\" and i + 1 < n:
                    out.extend("  ")
                    i += 2
                    continue
                if line[i] == '"':
                    in_double = False
                out.append(" ")
                i += 1
                continue

            if in_single:
                if line[i] == "\\" and i + 1 < n:
                    out.extend("  ")
                    i += 2
                    continue
                if line[i] == "'":
                    in_single = False
                out.append(" ")
                i += 1
                continue

            ch = line[i]
            if cp_len and line[i : i + cp_len] == comment_prefix:
                hit_comment = True
                out.append(" " * (n - i))
                break

            nxt3 = line[i : i + 3]
            if nxt3 in ('"""', "'''"):
                in_triple = nxt3
                out.extend("   ")
                i += 3
                continue
            if ch == '"':
                in_double = True
                out.append(" ")
                i += 1
                continue
            if ch == "'":
                in_single = True
                out.append(" ")
                i += 1
                continue

            if ch in "([{":
                bracket_depth += 1
            elif ch in ")]}":
                bracket_depth = max(0, bracket_depth - 1)

            out.append(ch)
            i += 1

        masked_line = "".join(out)
        if in_triple is None and not hit_comment and masked_line.rstrip().endswith("\\"):
            trailing_backslash = True
        scanned.append((masked_line, starts_in_continuation))

    return scanned


def _extract_indent_engine(content: str, rule: dict, include_props: bool = False) -> list[dict]:
    lines = content.splitlines()
    comment_prefix = rule.get("comment_prefix", "#")
    compiled_patterns = []
    for pat in rule.get("patterns", []):
        try:
            compiled_patterns.append((
                pat.get("kind", "symbol"),
                bool(pat.get("container", False)),
                bool(pat.get("prop", False)),
                bool(pat.get("allow_nested", False)),
                re.compile(pat["regex"]),
            ))
        except Exception:
            pass

    scanned = _scan_indent_language_lines(lines, comment_prefix=comment_prefix)
    symbols: list[dict] = []
    stack: list[dict] = []
    pending_decorators: list[int] = []
    last_code_line = 0

    for idx, (raw, (masked, starts_in_continuation)) in enumerate(zip(lines, scanned)):
        line_no = idx + 1
        if starts_in_continuation:
            last_code_line = line_no
            continue

        s = masked.strip()
        if not s:
            if not raw.strip():
                pending_decorators.clear()
            elif not comment_prefix or not raw.lstrip(" \t").startswith(comment_prefix):
                last_code_line = line_no
            continue

        expanded = raw.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        while stack and indent <= stack[-1]["indent"]:
            done = stack.pop()
            done["end_line"] = max(done["start_line"], last_code_line)
            symbols.append(done)

        in_fun = any(not x["is_container"] for x in stack)
        matched = None
        skipped_prop = False
        for kind, is_cont, is_prop, allow_nested, rx in compiled_patterns:
            if not is_prop and not allow_nested and in_fun:
                continue
            m = rx.match(s)
            if m:
                if is_prop and (not include_props or in_fun):
                    skipped_prop = True
                    continue
                name = _extract_match_name(m)
                if name:
                    matched = (kind, name, is_cont, is_prop)
                    break

        if not matched and not skipped_prop and s.startswith("@"):
            pending_decorators.append(line_no)
            last_code_line = line_no
            continue

        if matched:
            kind, name, is_cont, is_prop = matched
            start_l = pending_decorators[0] if pending_decorators else line_no
            pending_decorators.clear()
            if in_fun:
                prefix = ".".join(x["name"] for x in stack)
            else:
                prefix = ".".join(x["name"] for x in stack if x["is_container"])
            qname = f"{prefix}.{name}" if prefix else name
            entry = {
                "kind": kind,
                "name": name,
                "qualified_name": qname,
                "signature": raw.strip().rstrip(":")[:120],
                "start_line": start_l,
                "end_line": line_no,
                "depth": len(stack),
                "indent": indent,
                "is_container": is_cont,
            }
            if is_prop:
                symbols.append(entry)
            else:
                stack.append(entry)
        else:
            pending_decorators.clear()

        last_code_line = line_no

    while stack:
        done = stack.pop()
        done["end_line"] = max(done["start_line"], last_code_line or len(lines))
        symbols.append(done)

    cleaned = [{
        "kind": x["kind"],
        "name": x["name"],
        "qualified_name": x["qualified_name"],
        "signature": x["signature"],
        "start_line": x["start_line"],
        "end_line": x["end_line"],
        "depth": x["depth"],
    } for x in symbols]
    cleaned.sort(key=lambda x: (x["start_line"], x["depth"]))
    return cleaned


def _extract_line_engine(content: str, rule: dict) -> list[dict]:
    lines = content.splitlines()
    fence_marker = rule.get("fence_marker")
    compiled_patterns = []
    for pat in rule.get("patterns", []):
        try:
            compiled_patterns.append((
                pat.get("kind", "section"),
                pat.get("level"),
                pat.get("level_from_group"),
                re.compile(pat["regex"], re.IGNORECASE if rule.get("ignore_case") else 0),
                re.compile(pat["end_regex"]) if pat.get("end_regex") else None,
            ))
        except Exception:
            pass

    symbols: list[dict] = []
    stack: list[dict] = []
    in_fence = False

    for idx, raw in enumerate(lines):
        line_no = idx + 1
        s = raw.strip()
        if fence_marker and s.startswith(fence_marker):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        if stack and stack[-1]["end_rx"] is not None and stack[-1]["end_rx"].match(raw):
            done = stack.pop()
            done["end_line"] = max(done["start_line"], line_no)
            symbols.append(done)
            continue

        for kind, fixed_lvl, lvl_grp, rx, end_rx in compiled_patterns:
            m = rx.match(raw)
            if not m:
                continue
            name = _extract_match_name(m)
            if not name:
                continue
            level = len(m.group(lvl_grp)) if lvl_grp else int(fixed_lvl or 1)
            while stack and stack[-1]["level"] >= level:
                done = stack.pop()
                done["end_line"] = max(done["start_line"], line_no - 1)
                symbols.append(done)
            prefix = " > ".join(x["name"] for x in stack)
            qname = f"{prefix} > {name}" if prefix else name
            stack.append({
                "kind": kind,
                "name": name,
                "qualified_name": qname,
                "signature": s[:120],
                "start_line": line_no,
                "end_line": len(lines),
                "depth": len(stack),
                "level": level,
                "end_rx": end_rx,
            })
            break

    while stack:
        done = stack.pop()
        done["end_line"] = len(lines)
        symbols.append(done)

    cleaned = [{
        "kind": x["kind"],
        "name": x["name"],
        "qualified_name": x["qualified_name"],
        "signature": x["signature"],
        "start_line": x["start_line"],
        "end_line": x["end_line"],
        "depth": x["depth"],
    } for x in symbols]
    cleaned.sort(key=lambda x: (x["start_line"], x["depth"]))
    return cleaned


def extract_symbols(
    content: str,
    rel_path: str,
    include_props: bool = False,
    custom_rules: dict | None = None,
) -> list[dict]:
    rule, _ = resolve_rule_for_file(rel_path, custom_rules=custom_rules)
    if not rule:
        return []
    mode = rule.get("mode", "brace")
    if mode == "brace":
        return _extract_brace_engine(content, rule, include_props=include_props)
    if mode == "indent":
        return _extract_indent_engine(content, rule, include_props=include_props)
    if mode == "line":
        return _extract_line_engine(content, rule)
    return []


def split_identifier_tokens(text: str, max_tokens: int = 24) -> str:
    """Break camelCase, PascalCase, snake_case, and path delimiters into readable keywords."""
    if not text:
        return ""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    raw_tokens = re.findall(r"[A-Za-z0-9]+", spaced.lower())
    seen: set[str] = set()
    unique: list[str] = []
    for tok in raw_tokens:
        if len(tok) <= 1 or tok.isdigit():
            continue
        if tok not in seen:
            seen.add(tok)
            unique.append(tok)
            if len(unique) >= max_tokens:
                break
    return " ".join(unique)


def build_chunk_embed_text(rel_path: str, symbol: str, content: str) -> str:
    """Build clean embedding input with symbol keywords and without line-number noise."""
    sym_part = f" | Symbol: {symbol}" if symbol else ""
    kw = split_identifier_tokens(f"{rel_path} {symbol}")
    kw_part = f" | Keywords: {kw}" if kw else ""
    header = f"# File: {rel_path}{sym_part}{kw_part}\n"
    return header + content


def _slice_chunks_for_range(lines: list[str], rel_path: str, start_1: int, end_1: int, symbol: str) -> list[dict]:
    total = len(lines)
    start_1 = max(1, start_1)
    end_1 = min(total, end_1)
    if start_1 > end_1:
        return []
    out = []
    cur = start_1 - 1
    limit = end_1
    while cur < limit:
        sub_end = min(cur + TARGET_CHUNK_LINES, limit)
        chunk_text = "".join(lines[cur:sub_end])
        if chunk_text.strip():
            out.append({
                "start_line": cur + 1,
                "end_line": sub_end,
                "symbol": symbol,
                "content": chunk_text,
                "embed_text": build_chunk_embed_text(rel_path, symbol, chunk_text),
            })
        if sub_end >= limit:
            break
        cur += max(1, TARGET_CHUNK_LINES - CHUNK_OVERLAP_LINES)
    return out


def chunk_file(
    content: str,
    rel_path: str,
    symbols: list[dict] | None = None,
    custom_rules: dict | None = None,
) -> list[dict]:
    if rel_path.lower().endswith(".ipynb"):
        try:
            nb = json.loads(content)
            chunks = []
            for cell_idx, cell in enumerate(nb.get("cells", []), 1):
                cell_type = cell.get("cell_type", "unknown")
                source = "".join(cell.get("source", []))
                if not source.strip():
                    continue
                outputs_text = []
                for out in cell.get("outputs", []):
                    if "text" in out:
                        outputs_text.append("".join(out["text"]))
                    elif "data" in out and "text/plain" in out["data"]:
                        outputs_text.append("".join(out["data"]["text/plain"]))
                out_str = ("\n[Output]:\n" + "\n".join(outputs_text)[:1500]) if outputs_text else ""
                chunk_content = f"[{cell_type.upper()} CELL #{cell_idx}]\n{source}{out_str}"
                sym_name = f"cell_{cell_idx}"
                chunks.append({
                    "start_line": cell_idx,
                    "end_line": cell_idx,
                    "symbol": sym_name,
                    "content": chunk_content,
                    "embed_text": build_chunk_embed_text(rel_path, f"{sym_name} ({cell_type})", chunk_content[:MAX_CHUNK_CHARS]),
                })
            return chunks
        except Exception:
            pass

    lines = content.splitlines(keepends=True)
    total_lines = len(lines)
    if total_lines == 0:
        return []

    if symbols is None:
        symbols = extract_symbols(content, rel_path, custom_rules=custom_rules)

    if not symbols:
        return _slice_chunks_for_range(lines, rel_path, 1, total_lines, "")

    leaf_units: list[tuple[int, int, str]] = []
    has_child = set()
    for i, s in enumerate(symbols):
        for j, other in enumerate(symbols):
            if i != j and other["start_line"] >= s["start_line"] and other["end_line"] <= s["end_line"] and other["depth"] > s["depth"]:
                has_child.add(i)
                break

    for i, s in enumerate(symbols):
        if i not in has_child:
            leaf_units.append((s["start_line"], s["end_line"], s["qualified_name"]))

    leaf_units.sort(key=lambda u: (u[0], -u[1]))

    spans: list[tuple[int, int, str]] = []
    cursor = 1
    for u_start, u_end, u_sym in leaf_units:
        if u_end < cursor:
            continue
        if u_start > cursor:
            owner = ""
            for s in symbols:
                if s["start_line"] <= cursor and s["end_line"] >= u_start - 1:
                    owner = s["qualified_name"]
            spans.append((cursor, u_start - 1, owner))
        adj_start = max(cursor, u_start)
        spans.append((adj_start, u_end, u_sym))
        cursor = u_end + 1

    if cursor <= total_lines:
        owner = ""
        for s in symbols:
            if s["start_line"] <= cursor and s["end_line"] >= total_lines:
                owner = s["qualified_name"]
        spans.append((cursor, total_lines, owner))

    chunks: list[dict] = []
    for sp_start, sp_end, sp_sym in spans:
        chunks.extend(_slice_chunks_for_range(lines, rel_path, sp_start, sp_end, sp_sym))

    return chunks


def find_owner_symbol(symbols: list[dict], line_no: int) -> str:
    best = ""
    best_depth = -1
    for s in symbols:
        if s["start_line"] <= line_no <= s["end_line"] and s["depth"] >= best_depth:
            best = s["qualified_name"]
            best_depth = s["depth"]
    return best
