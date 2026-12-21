"""v0.48.0, his note of 13 Dec: "Jarvis unnecessarily doubles up on sir, even if he has already said it." In his
recordings of 10 to 13 Dec, 44 of 46 replies said it, and 8 turns said it twice around a tool."""
import asyncio

from jarvis.voice.fakes import make_rig, utterance
from jarvis.voice.talker_t1 import only_an_ack, without_sir
from tests.voice.test_speaks_sooner import Tools

SCALE = 0.02


def said(rig):
    return [text for _, text in rig.tts.sent]


def test_sir_comes_out_cleanly():
    assert without_sir("On it, sir.") == "On it."
    assert without_sir("Yes, sir?") == "Yes?"
    assert without_sir("I'm sorry, sir, you cut off there.") == "I'm sorry, you cut off there."
    assert without_sir("Sir, the file is ready.") == "The file is ready."
    assert without_sir("Good evening, sir. It's just after six.") == "Good evening. It's just after six."
    assert without_sir("I'll pull up the pages, sir. I can't show photos, sir, but I found them.", keep=1) \
        == "I'll pull up the pages, sir. I can't show photos, but I found them."
    assert without_sir("The desire to stir the pot.") == "The desire to stir the pot."      # only the word itself
    assert only_an_ack("On it, sir.") and only_an_ack("Very good.") and only_an_ack("Right away, sir!")
    assert not only_an_ack("Done, sir.") and not only_an_ack("Netflix is up, sir.") and not only_an_ack("")


def test_about_one_reply_in_three_says_sir_and_the_caption_matches_what_was_said():
    replies = iter(["Good evening, sir.", "Yes, sir?", "It's on your screen, sir.", "Very good, sir.", "Twenty to nine, sir.",
                    "Nothing to report.", "Done, sir."])

    async def main():
        rig = make_rig(scale=SCALE, reply=lambda text: next(replies))
        for words in ("hello", "jarvis", "pull it up", "thanks", "how are things", "and now", "close it"):
            await rig.turn(utterance(words), timeout=20.0)
        await rig.close()
        return rig

    rig = asyncio.run(main())
    assert said(rig) == ["Good evening, sir.", "Yes?", "It's on your screen.", "Very good, sir.", "Twenty to nine.",
                         "Nothing to report.", "Done, sir."]
    shown = [d["text"] for d in rig.events.of("caption.show")]
    assert "Yes?" in shown and "Yes, sir?" not in shown and "Good evening, sir." in shown
    # what he remembers saying is what he said, so the habit is not fed back to him
    history = " ".join(m["content"] for m in rig.llm.requests[-1]["messages"] if m["role"] == "assistant" and isinstance(m["content"], str))
    assert "Yes, sir?" not in history and "Good evening, sir." in history


def test_a_bare_on_it_after_a_tool_is_not_said_when_he_was_already_told():
    rounds = iter([("Running it again now, sir.", ("work_on", {})), "On it, sir.",
                   ("One moment.", ("work_on", {})), "Netflix is up on your screen.",
                   ("", ("work_on", {})), "On it."])
    tools = Tools()

    async def main():
        r = make_rig(scale=SCALE, script=lambda request: next(rounds), tools=tools)
        tools.tts = r.tts
        await r.turn(utterance("run that research again"), timeout=20.0)
        first = said(r)[:]
        await r.turn(utterance("pull up netflix"), timeout=20.0)
        second = said(r)[len(first):]
        await r.turn(utterance("look into snowboard bindings"), timeout=20.0)
        third = said(r)[len(first) + len(second):]
        notes = [t.notes for t in r.session.recorder.traces]
        await r.close()
        return first, second, third, notes

    first, second, third, notes = asyncio.run(main())
    assert first == ["Running it again now, sir."]                      # once; the "On it, sir." after it is dropped
    assert second == ["One moment.", "Netflix is up on your screen."]   # a real report after a tool is always said
    assert third == ["On it."]                                          # said nothing before the tool: the "On it" stands
    assert any(n.get("ack_dropped") for n in notes)
