"""v0.34.0, his notes of 29 Nov: Jarvis couldn't tell what was open or what he had opened himself, and asked again
and again before arranging. He now sees the screen each turn, remembers his own opens, and arranges without asking
unless De Wet is actively working."""
import asyncio
from types import SimpleNamespace

from jarvis.reach.desktop import Rect, Win, in_front
from jarvis.reach.opened import Opened
from jarvis.tools.arrange_windows import handler as arrange


class Desk:
    ok = True

    def __init__(self, wins, idle=None):
        self.wins, self.idle, self.raised, self.placed = list(wins), idle, [], []

    def windows(self): return list(self.wins)
    def screens(self): return [Rect(0, 0, 1920, 1080)]
    def idle_s(self): return self.idle
    def snapshot(self): return {w.handle: w.title for w in self.wins}

    def raise_(self, win):
        self.raised.append(win.title)
        return True

    def place(self, win, rect):
        self.placed.append(win.title)
        return True

    def bring_new(self, before, *, hint="", wait_s=6.0, found=None, **kw):
        new = next((w for w in self.wins if w.handle not in before), None)
        if new is not None and found is not None:
            found(new)
        return new is not None


HUB = Win(1, "Jarvis Hub", 0, False)
PDF = Win(7, "Assignment 2.3.pdf - Adobe Acrobat Reader", 0, False)
CHROME = Win(8, "GE 132 Engineering Communication I - Google Chrome", 0, False)
WORD = Win(9, "Essay draft - Word", 0, True)


def test_he_is_told_what_is_open_and_which_of_it_he_opened():
    book = Opened(clock=lambda: 1795914120.0)
    assert book.note(None) == ""                                                   # nothing opened, no screen: say nothing
    desk = Desk([PDF, HUB, CHROME, WORD])
    book.add("Assignment 2.3.pdf", "file", PDF)
    book.add("Netflix", "app")                                                     # opened, its window never found
    note = book.note(desk)
    assert "On his screen right now (front first):" in note and "Jarvis Hub" not in note
    assert "- Assignment 2.3.pdf - Adobe Acrobat Reader (in front, you opened it)" in note
    assert "- Essay draft - Word (minimised)" in note and "GE 132 Engineering Communication I - Google Chrome" in note
    assert "You opened this session: Assignment 2.3.pdf (" in note and "still open" in note and "Netflix (" in note
    desk.wins = [HUB, CHROME]
    assert "Assignment 2.3.pdf (" in book.note(desk) and "closed since" in book.note(desk)
    assert "On his screen" not in book.note(None) and "You opened this session" in book.note(None)   # the other laptop: no titles
    assert book.note(Desk([HUB])) .startswith("On his screen right now: no windows besides the hub.")


def test_the_window_that_appears_is_remembered_and_a_second_ask_lifts_it():
    book, desk, started = Opened(), Desk([HUB]), []

    def start(target):
        started.append(target)
        desk.wins.insert(0, PDF)

    in_front(start, desk, background=False, found=lambda win: book.add("Assignment 2.3.pdf", win=win))("C:/x/Assignment 2.3.pdf")
    assert started == ["C:/x/Assignment 2.3.pdf"] and book.handles() == {7}
    assert book.window("Assignment 2.3.pdf", desk) is PDF and book.window("something else", desk) is None
    desk.wins = [HUB]
    assert book.window("Assignment 2.3.pdf", desk) is None                         # he closed it: open it afresh next time


def ctx(desk, book=None):
    return SimpleNamespace(here=True, hands=None, desktop=desk, opened=book)


def test_windows_he_opened_for_him_move_without_a_question():
    book, desk = Opened(), Desk([PDF, CHROME, HUB], idle=1.0)                      # he is typing right now
    book.add("Assignment 2.3.pdf", win=PDF)
    book.add("Chrome", "app", CHROME)
    out = asyncio.run(arrange.run({"windows": ["Assignment 2.3", "Chrome"]}, ctx(desk, book)))
    assert out.content.startswith("Done on his laptop screen") and len(desk.placed) == 2


def test_his_own_windows_move_at_once_when_he_is_not_at_the_keyboard_and_one_question_when_he_is():
    idle = Desk([WORD, CHROME, HUB], idle=40.0)
    out = asyncio.run(arrange.run({"windows": ["Word", "Chrome"]}, ctx(idle, Opened())))
    assert out.content.startswith("Done") and len(idle.placed) == 2
    busy = Desk([WORD, CHROME, HUB], idle=2.0)
    held = asyncio.run(arrange.run({"windows": ["Word", "Chrome"]}, ctx(busy, Opened())))
    assert "Nothing has moved yet" in held.content and "ONCE" in held.content and busy.placed == []
    yes = asyncio.run(arrange.run({"windows": ["Word", "Chrome"], "confirmed": True}, ctx(busy, Opened())))
    assert yes.content.startswith("Done") and len(busy.placed) == 2
    unknown = Desk([WORD, CHROME, HUB], idle=None)                                 # can't tell: ask, don't assume
    assert "Nothing has moved yet" in asyncio.run(arrange.run({"windows": ["Word", "Chrome"]}, ctx(unknown, None))).content


def test_the_screen_note_rides_with_the_time_every_turn(tmp_path):
    from jarvis.voice.service import VoiceService

    voice = VoiceService.__new__(VoiceService)
    voice.now_lines, voice.screen_note = None, lambda: "On his screen right now (front first):\n- Notes - Word (in front)"
    card = voice.now_card()
    assert card.endswith("- Notes - Word (in front)") and card.count("\n\n") == 1
    voice.screen_note = lambda: 1 / 0                                              # a failure never costs him the reply
    assert "On his screen" not in voice.now_card()


def test_arranging_waits_for_a_window_jarvis_has_just_opened(monkeypatch):
    """v0.40.1 (29 Nov 8:54 pm): Thonny had just been started and had no window yet; Jarvis said he would arrange it
    "once it appears" and De Wet had to ask again. The tool now waits for it."""
    thonny = Win(21, "Thonny  -  C:\\work\\a4.py  @  3 : 1", 0, False)
    book, desk = Opened(), Desk([PDF, HUB], idle=1.0)
    book.add("Assignment 2.3.pdf", win=PDF)
    book.add("Thonny", "app")                                   # open_app a moment ago: no window yet
    looks = {"n": 0}
    real = desk.windows

    def windows():
        looks["n"] += 1
        if looks["n"] == 3:
            desk.wins.append(thonny)                            # it appears about a second later
        return real()

    desk.windows = windows
    out = asyncio.run(arrange.run({"windows": ["Assignment 2.3", "thonny"]}, ctx(desk, book)))
    assert out.content.startswith("Done on his laptop screen") and len(desk.placed) == 2   # he is typing, yet no question:
    assert looks["n"] >= 3 and thonny.handle in book.handles()                               # both windows are Jarvis's own
    # something he never asked Jarvis to open is not waited for: the answer is at once
    monkeypatch.setattr(arrange, "APPEAR_S", 30.0)
    import time as clock

    import pytest

    from jarvis.tools.base import ToolError

    t0 = clock.monotonic()
    with pytest.raises(ToolError) as err:
        asyncio.run(arrange.run({"windows": ["Assignment 2.3", "matlab"]}, ctx(Desk([PDF, HUB], idle=1.0), book)))
    assert clock.monotonic() - t0 < 1.0 and "open_app" in str(err.value) and "same reply" in str(err.value)
