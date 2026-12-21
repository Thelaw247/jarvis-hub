"""v0.41.0, his note of 6 Dec: "jarvis talks a little too much and every now and again there is some inconsistency
between what he is saying and what he is doing". The rules are in the prompt; this pins them and the measure that
goes on every answered turn's record (numbers only, never his words)."""
import asyncio
from types import SimpleNamespace

from jarvis.tools.voice import ROUTING
from jarvis.voice import said
from jarvis.voice.fakes import make_rig, utterance

SCALE = 0.02


def test_the_measure_tells_a_backed_claim_from_an_unbacked_one_and_spots_a_promise():
    ok, failed = [("arrange_windows", True)], [("arrange_windows", False), ("open_app", True)]
    assert said.check("Done, sir. The assignment is on the left and Thonny on the right.", ok) == {"said_words": 13}
    assert said.check("The assignment is on the left and Thonny on the right.", failed)["said_undone"] == 1
    # the recorded reply of 29 Nov: said he would arrange "once it appears", and nothing was arranged
    recorded = said.check("Thonny's opening now, sir. It isn't on screen yet, so I'll set the arrangement once it appears.", failed)
    assert recorded.get("promised") == 1 and "said_undone" not in recorded          # Thonny did open: that part was true
    assert said.check("Assignment four is open, sir.", []).get("said_undone") == 1     # no tool ran at all
    assert "said_undone" not in said.check("Assignment four is open, sir.", [("work_on", True)])
    assert said.check("Marked, sir.", [("mark_done", False)]).get("said_undone") == 1
    assert said.check("It isn't in your folders. Shall I open Canvas?", [("where_is", True)]) == {"said_words": 9}   # an offer claims nothing
    assert said.check("Your lab report is due Thursday at noon.", []) == {"said_words": 8}
    added = [{"role": "assistant", "content": [{"type": "tool_use", "id": "a", "name": "work_on", "input": {}},
                                                 SimpleNamespace(type="tool_use", id="b", name="arrange_windows", input={})]},
             {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "ok"},
                                          {"type": "tool_result", "tool_use_id": "b", "content": "no", "is_error": True}]}]
    assert said.tools_run(added) == [("work_on", True), ("arrange_windows", False)]
    assert said.tools_run(None) == []


def test_every_answered_turn_records_how_much_he_said_and_whether_it_matched():
    class Tools:
        LEVELS = ()

        def guide(self): return ""
        def params(self, level=None): return [{"name": "arrange_windows", "description": "x", "input_schema": {"type": "object", "properties": {}}}]
        def slow(self, names): return False

        async def run(self, name, args, turn_id=None):
            return SimpleNamespace(content="No open window matches 'thonny'.", is_error=True)

    rounds = iter([("", ("arrange_windows", {"windows": ["a4", "thonny"]})), "The assignment is on the left and Thonny on the right.",
                   "Your lab report is due Thursday at noon."])

    async def main():
        r = make_rig(scale=SCALE, script=lambda request: next(rounds), tools=Tools())
        t1 = await r.turn(utterance("put thonny beside the assignment"))
        t2 = await r.turn(utterance("when is my lab report due"))
        await r.close()
        return r, t1, t2

    r, t1, t2 = asyncio.run(main())
    notes = {t.turn_id: t.notes for t in r.session.recorder.traces}
    assert notes[t1]["said_words"] == 11 and notes[t1]["said_undone"] == 1     # he said it was arranged; the tool had failed
    assert notes[t2]["said_words"] == 8 and "said_undone" not in notes[t2] and "promised" not in notes[t2]


def test_the_rules_he_is_given():
    for rule in ("One request gets one short reply", "promise nothing", "Do all the work first",
                 "only when that tool's result in this\n    turn says so", "You cannot act between his turns", "At most one offer"):
        assert rule in ROUTING, rule


def test_a_deadline_is_background_unless_it_is_within_a_day():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2] / "jarvis" / "tools" / "work_on" / "handler.py").read_text(encoding="utf-8")
    assert "not to read out unless he asks" in src and "within a day, so say so" in src
