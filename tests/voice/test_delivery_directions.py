"""v0.54.0, his pick of 20 Dec: the butler with more life. Each reply opens with one delivery direction ("[dry]")
that Eleven v4 Turbo performs. It is never shown, never remembered and never read out by Flash."""
import asyncio

from jarvis.voice.config import VoiceConfig
from jarvis.voice.delivery import PALETTE, DirectionReader, pick, strip, tagged
from jarvis.voice.fakes import FakeKeyed, make_rig, utterance
from jarvis.voice.persona import PERSONA
from jarvis.voice.tts_elevenlabs import ElevenLabsTTS
from tests.voice.test_talker_tts import FakeSocket

SCALE = 0.02


def read(*deltas):
    r = DirectionReader()
    text = "".join(r.feed(d) for d in deltas) + r.flush()
    return text, r.take(), r.seen


def test_a_direction_split_over_several_pieces_comes_out_of_the_words():
    assert read("[", "dr", "y] Ind", "eed, sir.") == ("Indeed, sir.", "dry", 1)
    assert read("[warm] Splendid.") == ("Splendid.", "warm", 1)
    assert read("Twenty to nine.") == ("Twenty to nine.", "", 0)


def test_anything_else_in_brackets_is_dropped_but_numbers_stay_words():
    assert read("[sighs] Very well.") == ("Very well.", "", 1)          # nothing theatrical, never read out
    assert read("See section [2] of the notes.") == ("See section [2] of the notes.", "", 0)
    assert read("Hello [never closed") == ("Hello [never closed", "", 0)
    assert read("[a bracket that runs on far too long to be a direction] ok")[0].startswith("[a bracket")


def test_the_palette_and_its_helpers():
    assert set(PALETTE) == {"dry", "warm", "amused", "concerned", "brisk", "quietly"}
    assert pick("Dry, warm") == "dry" and pick("sighs") == ""
    assert strip("[warm] Splendid. [pause] Well done.") == "Splendid. Well done."
    assert tagged("dry", " Indeed.") == "[dry] Indeed." and tagged("", "Indeed.") == "Indeed."


def test_the_persona_asks_for_one_direction_and_shows_it():
    assert "[brisk], [dry], [warm], [amused]" in PERSONA and "butler with more life" in PERSONA
    examples = PERSONA[PERSONA.index("# Examples of the register"):]
    lines = [ln for ln in examples.splitlines() if ln.startswith("Jarvis: ")]
    assert lines and all(ln.startswith("Jarvis: [") for ln in lines)
    assert all(pick(ln[9:ln.index("]")]) for ln in lines)


def test_the_voice_hears_the_direction_once_and_nothing_else_ever_sees_it():
    replies = iter(["[dry] Indeed, sir. Your next lab is Thursday at noon. It's in Engineering 1A10.",
                    "[warm] Splendid. That's the hardest one done."])

    async def main():
        rig = make_rig(scale=SCALE, reply=lambda text: next(replies))
        await rig.turn(utterance("when is my next lab"), timeout=20.0)
        await rig.turn(utterance("I finished the statics set"), timeout=20.0)
        await rig.close()
        return rig

    rig = asyncio.run(main())
    by_turn: dict[str, list[str]] = {}
    for ctx, text in rig.tts.sent:
        by_turn.setdefault(ctx, []).append(text)
    firsts = [texts[0] for texts in by_turn.values()]
    assert firsts[0].startswith("[dry] Indeed") and firsts[1].startswith("[warm] Splendid")
    later = [t for texts in by_turn.values() for t in texts[1:]]
    assert later and not any("[" in t for t in later)                  # once per reply, at its start
    shown = " ".join(d["text"] for d in rig.events.of("caption.show"))
    assert "[" not in shown and "Indeed" in shown                      # the hub never shows it
    remembered = " ".join(m["content"] for m in rig.talker.history if m["role"] == "assistant")
    assert "[" not in remembered and "Splendid" in remembered          # nor does his history, or memory after it


def test_flash_never_reads_a_direction_out():
    sock = FakeSocket()

    async def connect(url, headers):
        return sock

    async def main():
        tts = ElevenLabsTTS(VoiceConfig(voice_id="v"), FakeKeyed("k"), connect=connect)
        await tts.start()
        await tts.open("t1")
        await tts.send("t1", "[dry] Indeed, sir.")
        await tts.send("t1", "[warm]")
        await tts.flush("t1")
        await tts.aclose()

    asyncio.run(main())
    texts = [m["text"] for m in sock.sent if m.get("text", "").strip()]
    assert texts == ["Indeed, sir. "]
