"""v0.40.1, from his recorded conversation of 29 Nov 8:54 pm ("he was pretty slow, and I felt I had to over explain"):
1. "Right away, sir." was written 2.7 s after he stopped and spoken at 5.75 s: it waited in the chunker for the words
   that came after the tool, and reached the voice as "...sir.Assignment four...".
2. Two of three turns waited 1.6 s at the end because the words lagged the sound: the pause was judged on
   "...assignment four for", a mid-sentence word, though nothing more was coming."""
import asyncio
from types import SimpleNamespace

from jarvis.voice.fakes import make_rig, utterance
from tests.voice.test_pace import ends, quiet, rig, stopped

SCALE = 0.02


class Tools:
    """One slow-ish tool, and a record of what had been sent to the voice when it started."""
    LEVELS = ()

    def __init__(self):
        self.tts, self.spoken_at_start = None, None

    def guide(self): return ""
    def params(self, level=None): return [{"name": "work_on", "description": "x", "input_schema": {"type": "object", "properties": {}}}]
    def slow(self, names): return False

    async def run(self, name, args, turn_id=None):
        self.spoken_at_start = [text for _, text in self.tts.sent]
        await asyncio.sleep(0.05)
        return SimpleNamespace(content="Opened on his laptop: A4.pdf.", is_error=False)


def test_what_he_says_before_a_tool_is_spoken_while_the_tool_runs():
    rounds = iter([("Right away, sir.", ("work_on", {"what": "assignment 4"})), "Assignment four is open, due Tuesday at five."])
    tools = Tools()

    async def main():
        r = make_rig(scale=SCALE, script=lambda request: next(rounds), tools=tools)
        tools.tts = r.tts
        await r.turn(utterance("can you pull up assignment four for comp sci"))
        await r.close()
        return r

    r = asyncio.run(main())
    assert tools.spoken_at_start == ["Right away, sir."]                      # already with the voice when the tool began
    assert [text for _, text in r.tts.sent] == ["Right away, sir.", "Assignment four is open, due Tuesday at five."]


def test_a_mid_sentence_verdict_on_lagging_words_is_cut_short_when_the_rest_arrives():
    async def scene():
        proc, session, out = rig([True, True, True])
        session.heard_so_far = "can you pull up assignment four for"           # the words so far: "for" holds the floor
        await proc.process_frame(stopped())
        assert session.recorder.notes[("t1", "end_why")] == "holder" and session.recorder.notes[("t1", "end_wait_ms")] == 1600
        await quiet(proc, 300)
        assert ends(out) == []
        session.heard_so_far = "can you pull up assignment four for comp sci"  # the rest arrives: the sentence was over
        await quiet(proc, 40)
        assert ends(out) == ["t1"]                                             # not another 1.3 s of waiting
        notes = session.recorder.notes
        assert notes[("t1", "end_why")] == "clear" and notes[("t1", "caught_up")] == 1 and notes[("t1", "end_wait_ms")] < 400
        # still mid-sentence when the words catch up: he keeps the floor for the full wait
        session.heard_so_far = "a vertical spring stretches four centimetres and"
        await proc.process_frame(stopped("t2"))
        await quiet(proc, 600, "t2")
        session.heard_so_far = "a vertical spring stretches four centimetres and the"
        await quiet(proc, 600, "t2")
        assert ends(out) == ["t1"]
        await quiet(proc, 500, "t2")
        assert ends(out) == ["t1", "t2"] and ("t2", "caught_up") not in session.recorder.notes
    asyncio.run(scene())
