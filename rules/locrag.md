# locrag Workspace Rule

When exploring a repository, searching for symbols or behavior, tracing callers across files, or inspecting source files larger than 150 lines:

1. Use `locrag` before reading full source files:
   - `locrag outline <file>` to inspect classes, functions, and exact line ranges.
   - `locrag get <file> --symbol <name> --raw` (or `locrag get <file>:<start>-<end> --raw`) to fetch only the block you need.
   - `locrag refs <symbol>` to find cross-file callers and enclosing symbols.
   - `locrag search "<query>" --compact --top 5` (or `--mode keyword` for instant offline lookup).
2. Fall back to full file reads only for small files (`<= 150` lines), targeted `<= 150`-line slices, non-code files, or complete rewrites.
3. Keep the index fresh after edits (`locrag index --if-online`) if `.locrag/codebase.db` exists.
