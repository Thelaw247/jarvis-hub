"""v0.58.0: a request with several steps is finished. On 20 Dec the Jarvis Bar asked "what's due this week, and start
a study plan for whatever's worth the most": Jarvis looked up the due list and then asked "Shall I start the study
plan?", three runs in three. Now once a tool has answered, his request goes back in front of the model, for that turn only."""
import asyncio
from types import SimpleNamespace as NS

from jarvis.voice.config import VoiceConfig
from jarvis.voice.talker_t1 import CARRY_ON, TalkerT1, carry_on

from .test_thinks_before_asking import Client, Keyed


class Tools:
    LEVELS = ("full",)

    def __init__(self): self.ran = []
    def guide(self): return "guide"
    def params(self, level): return [{"name": "school", "description": "his due work", "input_schema": {"type": "object"}}]

    async def run(self, name, args, turn_id=None):
        self.ran.append(name)
        return NS(content="Due this week: MATH 133 midterm Thursday, worth 25%.", is_error=False)


def step(*pieces, tool=None):
    content = [NS(type="text", text="".join(pieces))] if pieces else []
    if tool:
        content.append(NS(type="tool_use", id="t1", name=tool, input={"about": "due"}))
    return NS(pieces=pieces, final=NS(content=content, stop_reason="tool_use" if tool else "end_turn",
                                      usage=NS(input_tokens=10, output_tokens=5)))


def test_the_request_rides_back_with_each_tool_answer_and_is_not_kept():
    said = "what's due this week, and start a study plan for whatever's worth the most"
    client = Client(step(tool="school"), step("[brisk] The midterm plan's under way, sir."))
    t = TalkerT1(VoiceConfig(), Keyed(), client_factory=lambda key: client, tools=Tools())
    out = []

    async def on_delta(d): out.append(d)
    asyncio.run(t.stream(said, on_delta, turn_id="t"))
    assert all(b != carry_on(said) for b in client.sent[0]["system"])      # not before a tool has answered
    assert client.sent[1]["system"][-1] == carry_on(said) and said in client.sent[1]["system"][-1]["text"]
    assert client.sent[1]["messages"][-1]["content"][0]["type"] == "tool_result"
    t.remember(said, "".join(out))
    kept = t.build_request("thanks")["messages"]
    assert all(not (isinstance(b, dict) and b.get("type") == "text") for m in kept if isinstance(m["content"], list)
               for b in m["content"])          # the reminder was for that turn only


def test_the_reminder_names_his_request_and_asks_for_no_narration():
    text = carry_on("open Fusion and the Arduino editor")["text"]
    assert "open Fusion and the Arduino editor" in text and "never about steps or tools" in text and "{said}" in CARRY_ON


def test_no_running_commentary_between_steps():
    from jarvis.voice.talker_t1 import Pacer

    p = Pacer()                                  # a short opening is said as it comes; the commentary is dropped
    assert p.feed("[brisk] One moment, ") == "" and p.feed("sir. Both are open now.") == "[brisk] One moment, sir. "
    assert p.settle(tool=True) == "" and p.dropped
    assert p.feed("Arranging them side by side.") == "" and p.settle(tool=True) == ""      # after a tool: nothing yet
    assert p.feed("[brisk] Fusion and the Arduino editor are side by side, sir.") == ""
    assert p.settle(tool=False) == "[brisk] Fusion and the Arduino editor are side by side, sir."   # the answer
    p = Pacer()                                  # a long opening before a tool is commentary too
    assert p.feed("Remember is a direct request, so I'll save it now and open the worksheet at the same time.") == ""
    assert p.settle(tool=True) == ""
    p = Pacer()                                  # an ordinary answer: all of it is said
    said = p.feed("[warm] Twenty to eight, sir. ") + p.feed("Physics is at nine.") + p.settle(tool=False)
    assert said == "[warm] Twenty to eight, sir. Physics is at nine."


def test_thinking_aloud_about_him_is_never_said_as_it_comes():
    from jarvis.voice.talker_t1 import Pacer

    p = Pacer()      # the Bar, 20 Dec: said aloud before two tools
    assert p.feed("Remembering a fact needs no further yes from him, since he asked outright. ") == ""
    assert p.settle(tool=True) == ""
    p = Pacer()
    assert p.feed('Remember is explicitly requested ("remember my lab partner is Sam"), so that\'s a yes. ') == ""
    assert p.settle(tool=True) == ""
    p = Pacer()      # announcing the step is commentary too
    assert p.feed("I'll look up the due date first. ") == "" and p.settle(tool=True) == ""
    p = Pacer()      # a real answer that mentions someone else still gets said, at the round's end
    assert p.feed("Alex says he'll be late. ") == "" and p.settle(tool=False) == "Alex says he'll be late. "


def test_a_slip_corrected_mid_sentence_is_said_once_corrected():
    from jarvis.voice.talker_t1 import Pacer, repaired

    slip = ("[brisk] Statics assignment five is due Thursday at 11:59 tonight... sorry, Thursday the seventeenth at "
            "11:59 pm. The reminder for Wednesday evening is ready.")
    fixed = "[brisk] Statics assignment five is due Thursday the seventeenth at 11:59 pm. The reminder for Wednesday evening is ready."
    assert repaired(slip) == fixed
    assert repaired("The lab is in room 1C80, sorry, 1C71.") == "The lab is in room 1C71."
    assert repaired("Twenty to eight, sir.") == "Twenty to eight, sir."          # nothing to repair
    for line in ("I'd go to the lab, rather than skip it.", "Oh dear, sorry to hear it.", "I'm sorry, that's rough."):
        assert repaired(line) == line
    p = Pacer()                                                                  # after a tool, held words are repaired
    p.feed("x. ")
    p.settle(tool=True)
    assert p.feed(slip) == "" and p.settle(tool=False) == fixed


def test_a_sentence_followed_straight_by_a_tool_call_was_commentary():
    from jarvis.voice.talker_t1 import Pacer, repaired

    p = Pacer()      # round 6: said aloud before remember and work_on
    assert p.feed("Remember is a direct request, so I save it now. ") == "" and p.settle(tool=True) == ""
    p = Pacer()      # a short line before a tool is still said while the tool runs
    assert p.feed("Opening Fusion now. ") == "Opening Fusion now. " and p.settle(tool=True) == ""
    assert repaired("Due Thursday at 11:59 tonight... no, Thursday the seventeenth at 11:59 pm.") == \
        "Due Thursday the seventeenth at 11:59 pm."
