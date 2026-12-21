"""v0.38.0: 29 Nov on Laptop A, with review recording on. He asked for a practice set; work_on was first given the
set's number with two loose words and said it wasn't there, then was given the exact name it had just offered and
opened a lecture of another course; look, asked for "<course> class content", searched only "00 Class-Wide"."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from jarvis.reach import ls, workfiles
from jarvis.tools.look import handler as look


@dataclass
class Due:
    course: str
    title: str
    due: datetime
    url: str = ""


class Term:
    """A made-up term: the practice sets sit two folders down in one course; another course has a lecture 7 and
    something due that is called practice 7."""

    def __init__(self, root):
        self.root = root
        self.rows = [{"course": "NUM 133", "title": "Numbers I"}, {"course": "MEC 122", "title": "Machines I"}]
        for part in ("NUM 133 - Numbers I/00 Class-Wide (all lectures)/Roadmap.html",
                     "NUM 133 - Numbers I/Lectures/L07 - Oct 01 - Limits/notes.pdf",
                     "NUM 133 - Numbers I/Tests & Exams/Practice Problem Sets/PPS7 - RLO7 Summary Statistics and Linear Regression (L14-L16).pdf",
                     "NUM 133 - Numbers I/Tests & Exams/Practice Problem Sets/PPS7 - Solutions.pdf",
                     "NUM 133 - Numbers I/Tests & Exams/Practice Problem Sets/PPS8 - RLO8 Applications of Derivatives I (L17-L19).pdf",
                     "MEC 122 - Machines I/Lectures/L07 - Oct 15 - Dependent Motion/3 - Formula Sheet.html",
                     "MEC 122 - Machines I/Assignments & Labs/Practice 7/Practice 7.pdf"):
            f = root / part
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        self.now = datetime(2026, 11, 29, 10, 0)

    def courses(self): return self.rows
    def course(self, code): return next((r for r in self.rows if r["course"].replace(" ", "").lower() == code.replace(" ", "").lower()), None)
    def due(self, now, days=14): return [Due("MEC 122", "Practice 7 - Dependent Motion (L07)", self.now + timedelta(days=2))]


def test_loose_words_beside_the_right_number_still_find_it(tmp_path):
    ls.forget()
    cc = Term(tmp_path)
    work = workfiles.find(cc, "num 133 PPS 7 stats and regression", cc.now)
    assert work is not None and work.files[0].name.startswith("PPS7 - RLO7")
    assert workfiles.find(cc, "num 133 pps 8", cc.now).files[0].name.startswith("PPS8 - RLO8")
    assert workfiles.find(cc, "num 133 pps 9", cc.now) is None           # the number still decides


def test_a_name_that_was_offered_comes_back_as_that_file(tmp_path):
    ls.forget()
    cc = Term(tmp_path)
    close = workfiles.near(cc, "summary statistics regression set")
    name = next(n for n in close if n.startswith("PPS7 - RLO7"))
    assert name.endswith("(NUM 133)")
    for ask in (name, name[: -len(" (NUM 133)")], "NUM 133 " + name[: -len(" (NUM 133)")]):
        work = workfiles.find(cc, ask, cc.now)
        assert work is not None and work.course == "NUM 133" and work.files[0].name.startswith("PPS7 - RLO7"), ask


def test_a_long_name_is_not_read_as_another_courses_lecture(tmp_path):
    ls.forget()
    workfiles._OFFERED.clear()   # as on a fresh start: nothing was offered
    cc = Term(tmp_path)
    work = workfiles.find(cc, "PPS7 - RLO7 Summary Statistics and Linear Regression (L14-L16)", cc.now)
    assert work is None or work.course == "NUM 133"   # never MEC 122's lecture 7 because something there is due


def test_look_at_a_course_means_the_whole_course(tmp_path):
    ls.forget()
    cc = Term(tmp_path / "cc")
    (tmp_path / "dl").mkdir()
    table = {"class_content": tmp_path / "cc", "downloads": tmp_path / "dl"}
    assert look.resolve("num 133 class content", cc, table).name == "NUM 133 - Numbers I"
    out = look.look("num 133 class content", "PPS8", cc, table)
    assert "PPS8 - RLO8" in out
    out = look.look("num 133 class-wide", "pps 8", cc, table)           # the wrong subfolder: the course is searched
    assert "PPS8 - RLO8" in out and "all of NUM 133" in out
    out = look.look("num 133", "PPS12", cc, table)
    assert "nothing named like" in out and "where_is" in out


def test_names_are_kept_in_memory_so_a_search_reads_no_folder(tmp_path, monkeypatch):
    """v0.38.1: "pps8" with no course named read every item folder of every course. After the background walk a
    search by name touches the disk for nothing but the files it is about to open."""
    import os

    ls.forget()
    cc = Term(tmp_path)
    assert ls.walk(tmp_path) >= 10                           # every folder read once, files never listed
    workfiles.find(cc, "pps8", cc.now)                       # (a section a course doesn't have is noted once)
    real, calls = os.scandir, []
    monkeypatch.setattr(os, "scandir", lambda p: calls.append(str(p)) or real(p))
    work = workfiles.find(cc, "pps8", cc.now)
    assert work is not None and work.course == "NUM 133" and work.files[0].name.startswith("PPS8 - RLO8")
    assert workfiles.near(cc, "derivatives applications") and calls == []
    assert look.resolve("num 133 practice problem sets", cc, {"class_content": tmp_path}).name == "Practice Problem Sets"
    assert calls == []
    assert ls.known_file(tmp_path / "NUM 133 - Numbers I" / "Tests & Exams" / "Practice Problem Sets" / "PPS7 - Solutions.pdf")
    assert not ls.known_file(tmp_path / "NUM 133 - Numbers I" / "Tests & Exams")
    ls.ls(tmp_path / "NUM 133 - Numbers I")                  # showing him a folder still reads it (within 45 s: kept)
    assert calls == []
    ls.forget()                                              # after Jarvis changes a file everything is read afresh
    ls.ls(tmp_path / "NUM 133 - Numbers I")
    assert len(calls) == 1


def test_a_file_that_is_found_is_never_listed_as_if_it_were_a_folder(tmp_path, monkeypatch):
    import os

    ls.forget()
    cc = Term(tmp_path)
    real, calls = os.scandir, []
    monkeypatch.setattr(os, "scandir", lambda p: calls.append(str(p)) or real(p))
    workfiles.find(cc, "num 133 pps 8", cc.now)
    assert calls and not any(c.endswith((".pdf", ".html")) for c in calls)
