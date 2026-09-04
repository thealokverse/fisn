from __future__ import annotations

from difflib import unified_diff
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


class EditTool(Tool):
    name = "edit"
    mutating = True
    description = (
        "Replace an exact string in an existing UTF-8 file. Read first; "
        "prefer this over write for existing files."
    )
    schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Existing file path."},
            "old_string": {"type": "string", "description": "Exact text to replace."},
            "new_string": {"type": "string", "description": "Replacement text."},
            "replace_all": {
                "type": "boolean",
                "default": False,
                "description": "Replace every occurrence instead of requiring one.",
            },
        },
        "required": ["path", "old_string", "new_string"],
        "additionalProperties": False,
    }

    async def run(
        self,
        arguments: dict[str, Any],
        cwd: Path,
        *,
        on_output: OutputCallback | None = None,
    ) -> ToolResult:
        try:
            path = resolve_path(cwd, str(arguments["path"]))
            old_string = arguments["old_string"]
            new_string = arguments["new_string"]
            replace_all = arguments.get("replace_all", False)
            if not isinstance(old_string, str) or not isinstance(new_string, str):
                raise ValueError("old_string and new_string must be strings")
            if not isinstance(replace_all, bool):
                raise ValueError("replace_all must be a boolean")
            if not old_string:
                raise ValueError("old_string cannot be empty")
            try:
                old_content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(f"file is not valid UTF-8: {exc}") from exc
            occurrences = old_content.count(old_string)
            if occurrences == 0:
                raise ValueError(
                    "old_string was not found. Re-read the file and match "
                    "whitespace and indentation exactly, then retry."
                )
            if occurrences > 1 and not replace_all:
                raise ValueError(
                    f"old_string occurs {occurrences} times; provide more context "
                    "or set replace_all"
                )
            new_content = old_content.replace(
                old_string, new_string, -1 if replace_all else 1
            )
            atomic_write_text(path, new_content)
            relative = path.relative_to(cwd.resolve())
            diff = "".join(
                unified_diff(
                    old_content.splitlines(keepends=True),
                    new_content.splitlines(keepends=True),
                    fromfile=f"a/{relative}",
                    tofile=f"b/{relative}",
                )
            )
            added, removed = diff_stats(diff)
            return ToolResult(
                f"Edited {relative}",
                diff=diff,
                metadata={"path": str(relative), "added": added, "removed": removed},
            )
        except (KeyError, OSError, UnicodeDecodeError, UnicodeEncodeError, ValueError) as exc:
            return error_result(exc)
