"""His school records, filed on the Life Map (v0.50.0).

On 13 Dec his Life Map had places for everything and almost nothing in them: 44 facts, 37 of them Jarvis's own
abilities, 30 of 33 branches empty. His ask: "let's figure out a game plan to get actual data from my life, and then
put it in there." This is the first part of the plan he agreed to: the things that are already written down.

His study skills keep three files in Class Content (the same ones the hub's day and due lists read):
- schedule.json, from PAWS: each class, lab and tutorial with its days, times, room and instructor;
- courses.json, from his syllabi: each course's title and instructor, every assessment with its weight and due date,
  the exams, the weekly topics, and the recurring patterns.
Each becomes one sentence on its course's branch (School > the term > the course), with its source: PAWS or
Syllabus. They are records, not claims about him, so they are filed without asking (official sources, authority 4:
his own word always outranks them). Run again, an unchanged line is reaffirmed, a changed one (a due date moved)
replaces the old, and nothing is duplicated.

Runs in the background a few seconds after the core starts and once a day. Latency: none on a turn.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from .classes import ClassContent, clock, parse

log = logging.getLogger("jarvis.reach")

MOST_PER_COURSE = 40
KIND_WORD = {"lec": "lecture", "lecture": "lecture", "class": "lecture", "lab": "lab", "tut": "tutorial", "tutorial": "tutorial",
             "sem": "seminar", "seminar": "seminar"}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:48] or "x"


def _day(ts: Any) -> str:
    at = parse(ts)
    if at is None:
        return str(ts or "").strip()[:40]
    time = "" if (at.hour, at.minute) == (0, 0) else f", {clock(at)}"
    return f"{at:%a} {at.day} {at:%b}{time}"


def _s(value: Any, most: int = 160) -> str:
    return " ".join(str(value or "").split())[:most]


def paws_lines(cc: ClassContent) -> list[tuple[str, str, str, float]]:
    """(course, key, sentence, importance) from his PAWS timetable."""
    sched = cc.load("schedule.json")
    out = []
    for m in (sched.get("meetings") or []) if isinstance(sched, dict) else []:
        if not isinstance(m, dict) or not m.get("course") or not m.get("start"):
            continue
        code, kind = _s(m["course"], 12), KIND_WORD.get(_s(m.get("type")).lower(), _s(m.get("type"), 16).lower() or "class")
        days = ", ".join(_s(d, 9) for d in m.get("days") or [])
        where = " ".join(p for p in (_s(m.get("building"), 20), _s(m.get("room"), 12)) if p)
        text = f"{code} {kind}" + (f" (section {_s(m.get('section'), 8)})" if m.get("section") else "") + \
               f" meets {days or 'on set dates'} {clock(_s(m['start'], 5))} to {clock(_s(m.get('end') or m['start'], 5))}" + \
               (f" in {where}" if where else "") + "." + (f" Instructor: {_s(m.get('instructor'), 60)}." if m.get("instructor") else "")
        out.append((code, f"meets:{_key(kind)}:{_key(m.get('section') or days)}", text, 0.5))
    return out


def syllabus_lines(cc: ClassContent) -> list[tuple[str, str, str, float]]:
    """(course, key, sentence, importance) from the syllabi his skills have read."""
    data = cc.load("courses.json")
    out = []
    for c in (data.get("courses") or []) if isinstance(data, dict) else []:
        if not isinstance(c, dict) or not c.get("course"):
            continue
        code, mine = _s(c["course"], 12), []
        if c.get("title"):
            mine.append(("what", f"{code} is {_s(c['title'], 90)}" + (f", taught by {_s(c['instructor'], 60)}" if c.get("instructor") else "") + ".", 0.6))
        seen: dict[str, int] = {}   # v0.50.1: "Lab report" five times in one course is five records, not one
        for a in c.get("assessments") or []:
            if isinstance(a, dict) and a.get("title"):
                seen[_key(a["title"])] = seen.get(_key(a["title"]), 0) + 1
        nth: dict[str, int] = {}
        for a in c.get("assessments") or []:
            if not isinstance(a, dict) or not a.get("title"):
                continue
            bits = [f"worth {a['weight']}%" if isinstance(a.get("weight"), int | float) and a["weight"] else "",
                    f"due {_day(a['due'])}" if a.get("due") else "", f"on {_s(a['platform'], 30)}" if a.get("platform") else ""]
            tags = [w for w, on in (("practice, not graded", a.get("practice")), ("group work", a.get("group")), ("only if it applies", a.get("conditional"))) if on]
            text = f"{code} {_s(a['title'], 80)}" + (f" ({_s(a['type'], 20)})" if a.get("type") else "") + \
                   (": " + ", ".join(b for b in bits if b) if any(bits) else "") + (f" ({'; '.join(tags)})" if tags else "") + "."
            key = _key(a["title"])
            if seen[key] > 1:   # told apart by its place among its namesakes, so a moved due date still replaces the old one
                nth[key] = nth.get(key, 0) + 1
                key += f":{nth[key]}"
            mine.append((f"assessment:{key}", text, 0.6))
        for e in c.get("exams") or []:
            if not isinstance(e, dict) or not e.get("title"):
                continue
            bits = [f"on {_day(e['start'])}" if e.get("start") else "", f"in {_s(e['location'], 40)}" if e.get("location") else "",
                    f"worth {e['weight']}%" if isinstance(e.get("weight"), int | float) and e["weight"] else ""]
            mine.append((f"exam:{_key(e['title'])}", f"{code} {_s(e['title'], 80)}: " + ", ".join(b for b in bits if b) + ".", 0.8))
        topics = [f"{t.get('week')}: {_s(t.get('topic'), 70)}" for t in c.get("lecture_schedule") or [] if isinstance(t, dict) and t.get("topic")]
        if topics:
            mine.append(("topics", f"{code} topics by week. " + "; ".join(topics)[:900] + ".", 0.4))
        for i, pattern in enumerate(c.get("patterns") or []):
            if _s(pattern):
                mine.append((f"pattern:{i + 1}", f"{code}: {_s(pattern, 240)}", 0.5))
        out += [(code, key, text, weight) for key, text, weight in mine[:MOST_PER_COURSE]]
    return out


async def sync_school(memory: Any, cc: ClassContent, now: datetime | None = None) -> dict[str, int]:
    """File his timetable and syllabi on the Life Map. → {"courses", "facts"}. Raises nothing it can handle."""
    from jarvis.memory.model import ClaimIn, EpisodeIn  # noqa: PLC0415

    sched = cc.load("schedule.json") or {}
    term = _s(sched.get("term_label") or (cc.load("courses.json") or {}).get("term") or "This term", 30)
    groups = (("connector:paws", "His class timetable (PAWS, schedule.json).", paws_lines(cc)),
              ("connector:syllabus", "His courses, assessments and exams (syllabi, courses.json).", syllabus_lines(cc)))
    titles = {str(c["course"]): _s(c.get("title"), 60) for c in cc.courses()}
    codes = sorted({code for _, _, lines in groups for code, *_ in lines})
    if not codes:
        return {"courses": 0, "facts": 0}
    for name, parent, extra in [(term, "school", {})] + [(code, term, {"aliases": tuple(t for t in (titles.get(code),) if t),
                                                                       "glyph": code.split()[0][:2].upper()}) for code in codes]:
        try:
            await memory.create_branch(name, parent, created_by="official", **extra)
        except Exception:  # noqa: BLE001, S110 - it is there already (or the tree is full at that level): file what we can
            pass
    filed = 0
    for channel, about, lines in groups:
        if not lines:
            continue
        claims = [ClaimIn(text=text, subject=code, subject_type="course", predicate=key, value=text, branch=code,
                          confidence=1.0, importance=weight) for code, key, text, weight in lines]
        await memory.add_episode(EpisodeIn(content=about, channel=channel, speaker="system"), claims)
        filed += len(claims)
    log.info("records.synced", extra={"count": filed, "kind": "school"})
    return {"courses": len(codes), "facts": filed}
