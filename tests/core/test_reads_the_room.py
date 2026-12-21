"""v0.51.0, his notes of 15 Dec: "he has no intuition". He asked for Fusion and Arduino and it took six exchanges:
Jarvis asked before opening, said he could not move windows to the monitor (he can), asked again before arranging
what he had just been told to arrange, and saved a lesson too narrow to use. The model he talks to was never told
which screen he was working on, and never saw a lesson. All made-up windows and lessons here."""
import asyncio
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

from jarvis.reach import jobs
from jarvis.reach.desktop import Rect, Win, free_screen, pick_screen, working_screen
from jarvis.reach.opened import Opened
from jarvis.tools.arrange_windows import handler as arrange

LAPTOP, MONITOR = Rect(0, 0, 1920, 1152), Rect(1920, 0, 2560, 1392)
HUB = Win(1, "Jarvis Hub", 1)
WORD, SLIDES = Win(2, "Lab report draft - Word", 0), Win(3, "Lecture 12 slides.pdf - Adobe Acrobat Reader", 0)
CAD, SKETCH = Win(4, "Loading additional modules - Autodesk Fusion", 0), Win(5, "sketch_blink | Arduino IDE 2.3.10", 0)


class Desk:
    ok = True

    def __init__(self, wins, screens=(LAPTOP, MONITOR), idle=0.0):
        self.wins, self._s, self.idle, self.moved = list(wins), list(screens), idle, []

    def windows(self): return list(self.wins)
    def screens(self): return list(self._s)
    def idle_s(self): return self.idle

    def place(self, win, rect):
        self.moved.append((win.title, rect))
        return True


def test_he_is_told_which_screen_de_wet_is_working_on_and_which_is_free():
    note = Opened().note(Desk([WORD, SLIDES, HUB]))
    assert "- His laptop screen (he is working here): Lab report draft - Word (in front); Lecture 12 slides.pdf" in note
    assert "- The monitor (your hub is here): nothing open" in note
    assert 'Free screen: the monitor. What you open or arrange for him goes there (arrange_windows, screen "free")' in note
    assert "You can move any window to either screen with arrange_windows." in note   # 15 Dec: "I can't move windows onto your monitor"
    # he is working on the monitor: the laptop screen is the free one
    note = Opened().note(Desk([Win(6, "Circuit notes - OneNote", 1), HUB, WORD]))
    assert "- The monitor (he is working here, your hub is here): Circuit notes - OneNote (in front)" in note
    assert "Free screen: his laptop screen." in note
    # one screen: as before, and nothing about a free screen
    one = Opened().note(Desk([WORD, HUB], screens=(LAPTOP,)))
    assert one.startswith("On his screen right now (front first):\n- Lab report draft - Word (in front)") and "Free screen" not in one


def test_the_free_screen_is_the_one_he_is_not_working_on():
    wins = [WORD, SLIDES, HUB]
    assert working_screen(wins) == 0 and free_screen(2, wins) == 1
    assert pick_screen([LAPTOP, MONITOR], wins, "free") == 1                        # his work is on the laptop: go to the monitor
    assert pick_screen([LAPTOP, MONITOR], [Win(6, "Notes", 1), HUB, WORD], "free") == 0
    assert pick_screen([LAPTOP], wins, "free") == 0                                 # one screen: that one
    assert free_screen(2, [HUB]) is None and pick_screen([LAPTOP, MONITOR], [HUB], "free") == 0   # nothing open: the laptop, as before
    assert pick_screen([LAPTOP, MONITOR], wins, "monitor") == 1 and pick_screen([LAPTOP, MONITOR], wins, "laptop") == 0


def run(desk, book=None, **args):
    return asyncio.run(arrange.run(args, NS(desktop=desk, here=True, opened=book)))


def test_what_he_asks_for_moves_at_once_even_while_he_is_clicking():
    desk = Desk([WORD, SLIDES, HUB], idle=0.2)                                      # his hand is on the mouse
    held = run(desk, windows=["word", "slides"])
    assert held.content.startswith("Nothing has moved yet") and desk.moved == []    # Jarvis's own idea: it still asks once
    done = run(desk, windows=["word", "slides"], asked=True, screen="monitor")      # "put them on the monitor": that was the yes
    assert done.content.startswith("Done on the monitor:") and [t for t, _ in desk.moved] == [WORD.title, SLIDES.title]
    assert all(rect.x >= 1920 for _, rect in desk.moved)


def test_an_app_with_a_start_up_screen_is_still_one_he_opened():
    """Fusion's real window is not the one first seen, so its handle was unknown and he asked "Shall I move them now?"
    about two apps he had opened 40 seconds before."""
    clock = [1000.0]
    book = Opened(clock=lambda: clock[0])
    book.add("Fusion", "app", Win(99, "Autodesk Fusion (starting)", 0))             # the start-up screen's handle, gone by now
    book.add("Arduino", "app")
    desk = Desk([SKETCH, CAD, HUB], idle=0.1)
    done = run(desk, book, windows=["fusion", "arduino"], screen="free")
    assert done.content.startswith("Done on the monitor:") and len(desk.moved) == 2
    assert "you opened it" in book.note(desk).split("\n")[1]
    clock[0] += 3600                                                                # an hour later the name alone is not enough
    assert book.recent(CAD.title) is False
    assert run(Desk([SKETCH, CAD, HUB], idle=0.1), book, windows=["fusion", "arduino"]).content.startswith("Nothing has moved yet")


def test_his_lessons_reach_the_model_he_talks_to(tmp_path):
    from jarvis.tools import Registry, ToolContext
    from jarvis.tools.voice import ROUTING, VoiceTools
    from jarvis.voice.config import VoiceConfig
    from jarvis.voice.talker_t1 import TalkerT1

    assert jobs.lessons(tmp_path) == ""
    jobs.learn(tmp_path, "windows", "Two apps he asks for together go side by side on the screen he is not working on.",
               now=time.mktime((2026, 12, 15, 12, 0, 0, 0, 0, -1)))
    jobs.learn(tmp_path, "ZZ 101", "Hand-ins go in the assignment's own folder beside the PDF.",
               now=time.mktime((2026, 12, 16, 12, 0, 0, 0, 0, -1)))
    (tmp_path / "briefs" / "class-content-map.md").write_text("# Map\n- 2026-12-01: not a lesson, the folder map\n", encoding="utf-8")
    note = jobs.lessons(tmp_path)
    assert note.startswith("What he has taught you about how he wants things done")
    assert note.splitlines()[1:] == ["- zz 101: Hand-ins go in the assignment's own folder beside the PDF.",      # newest first
                                     "- windows: Two apps he asks for together go side by side on the screen he is not working on."]
    assert "folder map" not in note
    on = object()
    ctx = ToolContext(root=tmp_path, canvas=on, documents=on, browser=on, tasks=on, memory=on, questions=on, calendar=on)
    talker = TalkerT1(VoiceConfig(voice_id="test"), keyed=None, tools=VoiceTools(Registry(), lambda: ctx), now_card=lambda: "now")
    talker.lessons_note = lambda: jobs.lessons(tmp_path)
    guide = talker.build_request("x")["system"][1]
    assert "side by side on the screen he is not working on" in guide["text"] and guide.get("cache_control")   # in the cached block
    time.sleep(0.01)
    jobs.learn(tmp_path, "windows", "A screen he names is where the windows go.")
    assert "A screen he names" in jobs.lessons(tmp_path)                            # a new lesson is read at once
    # the rule he asked for is the first thing in the guidance, not line 60 of it
    assert ROUTING.index("FIRST RULE, act and don't ask") < 120 and "A question carries your answer" in ROUTING
    assert "Use what you know before you ask or search" in ROUTING and "never say you can't" in ROUTING


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[2] / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_a_scene_is_right_only_when_he_acts_on_the_right_screen_with_what_he_knows(tmp_path):
    ev = _tool("eval_routing")
    scenes = {s["name"]: s for s in ev.scenes()}
    assert len(scenes) >= 8 and all(s["want"] and s["said"] for s in scenes.values())
    two = scenes["two apps for one job"]
    assert "he is working here" in two["card"] and "Free screen: the monitor" in two["card"]
    assert ev.judge(two, "none", []) == "asked instead of acting"                   # "Shall I open the app?"
    assert ev.judge(two, "open_app", [("open_app", {"app": "Fusion"})]) == ""
    mon = scenes["the screen you are on"]
    assert ev.judge(mon, "arrange_windows", [("arrange_windows", {"windows": ["fusion", "arduino"], "screen": "monitor"})]) == ""
    assert ev.judge(mon, "arrange_windows", [("arrange_windows", {"windows": ["fusion", "arduino"]})]) == "screen was None"
    job = scenes["a job that depends on who he is"]
    assert ev.judge(job, "research", [("research", {"question": "summer jobs"})]) == "did not use what he knows about him"
    assert ev.judge(job, "research", [("research", {"question": "summer jobs open to first-year engineering students"})]) == ""
    assert ev.judge(job, "research", []) == ""                                      # found by a tool search: its input can't be seen yet
    # his own confirmed cases stay on the laptop and are never named by his words
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "golden.json").write_text(json.dumps([{"said": "made-up words of his", "want": ["open_app"], "args": {"app": "Paint"}}]))
    own = ev.own_scenes(tmp_path)
    assert own[0]["name"] == "his case 1" and own[0]["args"] == {"app": {"Paint"}}
    text = ev.report_scenes({"quick": {"model": "m", "runs": 3, "count": 9, "wrong": [("his case 1", "asked instead of acting", 2)], "asked": 2, "steady": 8 / 9}})
    assert "8 of 9 scenes" in text and "his case 1: asked instead of acting (2 of 3 tries)" in text and "made-up words" not in text


def test_the_scorecard_counts_and_never_writes_his_words(tmp_path):
    rn = _tool("review_numbers")
    day = tmp_path / "logs" / "review" / "2026-12-15"
    day.mkdir(parents=True)
    rows = [
        {"k": "turn.said", "asked": "open the drawing program", "reply": "Shall I open the app so you can start yourself?"},
        {"k": "turn.said", "asked": "why can't you move it", "reply": "I can't move windows onto your monitor, though."},
        {"k": "turn.said", "asked": "what time is it", "reply": "Twenty past six."},
        {"k": "turn.said", "asked": "which one", "reply": "The mechanics one?"},
        {"k": "log", "logger": "jarvis.core.learning", "fields": "{'count': 0}"},
        {"k": "log", "logger": "jarvis.core.learning", "fields": "{'count': 1}"},
        {"k": "turn.timing", "ms": "{'vad_end': 0.0, 'audio_out': 1600.0}"},
        {"k": "turn.timing", "ms": {"audio_out": 2400.0}},
    ]
    (day / "events.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    n = rn.count(rn.read(day / "events.jsonl"))
    assert (n["turns"], n["asked"], n["may_i"], n["cant"], n["pushed"], n["looked"], n["learned"]) == (4, 2, 1, 1, 1, 2, 1)
    jobs.learn(tmp_path, "windows", "A made-up lesson about where things go.")
    assert rn.main([str(tmp_path)]) == 0
    text = (tmp_path / "logs" / "scorecard.txt").read_text(encoding="utf-8")
    assert "asked back   2 ( 50%)" in text and "lessons on disk: 1" in text and "first word 2.00 s" in text
    assert "drawing program" not in text and "monitor" not in text                  # numbers only (C21)
