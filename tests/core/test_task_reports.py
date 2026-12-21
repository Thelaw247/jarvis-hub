"""13 Dec, two things from the snowboard research: the whole result goes back to the conversation (not just the line
that is said), and an agent that dies at the start does not switch tasks back to the slow way for the rest of the day."""
from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

import pytest

from jarvis.tasks import TaskRunner
from jarvis.tasks import runner as runner_mod
from jarvis.tools import Registry, ToolContext


def make(agent=None):
    told = []

    async def publish(kind, data):
        pass

    async def announce(text, context=None):
        told.append((text, context))
    r = TaskRunner(Path("/tmp/jarvis-test"), Registry(), lambda origin="task": ToolContext(root=Path("."), origin=origin),
                   keyed=None, publish=publish, announce=announce, agent=agent, picture=None)
    return r, told


def test_the_whole_result_goes_back_with_the_spoken_line():
    async def agent(task, note, opts):
        return ("The ThirtyTwo Gemini is the softest.\n\n- [ThirtyTwo Gemini](https://shop.example/gemini)\n\n"
                "Sources: https://whitelines.com"), 0.1

    async def main():
        r, told = make(agent)
        t = await r.start("research", "soft snowboards")
        await t.handle
        return told

    told = asyncio.run(main())
    said, context = told[-1]
    assert said == "The ThirtyTwo Gemini is the softest."
    assert "soft snowboards" in context and "https://shop.example/gemini" in context


def test_a_failed_task_is_told_without_a_result():
    async def agent(task, note, opts):
        raise RuntimeError("nope")

    async def main():
        r, told = make(agent)
        t = await r.start("research", "anything")
        await t.handle
        return told

    told = asyncio.run(main())
    assert told[-1][0].startswith("That research didn't finish") and told[-1][1] is None


@pytest.fixture
def fake_sdk(monkeypatch):
    sdk = types.ModuleType("claude_agent_sdk")

    class ClaudeAgentOptions:
        def __init__(self, **kw):
            self.kw = kw

    class ResultMessage:
        pass

    async def query(**kw):
        if False:
            yield None

    sdk.ClaudeAgentOptions, sdk.ResultMessage, sdk.query = ClaudeAgentOptions, ResultMessage, query
    sdk.create_sdk_mcp_server = lambda *a, **kw: object()
    sdk.tool = lambda *a, **kw: (lambda f: f)
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    return sdk


class Keyed:
    async def call(self, fn):
        return await fn("key")


def test_an_agent_that_dies_at_the_start_does_not_bring_the_freeze_back(fake_sdk, monkeypatch, tmp_path):
    class ProcessError(Exception):
        exit_code = 1

    async def dies(make):
        raise ProcessError("died")

    monkeypatch.setattr(runner_mod, "_own_loop", dies)
    r = TaskRunner(tmp_path, Registry(), lambda origin="task": ToolContext(root=tmp_path, origin=origin), keyed=Keyed())
    task = runner_mod.Task(id="task-120000-1", kind="research", goal="x", args={}, cap_usd=0.3)
    with pytest.raises(ProcessError):
        asyncio.run(r._sdk_agent(task, "note", {"cap": 0.3}))
    assert r._thread_ok is None          # not decided: the next research still runs beside Jarvis


def test_a_loop_that_cannot_run_the_agent_falls_back_once(fake_sdk, monkeypatch, tmp_path):
    async def cannot(make):
        raise NotImplementedError

    monkeypatch.setattr(runner_mod, "_own_loop", cannot)
    r = TaskRunner(tmp_path, Registry(), lambda origin="task": ToolContext(root=tmp_path, origin=origin), keyed=Keyed())
    task = runner_mod.Task(id="task-120000-2", kind="research", goal="x", args={}, cap_usd=0.3)
    asyncio.run(r._sdk_agent(task, "note", {"cap": 0.3}))
    assert r._thread_ok is False
