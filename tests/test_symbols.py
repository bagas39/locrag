# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
import json
import unittest

from locrag.symbols import chunk_file, extract_symbols, find_owner_symbol


class TestSymbols(unittest.TestCase):
    def test_brace_engine_typescript_and_kotlin(self):
        ts_code = """
export class AuthService {
  async verifyToken(token: string): Promise<boolean> {
    if (!token) {
      return false;
    }
    return token.length > 5;
  }
}

export const helperArrow = (x: number) => {
  return x * 2;
};
""".lstrip()
        syms = extract_symbols(ts_code, "src/auth.ts")
        qnames = [s["qualified_name"] for s in syms]
        self.assertIn("AuthService", qnames)
        self.assertIn("AuthService.verifyToken", qnames)
        self.assertIn("helperArrow", qnames)

        kt_code = """
@Singleton
class PlayerController {
    companion object {
        const val TAG = "Player"
    }

    suspend fun loadTrack(id: String) {
        println(id)
    }
}
""".lstrip()
        kt_syms = extract_symbols(kt_code, "app/PlayerController.kt", include_props=True)
        kt_q = [s["qualified_name"] for s in kt_syms]
        self.assertIn("PlayerController", kt_q)
        self.assertIn("PlayerController.Companion", kt_q)
        self.assertIn("PlayerController.loadTrack", kt_q)

    def test_indent_engine_python_and_gdscript(self):
        py_code = '''
MAX_RETRIES = 3

class Worker:
    """Docstring with def fake_inside(): pass"""

    def run(self, x: int) -> int:
        def inner():
            return x + 1
        return inner()

async def fetch_all():
    return []
'''.lstrip()
        syms = extract_symbols(py_code, "worker.py", include_props=True)
        qnames = [s["qualified_name"] for s in syms]
        self.assertIn("MAX_RETRIES", qnames)
        self.assertIn("Worker", qnames)
        self.assertIn("Worker.run", qnames)
        self.assertIn("Worker.run.inner", qnames)
        self.assertIn("fetch_all", qnames)
        self.assertNotIn("fake_inside", qnames)
        self.assertEqual(find_owner_symbol(syms, 8), "Worker.run.inner")

        gd_code = """
class_name Enemy
@export var speed: float = 10.0

func _ready():
\tpass
""".lstrip()
        gd_syms = extract_symbols(gd_code, "enemy.gd", include_props=True)
        self.assertIn("Enemy", [s["name"] for s in gd_syms])
        self.assertIn("_ready", [s["name"] for s in gd_syms])

    def test_line_engine_markdown_vue_and_custom_rules(self):
        md_code = """
# Top Heading

```python
# Not a heading inside fence
```

## Sub Section
Details here.
""".lstrip()
        md_syms = extract_symbols(md_code, "README.md")
        self.assertEqual([s["qualified_name"] for s in md_syms], ["Top Heading", "Top Heading > Sub Section"])

        vue_code = """
<template>
  <div>Hi</div>
</template>
<script setup>
export const x = 1;
</script>
""".lstrip()
        vue_syms = extract_symbols(vue_code, "App.vue")
        self.assertEqual([s["name"] for s in vue_syms], ["template", "script"])

        custom = {
            ".mylang": {
                "mode": "brace",
                "hash_comments": True,
                "patterns": [
                    {"kind": "module", "container": True, "regex": r"^\s*module\s+(?P<name>[A-Za-z_]\w*)"},
                    {"kind": "fn", "regex": r"^\s*fn\s+(?P<name>[A-Za-z_]\w*)\s*\("},
                ],
            }
        }
        my_code = "module Core {\n  fn boot() {\n  }\n}\n"
        custom_syms = extract_symbols(my_code, "main.mylang", custom_rules=custom)
        self.assertEqual([s["qualified_name"] for s in custom_syms], ["Core", "Core.boot"])

    def test_ipynb_chunking(self):
        nb = {
            "cells": [
                {"cell_type": "markdown", "source": ["# Experiment\n"], "outputs": []},
                {"cell_type": "code", "source": ["print(42)\n"], "outputs": [{"text": ["42\n"]}]},
            ]
        }
        chunks = chunk_file(json.dumps(nb), "notebooks/test.ipynb")
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0]["symbol"], "cell_1")
        self.assertIn("42", chunks[1]["content"])

    def test_swift_and_ruby_rules(self):
        swift_code = """
@MainActor
public final class SessionManager {
    public func refreshToken(force: Bool) async throws {
        print(force)
    }
}
""".lstrip()
        sw_syms = extract_symbols(swift_code, "Sources/SessionManager.swift")
        self.assertEqual([s["qualified_name"] for s in sw_syms], ["SessionManager", "SessionManager.refreshToken"])

        rb_code = """
module Auth
  class Guard
    def self.verify!(token)
      !token.nil?
    end

    def active?
      true
    end
  end
end
""".lstrip()
        rb_syms = extract_symbols(rb_code, "lib/auth_guard.rb")
        rb_q = [s["qualified_name"] for s in rb_syms]
        self.assertIn("Auth", rb_q)
        self.assertIn("Auth.Guard", rb_q)
        self.assertIn("Auth.Guard.verify!", rb_q)
        self.assertIn("Auth.Guard.active?", rb_q)


if __name__ == "__main__":
    unittest.main()
