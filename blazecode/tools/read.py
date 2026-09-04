from __future__ import annotations

from pathlib import Path
from typing import Any

from blazecode.tools.base import OutputCallback, Tool, ToolResult, error_result, resolve_path


class ReadTool(Tool):
    name = "read"
    description = "Read a UTF-8 text file with optional line offset and limit. Use after grep."
    schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File path to read."},
            "offset": {
                "type": "integer",
                "minimum": 1,
                "default": 1,
                "description": "First one-based line to return.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 5000,
                "default": 1000,
                "description": "Maximum number of lines to return.",
            },
        },
        "required": ["path"],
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
            if not path.is_file():
                raise ValueError(f"not a file: {arguments['path']}")
            offset = int(arguments.get("offset", 1))
            limit = int(arguments.get("limit", 1000))
            if offset < 1 or limit < 1 or limit > 5000:
                raise ValueError("offset/limit are outside the allowed range")
            with path.open("rb") as raw:
                sample = raw.read(8192)
            if b"\x00" in sample:
                raise ValueError("binary files cannot be read")
            numbered: list[str] = []
            seen = 0
            with path.open("r", encoding="utf-8", newline="") as handle:
                for number, line in enumerate(handle, start=1):
                    seen = number
                    if number < offset:
                        continue
                    if len(numbered) >= limit:
                        break
                    text = line.rstrip("\r\n")
                    if len(text) > 32_000:
                        text = text[:32_000] + "…"
                    numbered.append(f"{number:>6}  {text}")
            if offset > seen and seen:
                return ToolResult(
                    f"Error: offset {offset} exceeds file length {seen}",
                    is_error=True,
                )
            return ToolResult("\n".join(numbered) or "(empty file)")
        except UnicodeDecodeError as exc:
            return ToolResult(f"Error: file is not valid UTF-8: {exc}", is_error=True)
        except (KeyError, OSError, ValueError) as exc:
            return error_result(exc)
