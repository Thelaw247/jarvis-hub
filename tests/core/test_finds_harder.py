"""v0.61.0: what the Bar's breaking-point level (21 Dec) found in his file search. Folder words count ("the chem
worksheet" is in CHEM 142), a near miss beats "nothing", his files can be searched for what they SAY, an
assignment opens its questions and the newest copy of his own work, and a newer copy elsewhere is mentioned."""
import asyncio
import os
import time
from types import SimpleNamespace

from jarvis.reach import index, ls, workfiles
from jarvis.tools.where_is import handler as where_is
from jarvis.tools.work_on import handler as work_on

DAY = 86_400


def tree(tmp_path):
    now = time.time()
    places = {"class_content": tmp_path / "Desktop" / "Class Content", "desktop": tmp_path / "Desktop",
              "documents": tmp_path / "Documents", "downloads": tmp_path / "Downloads"}
    for rel, age, text in [
        ("Desktop/Class Content/CHEM 142 - Chemistry/Assignments & Labs/Lab Worksheets/Worksheet 7 - Titration (marked by TA).pdf", 4, None),
        ("Desktop/Class Content/GE 122 - Statics/Assignments & Labs/Assignment 5/A5 my work - draft.pdf", 6, None),
        ("Desktop/Class Content/GE 122 - Statics/Assignments & Labs/Assignment 5/A5 my work FINAL.pdf", 3, None),
        ("Desktop/Class Content/GE 122 - Statics/Assignments & Labs/Assignment 5/A5 my work FINAL (2).pdf", 1, None),
        ("Desktop/Class Content/GE 122 - Statics/Assignments & Labs/Assignment 5/A5 questions.pdf", 20, None),
        ("Desktop/Class Content/PHYS 152 - Physics/Assignments & Labs/Lab 3/Lab 3 report v2.docx", 20, None),
        ("Downloads/Lab 3 report v2 (1).docx", 0.5, None),
        ("Downloads/Kostiuk_rubric_wk7.pdf", 14, None),
        ("Documents/Notes/2026-11-17.md", 30, "Bridge memo numbers: steel truss. Budget comes to $4,200 with the railings."),
        ("Documents/Snowboarding/gear.md", 60, "Boots: Burton Photon, size 10.5."),
    ]:
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8") if text else f.write_bytes(b"x")
        os.utime(f, (now - age * DAY, now - age * DAY))
    return {k: v.resolve() for k, v in places.items()}


def test_folder_words_near_misses_and_what_files_say(tmp_path):
    ls.forget()
    idx = index.use(index.Index(tree(tmp_path), watch=False))
    ctx = SimpleNamespace(here=False)
    try:
        say = lambda args: asyncio.run(where_is.run(args, ctx)).content  # noqa: E731
        assert "Worksheet 7 - Titration (marked by TA).pdf" in say({"what": "chem worksheet"})
        out = say({"what": "rubric chem worksheet"})
        assert out.startswith("Nothing holds all of those words") and "Kostiuk_rubric_wk7.pdf" in out
        assert "Nothing named like" in say({"what": "quantum rubric"})         # the word that says what it is is nowhere
        out = say({"inside": "snowboard boots size"})
        assert "gear.md" in out and "size 10.5" in out
        assert "$4,200" in say({"inside": "bridge cost"})                     # the line after the match comes too
        assert "None of his notes" in say({"inside": "zebra stripes"})
    finally:
        index.use(None)
        assert idx is not None


def test_an_assignment_opens_its_questions_and_the_newest_copy_of_his_work(tmp_path):
    ls.forget()
    tree(tmp_path)
    folder = tmp_path / "Desktop/Class Content/GE 122 - Statics/Assignments & Labs/Assignment 5"
    names = [f.name for f in workfiles._openable(folder)]
    assert names[:2] == ["A5 questions.pdf", "A5 my work FINAL (2).pdf"]           # never the draft by the alphabet
    assert workfiles._openable(folder, ["work"])[0].name == "A5 my work FINAL (2).pdf"
    assert workfiles.family("A5 my work - draft.pdf") == workfiles.family("A5 my work FINAL (2).pdf")


def test_a_newer_copy_outside_class_content_is_mentioned(tmp_path):
    ls.forget()
    places = tree(tmp_path)
    idx = index.use(index.Index(places, watch=False))
    assert work_on.newer_copy([places["downloads"] / "Kostiuk_rubric_wk7.pdf"]) == ""   # still being read: no waiting
    idx.walk()
    try:
        mine = places["class_content"] / "PHYS 152 - Physics/Assignments & Labs/Lab 3/Lab 3 report v2.docx"
        assert "Downloads > Lab 3 report v2 (1).docx" in work_on.newer_copy([mine])
        assert work_on.newer_copy([places["downloads"] / "Kostiuk_rubric_wk7.pdf"]) == ""
    finally:
        index.use(None)


def test_a_partial_match_never_opens_and_private_files_are_never_read(tmp_path, monkeypatch):
    ls.forget()
    places = tree(tmp_path)
    (places["documents"] / "passwords.txt").write_text("bridge budget is hunter2", encoding="utf-8")
    index.use(index.Index(places, watch=False))
    opened = []
    monkeypatch.setattr(where_is, "OPEN", opened.append)
    try:
        out = asyncio.run(where_is.run({"what": "rubric chem worksheet", "open": True}, SimpleNamespace(here=True, desktop=None, opened=None))).content
        assert "Kostiuk_rubric_wk7.pdf" in out and opened == []
        out = asyncio.run(where_is.run({"inside": "bridge budget"}, SimpleNamespace(here=False))).content
        assert "2026-11-17.md" in out and "hunter2" not in out and "passwords" not in out
    finally:
        index.use(None)
