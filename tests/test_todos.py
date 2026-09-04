from __future__ import annotations

from pathlib import Path

import pytest

from blazecode.agent.runtime import compact_api
from blazecode.agent.todos import TodoList, TodoStatus
from blazecode.config.settings import Provider, Settings
from blazecode.session.message import Message
from blazecode.tools.todo import TodoTool


def test_todo_tool_definition_tells_the_model_when_to_plan() -> None:
    from blazecode.tools import TOOLS

    description = TOOLS["todo"].description.lower()
    assert "replace" in description
    assert "update" in description
    assert "multi-step" in description


def test_todo_list_replace_update_render() -> None:
    todos = TodoList()
    todos.replace(
        [
            ("inspect auth", "completed"),
            ("implement login", "in_progress"),
            ("add tests", "pending"),
        ]
    )
    rendered = todos.render()
    assert "✓ inspect auth" in rendered
    assert "◐ implement login" in rendered
    assert "○ add tests" in rendered
    todos.update("2", status="completed")
    todos.update("3", status="in_progress")
    assert todos.items[1].status is TodoStatus.COMPLETED
    assert todos.items[2].status is TodoStatus.IN_PROGRESS


@pytest.mark.asyncio
async def test_todo_tool_actions(tmp_path: Path) -> None:
    store = TodoList()
    tool = TodoTool(store)
    replaced = await tool.run(
        {
            "action": "replace",
            "items": [
                {"content": "one", "status": "pending"},
                {"content": "two", "status": "in_progress"},
            ],
        },
        tmp_path,
    )
    assert not replaced.is_error
    assert "one" in replaced.content
    listed = await tool.run({"action": "list"}, tmp_path)
    assert "two" in listed.content
    updated = await tool.run(
        {"action": "update", "id": "1", "status": "completed"}, tmp_path
    )
    assert not updated.is_error
    assert store.items[0].status is TodoStatus.COMPLETED


def test_todo_restore_reads_last_successful_tool_result() -> None:
    todos = TodoList()
    todos.restore(
        [
            Message("user", "do the work"),
            Message(
                "tool",
                "1. [in_progress] first\n2. [pending] second",
                name="todo",
            ),
            Message("tool", "Error: user denied approval", name="todo"),
            Message(
                "tool",
                "1. [completed] first\n\n1. [completed] first\n2. [in_progress] second",
                name="todo",
            ),
        ]
    )
    assert [item.content for item in todos.items] == ["first", "second"]
    assert todos.items[0].status is TodoStatus.COMPLETED
    assert todos.items[1].status is TodoStatus.IN_PROGRESS


def test_todo_restore_ignores_missing_or_corrupt_history() -> None:
    todos = TodoList()
    todos.replace([("keep", "pending")])
    todos.restore([])
    assert todos.items == []
    todos.restore([Message("tool", "not a list", name="todo")])
    assert todos.items == []


def test_compact_api_includes_current_todos() -> None:
    todos = TodoList()
    todos.replace([("inspect", "in_progress"), ("edit", "pending")])
    settings = Settings(
        "test",
        "model",
        "off",
        [Provider("test", "https://example.test/v1", "none", ["model"])],
    )
    payload = compact_api("system", [Message("user", "go")], todos, settings, None)
    assert payload[0]["role"] == "system"
    assert "Current todos:" in payload[0]["content"]
    assert "inspect" in payload[0]["content"]


@pytest.mark.asyncio
async def test_todo_tool_rejects_status_aliases_as_multiple_in_progress(
    tmp_path: Path,
) -> None:
    tool = TodoTool(TodoList())
    result = await tool.run(
        {
            "action": "replace",
            "items": [
                {"content": "a", "status": "doing"},
                {"content": "b", "status": "active"},
            ],
        },
        tmp_path,
    )
    assert result.is_error
    assert "in_progress" in result.content


@pytest.mark.asyncio
async def test_todo_tool_rejects_multiple_in_progress(tmp_path: Path) -> None:
    tool = TodoTool(TodoList())
    result = await tool.run(
        {
            "action": "replace",
            "items": [
                {"content": "a", "status": "in_progress"},
                {"content": "b", "status": "in_progress"},
            ],
        },
        tmp_path,
    )
    assert result.is_error
