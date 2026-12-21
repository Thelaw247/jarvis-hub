"""Does what Jarvis said match what he did? (v0.41.0)

His note of 6 Dec: "jarvis talks a little too much and every now and again there is some inconsistency between what
he is saying and what he is doing." The recording of 29 Nov has both in one turn: five sentences for one request,
and "I'll set the arrangement once it appears" with nothing arranged.

The rules that stop it are in the prompt (jarvis/tools/voice.py). This measures it, on every answered turn, so the
next week's log says how often it still happens without anyone's words being kept (C21): three numbers go on the
turn's record.
  said_words   how long the reply was
  said_undone  he said something was opened, arranged, marked, connected, booked or saved, and no tool of that
               kind succeeded in the turn (1), else absent
  promised     he said he would do something later ("I'll ... once it appears"); he cannot act between turns (1)
"""
from __future__ import annotations

import re

# what he claims  ->  the tools that can make it true
CLAIMS: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = (
    (re.compile(r"\b(is (now )?(open|up)|(i have|i've|i) (opened|pulled up|brought up)|opened (it|that|them)|is opening|opening now)\b", re.I),
     frozenset({"work_on", "open_app", "where_is", "browse", "show_page", "sign_in", "make_window", "read_document",
                "use_skill"})),
    (re.compile(r"\b(on the (left|right)( half)?|side by side|arranged|are arranged|is arranged|top (left|right)|bottom (left|right))\b", re.I),
     frozenset({"arrange_windows"})),
    # "marked" as in done, not "marked down from $220" (13 Dec, a price from a research)
    (re.compile(r"\b(marked(?! (down|up|at|from)\b)|ticked off|off your list|is off the list)\b", re.I),
     frozenset({"mark_done"})),
    # a claim that something IS connected now, not a list of what is paired ("Paired devices are the Q30, ...")
    (re.compile(r"\b((is|are|'s|now|i've|i have|i) (now )?(connected|paired)|connected (it|them|you))\b", re.I),
     frozenset({"bluetooth"})),
    (re.compile(r"\b(booked|on your calendar now|added to your calendar|in your calendar now|moved it to)\b", re.I), frozenset({"calendar"})),
    (re.compile(r"\b(saved|i'll remember|i will remember|noted, sir|i have noted|filed|created the|made the folder)\b", re.I),
     frozenset({"remember", "learn", "life_map", "files", "apply_job", "draft", "forget"})),
)
PROMISE = re.compile(r"\b(i'll|i will|i shall|let me)\b[^.?!]{0,80}\b(once|when|as soon as|after) (it|that|they|the \w+)\b[^.?!]{0,40}\b"
                     r"(appears?|opens?|loads?|finishes|is ready|is up|shows?|starts?)\b|\b(in a moment|shortly|in a minute),? (i'll|i will)\b", re.I)
QUESTION_TAIL = re.compile(r"\b(shall i|should i|would you like|do you want|want me to)\b[^.?!]*\?\s*$", re.I)


def tools_run(added: list[dict] | None) -> list[tuple[str, bool]]:
    """(tool, did it succeed) for every tool call in the messages a turn added."""
    names: dict[str, str] = {}
    out: list[tuple[str, bool]] = []
    for m in added or []:
        for block in m.get("content") if isinstance(m.get("content"), list) else []:
            block = block if isinstance(block, dict) else getattr(block, "__dict__", {})
            if block.get("type") == "tool_use":
                names[str(block.get("id"))] = str(block.get("name"))
            elif block.get("type") == "tool_result":
                out.append((names.get(str(block.get("tool_use_id")), "?"), not block.get("is_error")))
    return out


def check(reply: str, ran: list[tuple[str, bool]]) -> dict[str, int]:
    text = " ".join(str(reply or "").split())
    notes = {"said_words": len(text.split())}
    done = {name for name, ok in ran if ok}
    # an offer ("shall I open it?") names the act without claiming it: judge what comes before the question
    body = QUESTION_TAIL.sub("", text)
    if any(claim.search(body) and not (done & tools) for claim, tools in CLAIMS):
        notes["said_undone"] = 1
    if PROMISE.search(text):
        notes["promised"] = 1
    return notes
