# locrag Workspace Rule

When exploring a repository, searching by intent or symbol, checking duplicate logic, tracing callers, or reading source files larger than 150 lines:

1. **Lane 1 (Unknown codebase, natural-language bug/task, or duplication audit via local RAG):**
   - `locrag context "<task>"` for top semantic hits, file outlines, and cross-file callers in one call.
   - `locrag dupes` / `locrag similar <file:symbol>` to spot near-duplicate logic before adding new code.
   - `locrag search "<query>" --compact --top 5` (hybrid local embeddings + FTS5, auto-fallback to `--mode keyword`).
2. **Lane 2 (Known file or symbol -> inspect & edit via 0-Ollama tools):**
   - `locrag find <symbol>` or `locrag map` to locate definitions or map a folder.
   - `locrag outline <file>` to inspect classes, functions, and exact line ranges.
   - `locrag get <file> --symbols a,b --raw` (or `locrag get <file>:<start>-<end> --raw`) to fetch only the blocks you need.
   - `locrag refs <symbol>` to verify callers before refactoring.
3. Fall back to full file reads only for small files (`<= 150` lines), targeted `<= 150`-line slices, non-code files, or complete rewrites.
4. Keep Layer 1 symbols + FTS5 (and vectors when Ollama is online) synced after edits (`locrag index --if-online`) if `.locrag/codebase.db` exists.
