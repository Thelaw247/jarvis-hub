"""v0.35.0: Jarvis can see a folder before he acts. 29 Nov: asked to check the Assignment 4 folder for computer
science and make the files the rubric asks for, he talked about Canvas, because he had no way to look."""
import asyncio
import zipfile
from types import SimpleNamespace

import pytest

from jarvis.tools.base import ToolError
from jarvis.tools.look import handler


class Courses:
    def __init__(self, root):
        self.root, self.rows = root, [{"course": "CSC 101", "title": "Intro to Computing"}, {"course": "ART 101", "title": "Drawing"}]

    def courses(self): return self.rows
    def course(self, code): return next((r for r in self.rows if r["course"].replace(" ", "").lower() == code.replace(" ", "").lower()), None)
    def due(self, now, days=14): return []


def world(tmp_path):
    cc_root = tmp_path / "Class Content"
    a4 = cc_root / "CSC 101 - Intro to Computing" / "Assignments & Labs" / "Assignment 4"
    (a4 / "a4provided").mkdir(parents=True)
    (a4 / "A4.pdf").write_bytes(b"%PDF" + bytes(3000))
    (a4 / "a4provided" / "q1.py").write_text("print(1)")
    with zipfile.ZipFile(a4 / "a4solution.zip", "w") as z:
        z.writestr("a4q1.py", "x")
        z.writestr("a4q2.py", "y")
    (cc_root / "CSC 101 - Intro to Computing" / "Assignments & Labs" / "Assignment 5").mkdir()
    (cc_root / "ART 101 - Drawing" / "Lectures").mkdir(parents=True)
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Downloads" / "rubric final.docx").write_bytes(b"x")
    return Courses(cc_root), {"class_content": cc_root, "downloads": tmp_path / "Downloads"}


def test_he_sees_the_assignment_folder_with_what_is_in_it_and_inside_the_zip(tmp_path):
    cc, table = world(tmp_path)
    for ask in ("csc 101 assignment 4", "the assignment 4 folder for CSC 101", "assignment 4 intro to computing"):
        seen = handler.look(ask, "", cc, table)
        assert seen.startswith("Class Content > CSC 101 - Intro to Computing > Assignments & Labs > Assignment 4:\n(its path: ") and str(tmp_path) in seen
        assert "a4provided/  (1 inside)" in seen and "  q1.py" in seen and "A4.pdf  (3 KB, changed" in seen
        assert "holds 2 files: a4q1.py, a4q2.py" in seen and "Assignment 5" not in seen
        assert "read_document" in seen and "after you have read the instructions" in seen


def test_a_course_alone_a_place_a_search_and_a_folder_that_is_not_there(tmp_path):
    cc, table = world(tmp_path)
    assert "Assignments & Labs/  (2 inside)" in handler.look("csc 101", "", cc, table)
    assert handler.look("downloads", "", cc, table).startswith("Downloads:") and "rubric final.docx" in handler.look("downloads", "", cc, table)
    found = handler.look("csc 101", "solution", cc, table)
    assert "a4solution.zip" in found and "in Assignments & Labs/Assignment 4" in found and "A4.pdf" not in found
    assert "nothing named like 'submission'" in handler.look("csc 101 assignment 4", "submission", cc, table)   # he says so, he doesn't guess
    with pytest.raises(ToolError, match="couldn't tell which folder"):
        handler.look("my taxes", "", cc, table)
    with pytest.raises(ToolError):
        handler.look("downloads/../../secrets", "", cc, table)                       # never out of his four places


def test_it_changes_nothing_and_only_looks_from_the_laptop_it_runs_on(tmp_path):
    cc, table = world(tmp_path)
    before = sorted(p.as_posix() for p in tmp_path.rglob("*"))
    handler.look("csc 101 assignment 4", "", cc, table)
    assert sorted(p.as_posix() for p in tmp_path.rglob("*")) == before
    far = SimpleNamespace(here=False, hands=object(), classes=cc)
    with pytest.raises(ToolError, match="other laptop"):
        asyncio.run(handler.run({"where": "csc 101"}, far))
    from jarvis.tools.voice import ROUTING

    assert "Look before you act" in ROUTING and "Never create a file" in ROUTING
