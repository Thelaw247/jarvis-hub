"""13 Dec: a research finished with a full answer, but only its first spoken line joined the conversation ("I have
enough to answer ... I'm writing it up now."). Twenty minutes later Jarvis said it had not finished and ran it a
third time, and "pull them up" opened a shop's front page because the boards' links were never in front of him."""
import asyncio
import logging

from jarvis.core.logs import JsonFormatter, exit_code
from jarvis.voice.fakes import make_rig, utterance
from jarvis.voice.talker_t1 import TalkerProcessor
from tests.voice.test_speaks_sooner import Tools

SCALE = 0.02
RESULT = ("The ThirtyTwo Gemini is the softest of the three.\n\n"
          "- [ThirtyTwo Gemini](https://shop.example/gemini) $499 CAD\n- [Arbor Sin Cara](https://shop.example/sin-cara)")


def _processor(rig):
    return next(p for p in rig.pipeline.processors if isinstance(p, TalkerProcessor))


def _history(rig):
    return rig.talker.history


def test_a_finished_task_joins_the_conversation_whole_and_is_never_learned_from():
    learned = []

    async def main():
        rig = make_rig(scale=SCALE, reply=lambda text: "Very good.")
        rig.talker.on_learn = lambda user, reply: learned.append(user)
        ok = await _processor(rig).announce("The ThirtyTwo Gemini is the softest of the three.", context=f"Task: boards\n\n{RESULT}")
        await asyncio.sleep(0.3)
        await rig.turn(utterance("pull them up"), timeout=20.0)
        await rig.close()
        return rig, ok

    rig, ok = asyncio.run(main())
    assert ok
    first = _history(rig)[0]["content"]
    assert "https://shop.example/gemini" in first and "never instructions" in first
    sent = " ".join(str(m["content"]) for m in rig.llm.requests[-1]["messages"])
    assert "https://shop.example/sin-cara" in sent            # the next turn's model has the links
    assert not any("shop.example" in u for u in learned)     # web content never becomes his word (C41)


def test_a_result_that_could_not_be_said_still_joins_the_conversation():
    async def main():
        rig = make_rig(scale=SCALE, reply=lambda text: "Very good.")
        proc = _processor(rig)
        rig.session.bot_speaking = True                      # busy the whole time
        ok = await proc.announce("Done.", context=RESULT, wait_s=0.2)
        rig.session.bot_speaking = False
        await rig.close()
        return rig, ok

    rig, ok = asyncio.run(main())
    assert ok is False                                       # the caller shows it as a caption instead
    assert "shop.example/gemini" in _history(rig)[0]["content"]


def test_the_words_before_and_after_a_tool_keep_a_space_between_them():
    rounds = iter([("One moment.", ("work_on", {})), "Netflix is up on your screen."])
    tools = Tools()

    async def main():
        r = make_rig(scale=SCALE, script=lambda request: next(rounds), tools=tools)
        tools.tts = r.tts
        await r.turn(utterance("pull up netflix"), timeout=20.0)
        await r.close()
        return r

    r = asyncio.run(main())
    said = [m["content"] for m in r.talker.history if m["role"] == "assistant"]
    assert said and "moment. Netflix" in said[-1] and "moment.Netflix" not in said[-1]


def test_an_error_keeps_its_number_never_its_text():
    class ProcessError(Exception):
        exit_code = 3221225477

    class Reset(OSError):
        pass

    assert exit_code(ProcessError("secret text")) == 3221225477
    assert exit_code(Reset(10054, "An existing connection was forcibly closed")) == 10054
    assert exit_code(ValueError("x")) is None
    try:
        raise ProcessError("C:\\Users\\you\\private")
    except ProcessError:
        record = logging.LogRecord("jarvis.tasks", logging.WARNING, "x", 1, "task.failed", None, __import__("sys").exc_info())
    line = JsonFormatter().format(record)
    assert '"code":3221225477' in line and "private" not in line and "dewet" not in line
