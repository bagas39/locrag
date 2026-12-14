# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Shared constants, ignore rules, and built-in symbol extraction definitions."""

SCHEMA_VERSION = "3"
DEFAULT_MAX_FILE_KB = 256
TARGET_CHUNK_LINES = 60
CHUNK_OVERLAP_LINES = 10
MAX_CHUNK_CHARS = 2000
RRF_K = 60

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_EMBED_MODEL = "qwen3-embedding:0.6b"
PREFERRED_OLLAMA_EMBED_MODELS = (
    "qwen3-embedding:0.6b",
    "qwen3-embedding",
    "embeddinggemma-2",
    "bge-m3",
    "embeddinggemma",
    "nomic-embed-text",
    "mxbai-embed-large",
    "snowflake-arctic-embed",
    "all-minilm",
)
EMBED_FORMAT_VERSION = "v2"
DEFAULT_OPENAI_BASE_URL = "http://127.0.0.1:1234/v1"
DEFAULT_OPENAI_EMBED_MODEL = "text-embedding-nomic-embed-text-v1.5"
DEFAULT_OPENAI_KEY_ENV = "OPENAI_API_KEY"

VALID_PROVIDERS = ("ollama", "ollama-wsl", "openai-compat", "none")

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tiff", ".psd",
    ".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".mp4", ".webm", ".mkv", ".avi", ".mov",
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".jar", ".war", ".ear", ".aar", ".apk", ".aab", ".dex", ".class",
    ".so", ".dll", ".dylib", ".exe", ".bin", ".dat", ".obj", ".o", ".a", ".lib", ".pdb",
    ".db", ".sqlite", ".sqlite3", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".pyc", ".pyo", ".pyd", ".wasm",
}

BASE_IGNORE_DIRS = {
    ".git", ".gradle", ".idea", ".locrag", ".rag", ".rag_cache", ".vectordb", ".kotlin", ".cxx",
    ".externalNativeBuild", ".next", ".nuxt", ".svelte-kit", ".turbo", ".cache", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "__pycache__", ".venv", "venv", "env", ".env",
    "build", "dist", "out", "bin", "target", "obj", "captures", "coverage",
    "node_modules", "vendor", "storage", "bootstrap/cache", "public/build",
    "Library", "Temp", "Logs",
    "AppData", "anaconda3", "miniconda3", "site-packages",
    "Application Data", "Local Settings", "Cookies", "History",
}

BASE_EXCLUDE_GLOBS = [
    "composer.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb",
    "Cargo.lock", "poetry.lock", "Pipfile.lock", "Gemfile.lock", "mix.lock", "pubspec.lock",
    "*.min.js", "*.min.css", "*.map", "*.bundle.js", "*.chunk.js",
]

KNOWN_COMPOUND_SUFFIXES = (
    ".blade.php", ".d.ts", ".test.ts", ".spec.ts", ".test.js", ".spec.js",
    ".module.css", ".module.scss",
)

NON_FUNC_KEYWORDS = {
    "if", "else", "for", "while", "switch", "case", "catch", "finally", "with",
    "return", "throw", "new", "typeof", "instanceof", "await", "yield", "sizeof",
    "when", "synchronized", "lock", "using", "assert", "require", "match",
}

# Built-in rules use 3 generic engines (brace, indent, line) and can be extended via .locrag/config.json.
BUILTIN_SYMBOL_RULES: dict[str, dict] = {
    ".kt": {
        "mode": "brace",
        "hash_comments": False,
        "backticks": False,
        "triple_quotes": True,
        "single_quotes": True,
        "annotation_prefixes": ["@", "#["],
        "patterns": [
            {"kind": "object", "container": True, "allow_nested": True, "regex": r"^\s*companion\s+object(?:\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*))?\b", "default_name": "Companion"},
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^\s*(?:(?:public|private|internal|protected|open|abstract|final|sealed|data|value|inline|inner|annotation|enum|companion)\s+)*(?:enum\s+class|class|interface|object)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^\s*(?:(?:public|private|internal|protected|override|open|final|abstract|suspend|inline|infix|operator|tailrec|external|actual|expect)\s+)*fun\s+(?:<[^>{}()]+>\s*)?(?:[A-Za-z0-9_<>,\s?*]+\.)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?:\(|$)"},
            {"kind": "val", "prop": True, "regex": r"^\s*(?:(?:public|private|internal|protected|override|open|final|const|lateinit)\s+)*(?:val|var)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\b"},
        ],
    },
    ".java": {
        "mode": "brace",
        "triple_quotes": True,
        "annotation_prefixes": ["@"],
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^\s*(?:(?:public|private|protected|static|final|abstract|sealed|non-sealed)\s+)*(?:class|interface|enum|record)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^\s*(?:(?:public|private|protected|static|final|synchronized|abstract|native|default)\s+)+(?:<[^>]+>\s*)?[A-Za-z_][A-Za-z0-9_<>\[\].,?\s]*\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\("},
        ],
    },
    ".php": {
        "mode": "brace",
        "hash_comments": True,
        "triple_quotes": False,
        "annotation_prefixes": ["#[", "@"],
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^\s*(?:(?:abstract|final|readonly)\s+)*(?:class|interface|trait|enum)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^\s*(?:(?:public|private|protected|static|final|abstract)\s+)*function\s+&?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\("},
            {"kind": "const", "prop": True, "regex": r"^\s*(?:(?:public|private|protected)\s+)?const\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\b"},
            {"kind": "var", "prop": True, "regex": r"^\s*(?:(?:public|private|protected|static|readonly|var)\s+)+\$(?P<name>[A-Za-z_][A-Za-z0-9_]*)\b"},
        ],
    },
    ".blade.php": {
        "mode": "line",
        "patterns": [
            {"kind": "layout", "level": 1, "regex": r"^\s*@extends\(\s*['\"](?P<name>[^'\"]+)['\"]\s*\)"},
            {"kind": "section", "level": 2, "regex": r"^\s*@(?:section|push|prepend|component)\(\s*['\"](?P<name>[^'\"]+)['\"]", "end_regex": r"^\s*@(?:endsection|stop|show|endpush|endprepend|endcomponent)\b"},
        ],
    },
    ".js": {
        "mode": "brace",
        "backticks": True,
        "annotation_prefixes": ["@"],
        "patterns": [
            {"kind": "class", "container": True, "regex": r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?(?:class|interface|enum|namespace)\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)"},
            {"kind": "fun", "regex": r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*(?:<[^>]+>)?\s*\("},
            {"kind": "fun", "regex": r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][A-Za-z0-9_$]*)\s*(?::\s*[^=;]+)?=>"},
            {"kind": "fun", "inside_container": True, "regex": r"^\s*(?:(?:public|private|protected|static|async|override|readonly|get|set)\s+)*(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*(?:<[^>]+>)?\s*\([^;]*$"},
            {"kind": "type", "prop": True, "regex": r"^\s*(?:export\s+)?type\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*="},
        ],
    },
    ".vue": {
        "mode": "line",
        "patterns": [
            {"kind": "sfc", "level": 1, "regex": r"^\s*<(?P<name>template|script|style)\b[^>]*>", "end_regex": r"^\s*</(?:template|script|style)\s*>"},
        ],
    },
    ".cs": {
        "mode": "brace",
        "triple_quotes": True,
        "annotation_prefixes": ["["],
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^\s*(?:(?:public|private|internal|protected|static|abstract|sealed|partial|readonly)\s+)*(?:class|interface|struct|enum|record)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^\s*(?:(?:public|private|internal|protected|static|virtual|override|abstract|async|sealed|extern|new)\s+)+[A-Za-z_][A-Za-z0-9_<>\[\].,?\s]*\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?:<[^>]+>)?\s*\("},
        ],
    },
    ".dart": {
        "mode": "brace",
        "triple_quotes": True,
        "annotation_prefixes": ["@"],
        "patterns": [
            {"kind": "class", "container": True, "regex": r"^\s*(?:(?:abstract|base|final|interface|sealed|mixin)\s+)*(?:class|mixin|enum|extension)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "inside_container": True, "regex": r"^\s*(?:(?:static|external|override|Future|Stream|void|[A-Z][A-Za-z0-9_<>?]*)\s+)+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\("},
            {"kind": "fun", "regex": r"^\s*(?:void|bool|int|double|String|dynamic|var|Future<[^>]+>|Stream<[^>]+>|[A-Z][A-Za-z0-9_<>?]*)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\("},
        ],
    },
    ".go": {
        "mode": "brace",
        "backticks": True,
        "patterns": [
            {"kind": "struct", "container": True, "regex": r"^\s*type\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b"},
            {"kind": "fun", "regex": r"^\s*func\s+(?:\([^)]+\)\s*)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\("},
        ],
    },
    ".rs": {
        "mode": "brace",
        "single_quotes": False,
        "annotation_prefixes": ["#[", "#!["],
        "patterns": [
            {"kind": "struct", "container": True, "allow_nested": True, "regex": r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|mod)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "impl", "container": True, "allow_nested": True, "regex": r"^\s*(?:unsafe\s+)?impl(?:\s*<[^>]+>)?\s+(?:[A-Za-z0-9_:<>]+\s+for\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_:]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+|unsafe\s+|const\s+)?fn\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
        ],
    },
    ".c": {
        "mode": "brace",
        "patterns": [
            {"kind": "struct", "container": True, "regex": r"^\s*(?:typedef\s+)?(?:struct|enum|class|namespace)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "regex": r"^\s*(?:(?:static|inline|extern|virtual|constexpr)\s+)*[A-Za-z_][A-Za-z0-9_:*&\s<>]*\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*$"},
        ],
    },
    ".py": {
        "mode": "indent",
        "comment_prefix": "#",
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^class\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^(?:async\s+)?def\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "var", "prop": True, "regex": r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]+)?="},
        ],
    },
    ".gd": {
        "mode": "indent",
        "comment_prefix": "#",
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^(?:class_name|class)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^(?:static\s+)?func\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "var", "prop": True, "regex": r"^(?:@export(?:\([^)]*\))?\s+|@onready\s+)?(?:var|const|signal)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
        ],
    },
    ".swift": {
        "mode": "brace",
        "triple_quotes": True,
        "single_quotes": False,
        "annotation_prefixes": ["@"],
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^\s*(?:(?:public|internal|private|fileprivate|open|final)\s+)*(?:class|struct|enum|protocol|actor|extension)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^\s*(?:(?:public|internal|private|fileprivate|open|static|class|override|mutating|nonmutating)\s+)*func\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?:<[^>]+>)?\s*\("},
        ],
    },
    ".rb": {
        "mode": "indent",
        "comment_prefix": "#",
        "patterns": [
            {"kind": "class", "container": True, "allow_nested": True, "regex": r"^(?:class|module)\s+(?P<name>[A-Za-z_][A-Za-z0-9_:]*)"},
            {"kind": "fun", "allow_nested": True, "regex": r"^def\s+(?:self\.)?(?P<name>[A-Za-z_][A-Za-z0-9_]*[?!]?)"},
        ],
    },
    ".sql": {
        "mode": "line",
        "patterns": [
            {"kind": "ddl", "level": 1, "regex": r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMPORARY\s+)?(?:TABLE|VIEW|INDEX|FUNCTION|PROCEDURE|TRIGGER)\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>[`\"\w\.]+)"},
        ],
    },
    ".md": {
        "mode": "line",
        "fence_marker": "```",
        "patterns": [
            {"kind": "heading", "level_from_group": 1, "regex": r"^(#{1,4})\s+(?P<name>.+)$"},
        ],
    },
    ".toml": {
        "mode": "line",
        "patterns": [
            {"kind": "section", "level": 1, "regex": r"^\s*\[+(?P<name>[^\]]+)\]+\s*$"},
        ],
    },
}

BUILTIN_ALIASES = {
    ".kts": ".kt",
    ".ts": ".js",
    ".jsx": ".js",
    ".tsx": ".js",
    ".mjs": ".js",
    ".cjs": ".js",
    ".svelte": ".vue",
    ".cpp": ".c",
    ".h": ".c",
    ".hpp": ".c",
    ".ini": ".toml",
    ".conf": ".toml",
}
