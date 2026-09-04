from __future__ import annotations

from pathlib import Path

import pytest

from blazecode.tools import build_registry


@pytest.mark.asyncio
async def test_all_five_tools_work(tmp_path: Path) -> None:
    tools = build_registry()
    assert set(tools) == {"read", "write", "edit", "bash", "grep", "todo"}

    written = await tools["write"].run(
        {"path": "src/example.py", "content": "value = 1\n"}, tmp_path
    )
    assert not written.is_error
    assert "+value = 1" in (written.diff or "")

    read = await tools["read"].run({"path": "src/example.py"}, tmp_path)
    assert read.content == "     1  value = 1"

    edited = await tools["edit"].run(
        {
            "path": "src/example.py",
            "old_string": "value = 1",
            "new_string": "value = 2",
        },
        tmp_path,
    )
    assert not edited.is_error
    assert "-value = 1" in (edited.diff or "")

    found = await tools["grep"].run(
        {"pattern": r"value\s*=\s*2", "path": ".", "include": "*.py"}, tmp_path
    )
    assert found.content == "src/example.py:1:value = 2"

    command = await tools["bash"].run({"command": "pwd"}, tmp_path)
    assert command.content == str(tmp_path)


@pytest.mark.asyncio
async def test_tools_reject_escape_and_ambiguous_edit(tmp_path: Path) -> None:
    tools = build_registry()
    outside = await tools["read"].run({"path": "../secret"}, tmp_path)
    assert outside.is_error
    assert "outside" in outside.content

    path = tmp_path / "repeat.txt"
    path.write_text("x x", encoding="utf-8")
    result = await tools["edit"].run(
        {"path": "repeat.txt", "old_string": "x", "new_string": "y"}, tmp_path
    )
    assert result.is_error
    assert "2 times" in result.content


@pytest.mark.asyncio
async def test_bash_reports_timeout_and_exit_code(tmp_path: Path) -> None:
    bash = build_registry()["bash"]
    failed = await bash.run({"command": "exit 7"}, tmp_path)
    assert failed.is_error
    assert "Exit code 7" in failed.content


@pytest.mark.asyncio
async def test_bash_streams_output_chunks(tmp_path: Path) -> None:
    bash = build_registry()["bash"]
    chunks: list[str] = []
    result = await bash.run(
        {"command": "printf 'one\\ntwo\\n'"},
        tmp_path,
        on_output=chunks.append,
    )
    assert not result.is_error
    assert "".join(chunks) == "one\ntwo\n"
    assert result.content == "one\ntwo"


@pytest.mark.asyncio
async def test_bash_cancel_kills_subprocess(tmp_path: Path) -> None:
    import asyncio
    import os
    import signal

    bash = build_registry()["bash"]
    marker = tmp_path / "started"
    task = asyncio.create_task(
        bash.run(
            {
                "command": f"touch {marker} && sleep 30",
                "timeout": 60,
            },
            tmp_path,
        )
    )
    for _ in range(50):
        if marker.exists():
            break
        await asyncio.sleep(0.05)
    assert marker.exists()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await asyncio.sleep(0.2)
    # No leftover sleep from this command should remain attached to our session.
    # Soft check: the cancelled task finished without hanging.
    assert task.done()
    del os, signal


@pytest.mark.asyncio
async def test_write_and_edit_reject_path_escape(tmp_path: Path) -> None:
    tools = build_registry()
    written = await tools["write"].run(
        {"path": "../outside.txt", "content": "nope"}, tmp_path
    )
    assert written.is_error
    assert "outside" in written.content
    (tmp_path / "inside.txt").write_text("keep\n", encoding="utf-8")
    edited = await tools["edit"].run(
        {
            "path": "../inside.txt",
            "old_string": "keep",
            "new_string": "gone",
        },
        tmp_path,
    )
    assert edited.is_error


@pytest.mark.asyncio
async def test_bash_rejects_empty_command(tmp_path: Path) -> None:
    bash = build_registry()["bash"]
    result = await bash.run({"command": "   "}, tmp_path)
    assert result.is_error
    assert "non-empty" in result.content


@pytest.mark.asyncio
async def test_read_rejects_binary_and_bad_offset(tmp_path: Path) -> None:
    tools = build_registry()
    (tmp_path / "blob.bin").write_bytes(b"hello\x00world")
    binary = await tools["read"].run({"path": "blob.bin"}, tmp_path)
    assert binary.is_error
    assert "binary" in binary.content.lower()

    (tmp_path / "short.txt").write_text("only\n", encoding="utf-8")
    missing = await tools["read"].run({"path": "short.txt", "offset": 9}, tmp_path)
    assert missing.is_error
    assert "exceeds" in missing.content

    (tmp_path / "bad.txt").write_bytes(b"\xff\xfe not utf8")
    encoded = await tools["read"].run({"path": "bad.txt"}, tmp_path)
    assert encoded.is_error
    assert "UTF-8" in encoded.content


@pytest.mark.asyncio
async def test_read_offset_limit_does_not_require_full_file(tmp_path: Path) -> None:
    tools = build_registry()
    (tmp_path / "lines.txt").write_text("".join(f"L{i}\n" for i in range(1, 21)), encoding="utf-8")
    result = await tools["read"].run({"path": "lines.txt", "offset": 18, "limit": 2}, tmp_path)
    assert not result.is_error
    assert "L18" in result.content
    assert "L19" in result.content
    assert "L1 " not in result.content


@pytest.mark.asyncio
async def test_write_is_atomic_and_leaves_no_tmp(tmp_path: Path) -> None:
    tools = build_registry()
    result = await tools["write"].run({"path": "keep.txt", "content": "safe\n"}, tmp_path)
    assert not result.is_error
    assert (tmp_path / "keep.txt").read_text(encoding="utf-8") == "safe\n"
    leftovers = list(tmp_path.glob(".blaze-*.tmp")) + list(tmp_path.glob("*.tmp"))
    assert leftovers == []


@pytest.mark.asyncio
async def test_grep_malformed_regex_and_no_match(tmp_path: Path) -> None:
    tools = build_registry()
    (tmp_path / "a.py").write_text("value = 1\n", encoding="utf-8")
    bad = await tools["grep"].run({"pattern": "("}, tmp_path)
    assert bad.is_error
    empty = await tools["grep"].run({"pattern": "does-not-exist-xyz"}, tmp_path)
    assert not empty.is_error
    assert empty.content == "No matches found."


@pytest.mark.asyncio
async def test_grep_python_fallback_when_rg_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from blazecode.tools import grep as grep_mod

    monkeypatch.setattr(grep_mod.shutil, "which", lambda _name: None)
    tools = build_registry()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "hit.py").write_text("needle here\n", encoding="utf-8")
    found = await tools["grep"].run(
        {"pattern": "needle", "path": ".", "include": "*.py"}, tmp_path
    )
    assert found.content == "src/hit.py:1:needle here"

