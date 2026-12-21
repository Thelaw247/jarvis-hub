"""The scorecard (v0.51.0): is Jarvis getting better? Numbers from the review recording, and nothing but numbers.

    python tools/review_numbers.py [<Jarvis folder>]          # default C:\\Jarvis; prints, and saves logs\\scorecard.txt

JARVIS_RESEARCH_BUILD_UP.md, the method: measure, find the worst failure, fix it, replay it, ship. These are the
measures, per recorded day and over all of them:

  turns        things he said that got a reply
  asked back   replies that ended in a question (15 Dec: 30%; the aim is under 10%)
  may I        of those, questions asking leave for something free (open, show, arrange, look, find)
  can't        replies that said he can't do something
  pushed       times De Wet had to push back ("no", "why can't you", "I said", "that's not")
  thought      turns where the slower half was asked before answering (v0.53.0), and how many of those it answered
  learned      times the learning pass noticed something, out of the times it looked
  first word   seconds from the end of his sentence to Jarvis's voice: the middle one, and the slow end (19 in 20)

It reads his words to count them and writes none of them: the output is safe for the log folder (C21).
"""
from __future__ import annotations

import json
import re
import statistics
import sys
import time
from pathlib import Path

MAY_I = re.compile(r"\b(shall i|should i|would you like me to|want me to|do you want me to|may i|can i)\b.*\b"
                   r"(open|arrange|move|show|pull up|bring up|look|search|find|launch|put)\b", re.I)
CANT = re.compile(r"\b(i can't|i cannot|i can not|i'm not able to|i am not able to|isn't something i|not been set up to|can't do that)\b", re.I)
PUSHED = re.compile(r"^\W*(no\b|nope\b|why can't|why can you not|i said\b|that's not|that is not|not what i|i told you)", re.I)


def read(path: Path) -> list[dict]:
    rows = []
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("{"):
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
    except OSError:
        pass
    return rows


def count(rows: list[dict]) -> dict:
    n = {"turns": 0, "asked": 0, "may_i": 0, "cant": 0, "pushed": 0, "looked": 0, "learned": 0, "thought": 0, "helped": 0, "times": []}
    for r in rows:
        kind = r.get("k")
        if kind == "turn.said":
            said, reply = str(r.get("asked") or ""), str(r.get("reply") or "").strip()
            n["turns"] += 1
            if reply.endswith("?"):
                n["asked"] += 1
                if MAY_I.search(reply):
                    n["may_i"] += 1
            if CANT.search(reply):
                n["cant"] += 1
            if PUSHED.search(said):
                n["pushed"] += 1
        elif kind == "log" and "learning" in str(r.get("logger", "")):
            n["looked"] += 1
            fields = r.get("fields")
            got = fields.get("count") if isinstance(fields, dict) else None
            if got is None:
                hit = re.search(r"'count':\s*(\d+)", str(fields))
                got = int(hit.group(1)) if hit else (1 if "kind" in str(fields) else 0)
            if got:
                n["learned"] += 1
        elif kind == "think.consult":
            n["thought"] += 1
            if str(r.get("advice") or "").strip():
                n["helped"] += 1
        elif kind == "turn.timing":
            ms = r.get("ms")
            out = ms.get("audio_out") if isinstance(ms, dict) else None
            if out is None:
                hit = re.search(r"'audio_out':\s*([\d.]+)", str(ms))
                out = float(hit.group(1)) if hit else None
            if out:
                n["times"].append(float(out) / 1000.0)
    return n


def line(name: str, n: dict) -> str:
    turns = n["turns"] or 1
    times = sorted(n["times"])
    speed = (f"{statistics.median(times):.2f} s, slow end {times[min(len(times) - 1, int(len(times) * 0.95))]:.2f} s"
             if times else "no timings")
    return (f"{name:<11} turns {n['turns']:>3}   asked back {n['asked']:>3} ({n['asked'] / turns:>4.0%})   may I {n['may_i']:>2}   "
            f"can't {n['cant']:>2}   pushed {n['pushed']:>2}   thought {n['helped']} of {n['thought']}   learned {n['learned']} of {n['looked']}   first word {speed}")


def scorecard(root: Path) -> str:
    days = sorted(p for p in (root / "logs" / "review").glob("20??-??-??") if (p / "events.jsonl").is_file())
    total = {"turns": 0, "asked": 0, "may_i": 0, "cant": 0, "pushed": 0, "looked": 0, "learned": 0, "thought": 0, "helped": 0, "times": []}
    lines = [f"Jarvis scorecard, {time.strftime('%Y-%m-%d %H:%M')} (from the review recording; numbers only)", ""]
    for day in days:
        n = count(read(day / "events.jsonl"))
        if not n["turns"]:
            continue
        lines.append(line(day.name, n))
        for key, value in n.items():
            total[key] += value
    lessons = 0
    for page in (root / "briefs").glob("*.md"):
        try:
            lessons += sum(1 for row in page.read_text(encoding="utf-8").splitlines() if re.match(r"^- \d{4}-\d{2}-\d{2}: ", row))
        except OSError:
            continue
    lines += ["", line("all days", total), f"lessons on disk: {lessons}", "",
              "Aims: asked back under 10%; may I 0; can't only when it is true; pushed 0."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]) if args else Path(r"C:\Jarvis")
    text = scorecard(root)
    print(text)
    try:
        (root / "logs").mkdir(parents=True, exist_ok=True)
        (root / "logs" / "scorecard.txt").write_text(text + "\n", encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
