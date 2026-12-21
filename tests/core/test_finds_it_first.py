"""v0.29.1: three things from 27 Nov on Laptop A. He asked for "assignment 2.3 for drawing and sketching" and Jarvis
went to Canvas; Canvas said "sign in" seconds after he had signed in; and Jarvis's voice went quiet mid-sentence."""
import asyncio
from datetime import datetime

import pytest

from jarvis.canvas.client import CanvasClient, CanvasError, Response, SignInNeeded
from jarvis.reach import workfiles
from jarvis.reach.workfiles import _score, tokens


def test_two_point_three_is_one_number():
    assert tokens("assignment 2.3") == ["assignment", "2.3"] and tokens("A2.3 Assignment 2.3") == ["2.3", "assignment", "2.3"]
    want = tokens("assignment 2.3")
    assert _score(want, tokens("A2.3 Assignment 2.3")) > 0 and _score(want, tokens("A2.1 Assignment 2.1")) == 0
    assert _score(tokens("pps 6"), tokens("PPS 06 - Trusses")) > 0 and _score(tokens("lecture 14"), tokens("L14 - Nov 20 - Friction")) > 0


class Courses:
    """A made-up term: two courses each with an A2.3, and only one of them is about drawing."""

    def __init__(self, root):
        self.root = root
        self.rows = [{"course": "ART 101", "title": "Communication I"}, {"course": "HIS 102", "title": "Introduction I"}]
        for folder, parts in {"ART 101 - Communication I": ("Assignments & Labs/A2.1 Assignment 2.1/Assignment 2.1.pdf",
                                                            "Assignments & Labs/A2.3 Assignment 2.3/Assignment 2.3.pdf",
                                                            "Lectures/L03 - Sep 10 - Sketching Basics/notes.pdf",
                                                            "Lectures/L10 - Nov 04 - Dimensioning a Drawing/notes.pdf"),
                              "HIS 102 - Introduction I": ("Assignments & Labs/A2.3 Positionality Reflection/A2.3 Reflection.pdf",
                                                           "Assignments & Labs/A2.4 Assignment 2.4/a.pdf",
                                                           "Lectures/L10 - Sep 17 - Consultation/notes.pdf")}.items():
            for part in parts:
                f = root / folder / part
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"%PDF")

    def courses(self): return self.rows
    def course(self, code): return next((r for r in self.rows if r["course"].replace(" ", "").lower() == code.replace(" ", "").lower()), None)
    def due(self, now, days=14): return []


def test_no_course_named_finds_it_in_the_course_that_is_about_those_words(tmp_path):
    cc, now = Courses(tmp_path), datetime(2026, 11, 27, 14, 0)
    work = workfiles.find(cc, "assignment 2.3 for drawing and sketching", now)
    assert work is not None and work.course == "ART 101" and work.files[0].name == "Assignment 2.3.pdf"
    assert workfiles.find(cc, "the positionality reflection", now).course == "HIS 102"
    assert workfiles.find(cc, "assignment 9.9 for drawing", now) is None          # named and not there: say so, open nothing
    assert workfiles.find(cc, "notes", now) is None                                # in both courses equally: ask, don't guess


def client(answers):
    asked = []

    async def fetch(url):
        asked.append(url.split("/api/v1")[-1])
        return answers(url)

    return CanvasClient(fetch), asked


def test_a_switched_off_tab_is_not_a_reason_to_sign_in_again():
    def answers(url):
        if url.endswith("/files"):
            return Response(401, {}, b'{"status":"unauthorized","errors":[{"message":"user not authorized to perform that action"}]}', url)
        if url.endswith("/pages"):
            return Response(403, {}, b"<html>Forbidden</html>", url)               # says nothing: ask Canvas who he is
        return Response(200, {}, b'{"id": 1}', url)

    c, asked = client(answers)
    with pytest.raises(CanvasError) as e1:
        asyncio.run(c.get("/api/v1/courses/1/files"))
    assert not isinstance(e1.value, SignInNeeded) and c.needs_sign_in is False and asked == ["/courses/1/files"]
    with pytest.raises(CanvasError) as e2:
        asyncio.run(c.get("/api/v1/courses/1/pages"))
    assert not isinstance(e2.value, SignInNeeded) and asked[-1] == "/courses/1/pages"   # known to be him: no second question
    fresh, asked2 = client(answers)
    with pytest.raises(CanvasError) as e3:
        asyncio.run(fresh.get("/api/v1/courses/1/pages"))
    assert not isinstance(e3.value, SignInNeeded) and asked2 == ["/courses/1/pages", "/users/self"]
    assert asyncio.run(c.cached("1:f", lambda: c.get_json("/api/v1/courses/1/files"))) == []   # the search skips that tab and goes on


def test_signed_out_still_asks_for_the_sign_in():
    for answer in (lambda url: Response(401, {}, b'{"status":"unauthenticated","errors":[{"message":"user authorization required"}]}', url),
                   lambda url: Response(200, {}, b"<html>", "https://canvas.usask.ca/login/saml"),
                   lambda url: Response(403, {}, b"", url)):                         # says nothing, and "who am I" is refused too
        c, _ = client(answer)
        with pytest.raises(SignInNeeded):
            asyncio.run(c.get("/api/v1/courses"))
        assert c.needs_sign_in is True


def test_the_browser_driver_is_started_once_and_kept(tmp_path):
    from jarvis.browser.service import BrowserService

    service = BrowserService(tmp_path, channel="chrome")
    stopped = []

    class Pw:
        async def stop(self): stopped.append(True)

    class Ctx:
        async def close(self): pass

    service._pw, service._context = Pw(), Ctx()   # noqa: SLF001

    async def scene():
        async with service._lock:   # noqa: SLF001
            await service._close_unlocked()   # noqa: SLF001
        kept = service._pw is not None and service._context is None   # noqa: SLF001
        await service.aclose()
        return kept

    assert asyncio.run(scene()) is True and stopped == [True] and service._pw is None   # noqa: SLF001


def test_work_one_folder_down_is_found_and_the_questions_come_before_the_answers(tmp_path):
    """28 Nov, Laptop A: "MATH 133 PPS 8" is in Tests & Exams > Practice Problem Sets, and work_on said nothing matched."""
    cc, now = Courses(tmp_path), datetime(2026, 11, 28, 12, 30)
    sets = tmp_path / "ART 101 - Communication I" / "Tests & Exams" / "Practice Problem Sets"
    hidden = tmp_path / "ART 101 - Communication I" / "Tests & Exams" / "_old"
    for folder, name in ((sets, "PPS8 - Solutions.pdf"), (sets, "PPS8 - Unit 8 Shading (L17-L19).pdf"), (sets, "PPS7 - Unit 7.pdf"),
                         (hidden, "PPS9 - Unit 9.pdf")):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"%PDF")
    work = workfiles.find(cc, "ART 101 PPS 8", now)
    assert work is not None and work.files[0].name == "PPS8 - Unit 8 Shading (L17-L19).pdf"
    assert workfiles.find(cc, "pps 8", now).course == "ART 101"                    # no course named: still found
    assert workfiles.find(cc, "ART 101 PPS 9", now) is None                        # set aside with _ : not offered
    assert workfiles.find(cc, "ART 101 assignment 2.3", now).files[0].name == "Assignment 2.3.pdf"   # the top level still wins


def test_deep_names_are_found_and_a_miss_offers_the_closest(tmp_path):
    cc, now = Courses(tmp_path), datetime(2026, 11, 28, 12, 50)
    deep = tmp_path / "ART 101 - Communication I" / "Lectures" / "L10 - Nov 04 - Dimensioning a Drawing" / "Slides & Handouts"
    deep.mkdir(parents=True)
    (deep / "Isometric Grid Handout.pdf").write_bytes(b"%PDF")
    assert workfiles.find(cc, "ART 101 isometric grid handout", now).files[0].name == "Isometric Grid Handout.pdf"
    assert workfiles.find(cc, "ART 101 perspective handout", now) is None
    assert workfiles.near(cc, "ART 101 perspective handout") == ["Isometric Grid Handout (ART 101)"]
    assert workfiles.near(cc, "quantum chromodynamics") == []
