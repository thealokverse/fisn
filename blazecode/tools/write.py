from __future__ import annotations

from pathlib import Path
from typing import Any

from blazecode.tools.base import (
    OutputCallback,
    Tool,
    ToolResult,
    atomic_write_text,
    diff_stats,
    error_result,
    resolve_path,
)

_DIFF_CHAR_LIMIT = 200_000


class WriteTool(Tool):
    name = "write"
    mutating = True
    description = "Create a new file or replace an entire file. Prefer edit for existing files."
    schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path to write."},
            "content": {"type": "string", "description": "Complete new file content."},
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    }

    async def run(
        self,
        arguments: dict[str, Any],
        cwd: Path,
        *,
        on_output: OutputCallback | None = None,
    ) -> ToolResult:
        from difflib import unified_diff

        try:
            path = resolve_path(cwd, str(arguments["path"]), must_exist=False)
            content = arguments["content"]
            if content is None:
                raise ValueError("content is required")
            if not isinstance(content, str):
                content = str(content)
            old = ""
            if path.exists():
                try:
                    old = path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    old = path.read_bytes().decode("utf-8", errors="replace")
            atomic_write_text(path, content)
            relative = path.relative_to(cwd.resolve())
            if len(old) + len(content) > _DIFF_CHAR_LIMIT:
                diff = f"(diff omitted for large file: {relative})"
            else:
                diff = "".join(
                    unified_diff(
                        old.splitlines(keepends=True),
                        content.splitlines(keepends=True),
                        fromfile=f"a/{relative}",
                        tofile=f"b/{relative}",
                    )
                )
            added, removed = diff_stats(diff)
            return ToolResult(
                f"Wrote {relative}",
                diff=diff,
                metadata={"path": str(relative), "added": added, "removed": removed},
            )
        except (KeyError, OSError, UnicodeDecodeError, UnicodeEncodeError, ValueError) as exc:
            return error_result(exc)
