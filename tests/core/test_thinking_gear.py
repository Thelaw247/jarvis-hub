"""v0.36.0, the thinking gear (JARVIS_DESIGN_THINKS_FIRST.md): jobs are thought through on Opus, new files are held
aside until his one yes, nothing is made twice, and lessons are kept for the next job."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from jarvis.reach import files, jobs
from jarvis.tasks import runner
from jarvis.tools.apply_job import handler as apply_job
from jarvis.tools.base import ToolError
from jarvis.tools.draft import handler as draft
from jarvis.tools.learn import handler as learn

A4 = "CSC 101 - Intro to Computing/Assignments & Labs/Assignment 4"


def world(tmp_path):
    root, cc = tmp_path / "Jarvis", tmp_path / "Class Content"
    (cc / A4).mkdir(parents=True)
    (cc / A4 / "A4.pdf").write_bytes(b"%PDF")
    (cc / A4 / "a4q1.py").write_text("# his own start")
    return root, {"class_content": cc}


def test_drafts_are_held_aside_checked_at_once_and_go_in_on_one_yes(tmp_path):
    root, table = world(tmp_path)
    said = jobs.stage(root, "task-1", {"place": "class_content", "path": f"{A4}/a4q2.py", "content": "print(2)\n"}, table)
    jobs.stage(root, "task-1", {"place": "class_content", "path": f"{A4}/hand-in/readme.txt", "content": "notes"}, table)
    assert "It goes into his folder when he says yes" in said
    assert not (table["class_content"] / A4 / "a4q2.py").exists()                    # nothing in his folder yet
    for clash, why in ((f"{A4}/a4q1.py", "already exists"), (f"{A4}/A4.txt", "already has A4.pdf"),
                       (f"{A4}/a4q2.py", "already drafted"), (f"{A4}/run.exe", "kinds of file"), ("../x.py", "")):
        with pytest.raises(files.Refused, match=why):
            jobs.stage(root, "task-1", {"place": "class_content", "path": clash, "content": "x"}, table)
    assert jobs.latest(root) == "task-1" and len(jobs.describe(root, "task-1", table)) == 2
    (table["class_content"] / A4 / "hand-in").mkdir()
    (table["class_content"] / A4 / "hand-in" / "readme.txt").write_text("he made this in the meantime")
    out = jobs.apply(root, "task-1", table, log=root / "undo" / "files.jsonl")
    assert len(out["made"]) == 1 and out["made"][0].endswith("a4q2.py") and out["failed"][0][0].endswith("readme.txt")
    assert (table["class_content"] / A4 / "a4q2.py").read_text() == "print(2)\n"
    assert (table["class_content"] / A4 / "hand-in" / "readme.txt").read_text() == "he made this in the meantime"   # never overwritten
    assert [d["path"] for d in jobs.staged(root, "task-1")] == [f"{A4}/hand-in/readme.txt"]
    assert jobs.apply(root, "task-1", table)["made"] == []                           # a second yes makes nothing twice


def test_the_tools_a_task_drafts_he_says_yes_once(tmp_path, monkeypatch):
    root, table = world(tmp_path)
    monkeypatch.setattr(files, "places", lambda *a, **k: table)
    inside = SimpleNamespace(root=root, job="task-7")
    asyncio.run(draft.run({"place": "class_content", "path": f"{A4}/a4q3.py", "content": "print(3)"}, inside))
    with pytest.raises(ToolError, match="already exists"):
        asyncio.run(draft.run({"place": "class_content", "path": f"{A4}/a4q1.py", "content": "x"}, inside))
    with pytest.raises(ToolError, match="inside a task"):
        asyncio.run(draft.run({"place": "class_content", "path": f"{A4}/a.py", "content": "x"}, SimpleNamespace(root=root, job="")))
    voice = SimpleNamespace(root=root)
    asked = asyncio.run(apply_job.run({}, voice))
    assert "nothing is in his folders yet" in asked.content and "a4q3.py" in asked.content
    assert not (table["class_content"] / A4 / "a4q3.py").exists()
    done = asyncio.run(apply_job.run({"confirmed": True}, voice))
    assert done.content.startswith("In place:") and (table["class_content"] / A4 / "a4q3.py").is_file()
    with pytest.raises(ToolError, match="No job has files waiting"):
        asyncio.run(apply_job.run({"confirmed": True}, voice))


def test_lessons_are_kept_per_area_and_read_before_the_next_job(tmp_path):
    root, _ = world(tmp_path)
    ctx = SimpleNamespace(root=root)
    out = asyncio.run(learn.run({"area": "CMPT 142", "lesson": "Hand-ins go in the assignment's own folder,\n beside the PDF."}, ctx))
    assert out.content.startswith("Noted for CMPT 142")
    assert "Already noted" in asyncio.run(learn.run({"area": "CMPT 142", "lesson": "Hand-ins go in the assignment's own folder, beside the PDF."}, ctx)).content
    with pytest.raises(ToolError):
        asyncio.run(learn.run({"area": "x", "lesson": "no"}, ctx))
    page = (root / "briefs" / "cmpt-142.md").read_text()
    assert page.count("beside the PDF") == 1 and "\n- 20" in page
    assert "beside the PDF" in jobs.briefs(root)


class Courses:
    def __init__(self, root): self.root = root
    def courses(self): return [{"course": "CSC 101", "title": "Intro to Computing"}]
    def course(self, code): return self.courses()[0]


def test_the_job_runs_on_opus_with_the_loop_the_map_and_the_briefs_and_always_asks_about_drafts(tmp_path):
    root, table = world(tmp_path)
    jobs.learn(root, "class content", "Use the organiser that is already there.")
    page = root / "briefs" / "skills" / "class-content" / "SKILL.md"
    page.parent.mkdir(parents=True)
    page.write_text('---\nname: class-content\ndescription: "The map of his Class Content folder: how folders are named."\n---\nbody')
    seen, said, shown = {}, [], []

    async def agent(task, note, opts):
        seen.update(note=note, cap=opts["cap"])
        jobs.stage(root, task.id, {"place": "class_content", "path": f"{A4}/a4q4.py", "content": "print(4)"}, table)
        return "The PDF asks for four files; three were there.\n\nDetails follow.", 0.42

    async def announce(text, context=None): said.append(text)
    async def publish(kind, data): shown.append(kind)

    ctx = SimpleNamespace(classes=Courses(table["class_content"]), allowed_roots=(), browser=None)

    async def scene():
        r = runner.TaskRunner(root, registry=None, make_ctx=lambda origin: ctx, keyed=None, publish=publish, announce=announce, agent=agent)
        t = await r.start("task", "set up my Assignment 4 hand-in for CSC 101")
        await t.handle
        return t

    task = asyncio.run(scene())
    assert runner.THINK_MODEL == "claude-opus-5-5" and seen["cap"] == 4.0 and task.state == "done"
    for part in ("1. ORIENT", "2. PLAN", "4. CHECK", "5. LEARN", "mcp__jarvis__draft", "never make a file",
                 "Use the organiser that is already there.", "## CSC 101 - Intro to Computing", "Assignments & Labs/ (1): Assignment 4"):
        assert part in seen["note"], part
    assert "- briefs/skills/class-content/SKILL.md: The map of his Class Content folder: how folders are named." in seen["note"]
    assert "body" not in seen["note"].split("# His skills")[1]                       # listed, not pasted: read on demand
    assert "not allowed in this version" not in seen["note"] and "not allowed in this version" in runner.RESEARCH_NOTE
    assert said == ["The PDF asks for four files; three were there. 1 file is ready. Shall I put them in?"]
    job = json.loads((root / "jobs" / task.id / "job.json").read_text())
    assert job["state"] == "done" and job["drafts"] == [f"{A4}/a4q4.py"] and job["cost_usd"] == 0.42
