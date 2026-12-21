"""Foresight (v0.57.0, round 4 of the Jarvis Bar): a few kinds of turn go to the slower half BEFORE the quick one answers.

Why: on 20 Dec the Bar's steadiest miss was "make me a study plan for it" three turns after he named the quiz. The
quick model (Haiku 5.5, thinking off) took "it" to mean his exams in general, one run in three, even with a rule
about it in its prompt. The slower half (Opus 5.5) gets it every time, but until now it was only asked when the
quick half was about to ask him to repeat or to say it can't (v0.53.0), which this miss never trips.

What goes first (`hard`), kept narrow on purpose because each one costs him a few seconds and about 2 cents:
- "it" / "them" / a bare "that" as the thing a request is about, when there are at least two exchanges behind it
  (with only one, the thing is in the line just before and the quick half has never missed it);
- making a plan ("make me a study plan", "help me plan my week"): a plan starts slow work anyway, so a short wait
  for the right plan costs little.

Judgment calls ("should I go to the top-up?", "can I go to the gym at seven?") are NOT sent: the quick half passed
every one of them 3 runs in 3 on the Bar, and the wait would be for nothing.

Pure string work. The talker asks; the slower half answers in two or three sentences, or "" (off, capped, slow).
"""
from __future__ import annotations

import re

# a pronoun the request acts on, after a verb or preposition: "for it", "open them", "remind me about that"
_REFERS = re.compile(r"""(?ix)
    \b(?:for|about|on|with|into|of|to|from|do|did|open|start|finish|plan|study|schedule|book|send|remind\s+me\s+about
        |work\s+on|help\s+me\s+with|look\s+(?:at|into)|find|add|move|cancel|prep(?:are)?(?:\s+for)?)\s+
    (?:it|them|that(?=\s*(?:$|[.,!?]|\s+(?:one|please|now|tonight|tomorrow|again|too|as\s+well|for\s+me)\b)))\b
""")
_PLAN = re.compile(r"""(?ix)
    \b(?:make|build|write|draft|put\s+together|give|set\s+up|come\s+up\s+with)\s+(?:me\s+)?(?:a|an)\s+(?:\w+\s+){0,2}plan\b
  | \bhelp\s+me\s+(?:plan|organi[sz]e)\b
  | \bplan\s+(?:out\s+)?(?:my|the|tonight|tomorrow|this|next)\b
  | \borgani[sz]e\s+my\s+(?:day|week|evening|weekend|night)\b
""")
MIN_TURNS_FOR_IT = 2   # exchanges behind "it" before it goes to the slower half


def hard(text: str, history: list[dict] | None = None) -> str:
    """Which kind of hard turn this is: "it", "plan", or "" for one the quick half answers alone."""
    said = " ".join(str(text or "").split())
    if len(said.split()) < 3:
        return ""
    if _PLAN.search(said):
        return "plan"
    exchanges = sum(1 for m in history or [] if isinstance(m, dict) and m.get("role") == "user")
    if exchanges >= MIN_TURNS_FOR_IT and _REFERS.search(said):
        return "it"
    return ""


ASK = {
    "it": ("He used \"it\", \"them\" or \"that\" for the thing this request is about. Work out from the exchanges "
           "which thing he named earlier that the request fits (the newest one that fits, even several turns back)."),
    "plan": ("He asked for a plan. Work out what it is for (the course, test or project, by name, from the exchanges "
             "and the now card), by when, and what the quick half should start or say now."),
}

AHEAD = ("Before you answer, the slower half of you thought this turn over. Its conclusion:\n{advice}\n"
         "Act on it now, in this reply: name the thing it names, in your words and in every tool's arguments. Never "
         "read it out and never say you had help.")
