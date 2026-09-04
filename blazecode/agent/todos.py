from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TodoStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


_MARK = {
    TodoStatus.PENDING: "○",
    TodoStatus.IN_PROGRESS: "◐",
    TodoStatus.COMPLETED: "✓",
}
_ITEM_RE = re.compile(r"^(\d+)\. \[([^\]]+)\] (.+)$")


@dataclass(slots=True)
class TodoItem:
    id: str
    content: str
    status: TodoStatus = TodoStatus.PENDING


@dataclass(slots=True)
class TodoList:
    items: list[TodoItem] = field(default_factory=list)
    _counter: int = 0

    def clear(self) -> None:
        self.items.clear()
        self._counter = 0

    def replace(self, entries: list[tuple[str, str]]) -> list[TodoItem]:
        items: list[TodoItem] = []
        counter = 0
        for content, status_name in entries:
            text = content.strip()
            if not text:
                continue
            counter += 1
            items.append(TodoItem(id=str(counter), content=text, status=_parse_status(status_name)))
        if not items:
            raise ValueError("replace requires a non-empty items list")
        if sum(1 for item in items if item.status is TodoStatus.IN_PROGRESS) > 1:
            raise ValueError("at most one todo may be in_progress")
        self.items = items
        self._counter = counter
        return list(self.items)

    def restore(self, messages: Sequence[Any]) -> None:
        self.clear()
        last = ""
        for message in messages:
            if getattr(message, "role", None) != "tool":
                continue
            if (getattr(message, "name", None) or "") != "todo":
                continue
            content = getattr(message, "content", None) or ""
            if not str(content).strip() or str(content).lstrip().startswith("Error:"):
                continue
            last = str(content)
        if not last:
            return
        block: list[tuple[str, str]] = []
        seen: set[str] = set()
        for line in last.splitlines():
            match = _ITEM_RE.match(line.strip())
            if not match:
                continue
            item_id, status, content = match.group(1), match.group(2), match.group(3)
            if item_id in seen:
                block = [(content, status)]
                seen = {item_id}
            else:
                block.append((content, status))
                seen.add(item_id)
        if not block:
            return
        try:
            self.replace(block)
        except ValueError:
            self.clear()

    def update(self, item_id: str, *, content: str | None = None, status: str | None = None) -> TodoItem:
        item = self._get(item_id)
        if content is not None and content.strip():
            item.content = content.strip()
        if status is not None:
            item.status = _parse_status(status)
        return item

    def _get(self, item_id: str) -> TodoItem:
        for item in self.items:
            if item.id == item_id:
                return item
        raise KeyError(f"unknown todo id: {item_id}")

    def render(self) -> str:
        if not self.items:
            return ""
        lines = []
        for item in self.items:
            lines.append(f"  {_MARK[item.status]} {item.content}")
        return "\n".join(lines)

    def summary(self) -> str:
        if not self.items:
            return "No todos."
        lines = [f"{item.id}. [{item.status.value}] {item.content}" for item in self.items]
        return "\n".join(lines)


def _parse_status(value: str) -> TodoStatus:
    token = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "pending": TodoStatus.PENDING,
        "todo": TodoStatus.PENDING,
        "in_progress": TodoStatus.IN_PROGRESS,
        "doing": TodoStatus.IN_PROGRESS,
        "active": TodoStatus.IN_PROGRESS,
        "completed": TodoStatus.COMPLETED,
        "done": TodoStatus.COMPLETED,
        "complete": TodoStatus.COMPLETED,
    }
    if token not in aliases:
        raise ValueError(f"invalid todo status: {value!r}")
    return aliases[token]
