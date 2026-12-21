"""Find the work he means in his Class Content folder: "PPS 6", "the chem lab", "mechanics", "lecture 14".

Each course folder holds the same sections (the class-content skill keeps them): Assignments & Labs, Lectures,
Tests & Exams, Study Plans, 00 Class-Wide. This matches his words against those folder and file names and against his
homework list, all on this laptop, so "pull up PPS 6" costs no network call and no extra model round.

Read-only. Only ever returns paths inside the Class Content folder, and only document types (never a program).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from jarvis.reach.classes import ClassContent, Due
from jarvis.reach.ls import SEARCH_AGE, known_file, ls

SECTIONS = ("Assignments & Labs", "Lectures", "Tests & Exams", "Study Plans", "00 Class-Wide (all lectures)")
OPENABLE = (".pdf", ".docx", ".doc", ".pptx", ".xlsx", ".html", ".htm", ".md", ".txt", ".m", ".py", ".png", ".jpg")
STOP = {"the", "my", "on", "for", "a", "an", "to", "up", "pull", "open", "work", "lets", "let", "s", "do", "start", "and", "of",
        "in", "with", "me", "show", "get", "please", "some", "that", "this", "it", "homework", "stuff", "i", "need", "want"}
DEPTH, MAX_SEEN = 4, 4000   # how far below a section a name is looked for, and the most names looked at
NOT_FIRST = ("solution", "answer", "template", "rubric")   # he opens the questions first, not the answers


def tokens(text: str, *, section: str = "") -> list[str]:
    """Words and numbers, with his shorthand spelled out: PPS 6, P6, problem set 6 -> practice 6; L14 -> lecture 14."""
    t = text.lower()
    t = re.sub(r"\bpractice problem sets?\b|\bproblem sets?\b|\bpps(?=\s?\d|\b)|\bps(?=\s?\d)", " practice ", t)   # "PPS8" as well as "PPS 8"
    if section.startswith("Study"):
        t = re.sub(r"\bp0*(\d+)\b", r" plan \1 ", t)
    t = re.sub(r"\bp0*(\d+)\b", r" practice \1 ", t)
    t = re.sub(r"\bl0*(\d+)\b|\blec(?:ture)?\s?0*(\d+)\b", lambda m: f" lecture {m.group(1) or m.group(2)} ", t)
    t = re.sub(r"\bmid ?terms?\b|\bexams?\b|\btests?\b", " test ", t)
    t = re.sub(r"\blabs?\b", " lab ", t)
    out = []
    for w in re.findall(r"[a-z]+|\d+(?:\.\d+)*", t):   # "2.3" is one number: assignment 2.3 is not assignment 2.1
        w = w.lstrip("0") or "0" if w.isdigit() else w
        if w not in STOP:
            out.append(w)
    return out


def pick_course(cc: ClassContent, ask: str) -> dict | None:
    """The course in what he said: a code (GE 122), its letters (chem, phys, math) or a word of its title (mechanics)."""
    m = re.search(r"\b([A-Za-z]{2,5})\s?-?(\d{3})\b", ask)
    if m and (c := cc.course(f"{m.group(1)}{m.group(2)}")):
        return c
    found = cc.courses()
    for w in re.findall(r"[a-z]{3,}", ask.lower()):
        if w in STOP or w in ("practice", "lecture", "test", "lab", "plan", "problem", "set", "quiz", "assignment"):
            continue
        hits = [c for c in found if re.sub(r"[^a-z]", "", str(c["course"]).lower()).startswith(w[:4])
                or (len(w) >= 4 and w in re.sub(r"[^a-z ]", "", str(c.get("title") or "").lower()).split())
                or (len(w) >= 4 and any(t.startswith(w) or (len(t) >= 5 and w.startswith(t))   # "communications" ~ "communication"
                                        for t in re.sub(r"[^a-z ]", "", str(c.get("title") or "").lower()).split()))]
        if len(hits) == 1:
            return hits[0]
    return None


def course_folder(cc: ClassContent, code: str) -> Path | None:
    for d in ls(cc.root, max_age=SEARCH_AGE):   # the names kept in memory (v0.38.1): no disk
        if d.is_dir and (d.name == code or d.name.startswith(f"{code} - ")):
            return d.path
    return None


@dataclass
class Work:
    course: str
    label: str                       # "Practice 6", "Lab 3 - Work and Energy", "GE 122"
    path: Path | None = None         # the folder or file it lives in
    files: list[Path] = field(default_factory=list)   # what to open, the questions first
    due: Due | None = None
    url: str = ""                    # the assignment's own page (Canvas, WebAssign), when his homework list has it
    why: str = ""                    # how it was chosen, when he didn't name it ("the next thing due")


def _entries(folder: Path) -> list[tuple[Path, str]]:
    out = []
    for section in SECTIONS:
        try:
            out += [(e.path, section) for e in sorted(ls(folder / section, max_age=SEARCH_AGE), key=lambda e: e.name)
                    if not e.name.startswith("_")]
        except OSError:
            continue
    return out


def _matches(entries: list[tuple[Path, str]], want: list[str], levels: int | None = None) -> list[tuple[float, Path]]:
    """Entries that match his words, with their scores. The sections' own entries first; only when none of those
    match, one folder deeper (v0.29.4: "MATH 133 PPS 8" is Tests & Exams > Practice Problem Sets > PPS8 ..., and
    work_on said it wasn't there, 28 Nov). At most DEPTH levels, and never into a folder named _ or . first."""
    level, seen = list(entries), 0
    levels = DEPTH if levels is None else levels
    for depth in range(levels):   # the sections' own entries, then one folder down at a time; the shallowest match wins
        # below the top level every word he said must be in the name: "perspective handout" is not "Slides & Handouts"
        scored = [(_score(want, tokens(e.name, section=sec), every=depth > 0), e) for e, sec in level]
        scored = [s for s in scored if s[0] > 0]
        if scored:
            return scored
        if depth + 1 >= levels:   # the last level searched: don't read the one below it
            break
        level = _below(level)
        seen += len(level)
        if not level or seen > MAX_SEEN:
            break
    return []


def _below(level: list[tuple[Path, str]]) -> list[tuple[Path, str]]:
    out = []
    for e, sec in level:
        if known_file(e):   # its folder's listing already said so: nothing to read (v0.38.1)
            continue
        out += [(c.path, sec) for c in sorted(ls(e, max_age=SEARCH_AGE), key=lambda c: c.name) if not c.name.startswith("_")]
    return out


_OFFERED: dict[str, tuple[str, Path]] = {}   # a name near() offered -> (course, where it is): this process only


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\(\s*[A-Za-z]{2,5}\s?\d{3}\s*\)\s*$", "", name).lower()).strip()


def offered(ask: str) -> tuple[str, Path] | None:
    """The file or folder behind a name near() handed out a moment ago. 29 Nov: Jarvis called work_on again with
    "PPS7 - RLO7 Summary Statistics and Linear Regression (L14-L16)", exactly as offered, and got a GE 122 lecture,
    because the name's own "(L14-L16)" read as lecture numbers. An offered name now comes back as that same thing."""
    hit = _OFFERED.get(_key(ask))
    if hit is None:   # the course put in front instead of behind: "MATH 133 PPS7 - RLO7 ..."
        hit = _OFFERED.get(_key(re.sub(r"^\s*[A-Za-z]{2,5}\s?\d{3}\b", "", ask)))
    return hit if hit is not None and hit[1].exists() else None


def near(cc: ClassContent, ask: str, limit: int = 4) -> list[str]:
    """Nothing matched outright: the closest names anywhere in his courses, as "name (course)", so Jarvis can offer
    them instead of saying it isn't there. A name counts by how many of his words (and numbers) it holds."""
    want = set(tokens(respell(cc, ask)))
    found: list[tuple[int, str]] = []
    where: dict[str, tuple[str, Path]] = {}
    for c in cc.courses():
        code = str(c["course"])
        folder = course_folder(cc, code)
        if folder is None:
            continue
        mine = want - set(tokens(code)) - set(tokens(str(c.get("title") or "")))
        level, seen = _entries(folder), 0
        for _ in range(DEPTH):
            for e, sec in level:
                hits = len(mine & set(tokens(e.name, section=sec)))
                if hits:
                    name = e.stem if e.suffix.lower() in OPENABLE else e.name
                    found.append((hits, f"{name} ({code})"))
                    where[f"{name} ({code})"] = (code, e)
            level = _below(level)
            seen += len(level)
            if not level or seen > MAX_SEEN:
                break
    found.sort(key=lambda f: -f[0])
    out: list[str] = []
    for _, name in found:
        if name not in out:
            out.append(name)
    for name in out[:limit]:
        _OFFERED[_key(name)] = where[name]
    return out[:limit]


def _best(scored: list[tuple[float, Path]]) -> Path:
    """The best match; between equals, the questions before the answers ("PPS8 - RLO8 ..." over "PPS8 - Solutions")."""
    return max(scored, key=lambda s: (round(s[0]), not any(n in s[1].name.lower() for n in NOT_FIRST), s[0]))[1]


def _score(want: list[str], have: list[str], *, every: bool = False) -> float:
    if not want:
        return 0.0
    nums_w, nums_h = [w for w in want if w[0].isdigit()], [h for h in have if h[0].isdigit()]
    if nums_w and nums_w[0] not in nums_h[:1]:     # "practice 6" is not "practice 5" (the name's first number decides)
        return 0.0
    words = [w for w in want if not w[0].isdigit()]
    hit = sum(1 for w in words if w in have or any(h.startswith(w) and len(w) >= 4 for h in have)
              or (len(w) >= 5 and w.endswith("s") and any(h.startswith(w[:-1]) for h in have)))   # "stats" ~ "statistics"
    # below the top every word must be in the name; with the right number and three or more words, all but one
    # (29 Nov: "math 133 PPS 7 stats and regression" did not find "PPS7 - RLO7 Summary Statistics and Linear Regression")
    need = len(words) - 1 if every and nums_w and len(words) >= 3 else len(words)
    if words and (not hit or every and hit < need):
        return 0.0
    return hit + (1.0 if nums_w else 0.0) - 0.01 * len(have)   # the tighter name wins a tie


FIRST = ("question", "handout", "instruction", "assignment sheet", "brief", "problem set")   # what the work asks
# v0.61.0 (Bar level 7, 21 Dec): "pull up assignment 5" opened "A5 my work - draft" and "A5 my work FINAL (2)" by
# the alphabet, never the questions. Copies of one piece of his own work differ only by these words: the newest
# copy stands for them all, and the older ones come last.
VERSION = re.compile(r"\b(?:draft|final|finished|v\d+|version \d+|copy|rev\d*|old|new|latest)\b|\(\d+\)", re.I)


def family(name: str) -> str:
    """The name without its version words: "A5 my work FINAL (2).pdf" and "A5 my work - draft.pdf" are one family."""
    return re.sub(r"[\s_\-]+", " ", VERSION.sub(" ", Path(name).stem.lower())).strip()


def _openable(path: Path, want: list[str] | tuple = ()) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() in OPENABLE else []
    try:
        files = [f for f in sorted(path.iterdir()) if f.is_file() and f.suffix.lower() in OPENABLE and not f.name.startswith(("_", ".", "~"))]
    except OSError:
        return []
    order = {".pdf": 0, ".html": 1, ".htm": 1, ".docx": 2}
    when = {f: _mtime(f) for f in files}
    newest: dict[str, float] = {}
    for f in files:
        newest[family(f.name)] = max(newest.get(family(f.name), 0.0), when[f])
    words = [w for w in want if not w[0].isdigit() and len(w) >= 4]

    def rank(f: Path):
        low = f.name.lower()
        return (-sum(1 for w in words if w in low),                 # the words he said ("the questions") first
                any(n in low for n in NOT_FIRST),                   # never the answers first
                when[f] < newest[family(f.name)],                   # an older copy of his own work after the newest
                not any(n in low for n in FIRST),                   # what the work asks before what he made of it
                order.get(f.suffix.lower(), 3), -when[f], low)
    return sorted(files, key=rank)


def _mtime(f: Path) -> float:
    try:
        return f.stat().st_mtime
    except OSError:
        return 0.0


def _course_holding(cc: ClassContent, want: list[str]) -> dict | None:
    """No course in what he said: the one course whose folders hold it. A name must match (number and a word); the
    words that only describe the class ("drawing", "sketching") then choose between courses by how many of them
    appear anywhere in that course's own lecture and assignment names. A tie means ask him, not guess."""
    ranked = []
    for c in cc.courses():
        folder = course_folder(cc, str(c["course"]))
        if folder is None:
            continue
        entries = _entries(folder)
        names = [tokens(e.name, section=sec) for e, sec in entries]
        best = max((s[0] for s in _matches(entries, want, levels=2)), default=0.0)   # every course is looked at: keep it shallow
        if best <= 0:
            continue
        seen = {t for n in names for t in n}
        about = sum(1 for w in want if len(w) >= 4 and not w[0].isdigit()
                    and any(t == w or (len(w) >= 5 and (t.startswith(w[:5]))) for t in seen))
        ranked.append((round(best) + about, best, c))
    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    return ranked[0][2]


def respell_words(ask: str, words: list[str], least: float = 0.75) -> str:
    """Speech-to-text splits and garbles course words ("stat ix" for statics). Each run of one to three of his words
    that sounds like one of these words (his course titles) is replaced by it; everything else stays as he said it.
    v0.56.0, round 3: work_on was handed "stat ix assignment" and found nothing."""
    from difflib import SequenceMatcher  # noqa: PLC0415

    from jarvis.reach.apps import _sound  # noqa: PLC0415 - the same rough sound spelling open_app uses

    known = {w.lower() for w in words if len(w) >= 5}
    said = ask.split()
    lower = [w.lower() for w in said]
    out, i = [], 0
    while i < len(said):
        if lower[i] in known or lower[i] in STOP or lower[i] in ("open", "the", "my", "for"):
            out.append(said[i])
            i += 1
            continue
        best = None
        for n in (3, 2, 1):
            if i + n > len(said):
                continue
            piece = "".join(lower[i:i + n])
            if len(piece) < 4 or any(re.search(r"\d", w) for w in lower[i:i + n]):
                continue
            for word in known:
                r = SequenceMatcher(None, _sound(piece), _sound(word)).ratio()
                if r >= least and (best is None or r > best[0]):
                    best = (r, word, n)
        if best is not None and "".join(lower[i:i + best[2]]) != best[1]:
            out.append(best[1])
            i += best[2]
        else:
            out.append(said[i])
            i += 1
    return " ".join(out)


def respell(cc: ClassContent, ask: str) -> str:
    """respell_words with the words of his course titles."""
    words = [w for c in cc.courses() for w in re.findall(r"[A-Za-z]+", str(c.get("title") or ""))]
    return respell_words(ask, words) if words else ask


def find(cc: ClassContent, ask: str, now: datetime) -> Work | None:
    """The piece of work he means, or None. With only a course ("let's work on mechanics") it is the next thing due
    there, else the latest lecture."""
    ask = respell(cc, ask)
    due = cc.due(now, days=30)
    again = offered(ask)
    if again is not None:
        code, path = again
        label = path.stem if path.suffix.lower() in OPENABLE else path.name
        scored = [(_score(tokens(label), tokens(d.title)), d) for d in due if d.course == code]
        mine = max((s for s in scored if s[0] > 0), key=lambda s: s[0], default=None)
        return Work(code, label, path, _openable(path), mine[1] if mine else None,
                    mine[1].url if mine and mine[1].url.startswith("https://") else "", "")
    course = pick_course(cc, ask)
    want = tokens(ask)
    if course:
        code_words = set(tokens(str(course["course"]))) | set(tokens(str(course.get("title") or "")))
        want = [w for w in want if w not in code_words or w.isdigit() and w not in tokens(str(course["course"]))]
        code = str(course["course"])
        want = [w for w in want if w != code.split()[-1]]   # the "122" of GE 122 is not "practice 122"
    best_due = None
    if want:
        scored = [(_score(want, tokens(d.title)), d) for d in due if course is None or d.course == course["course"]]
        words = {w for w in want if not w[0].isdigit()}
        # no course named: something due decides the course only if it holds at least half of his words
        scored = [s for s in scored if s[0] > 0 and (course is not None or 2 * len(words & set(tokens(s[1].title))) >= len(words))]
        if scored:
            best_due = max(scored, key=lambda s: (s[0], -s[1].due.timestamp()))[1]
    if course is None and best_due is not None:
        course = cc.course(best_due.course)
    if course is None and want:
        course = _course_holding(cc, want)   # "assignment 2.3 for drawing and sketching": no course named, so look in all
    why = ""
    if course is None:
        return None
    code = str(course["course"])
    if not want:   # only the course: the next thing due there
        mine = [d for d in due if d.course == code]
        if mine:
            best_due, want, why = mine[0], tokens(mine[0].title), "the next thing due"
    folder = course_folder(cc, code)
    pick: Path | None = None
    if folder is not None:
        entries = _entries(folder)
        if want:
            scored = _matches(entries, want)
            if scored:
                pick = _best(scored)
        if pick is None and (not want or why):   # nothing due matched a folder: the latest lecture
            lectures = [e for e, sec in entries if sec == "Lectures" and e.is_dir() and re.match(r"L\d+", e.name)]
            if lectures:
                pick, why = lectures[-1], why or "the latest lecture"
    if pick is None and best_due is None:
        if want:
            return None   # he named something and nothing matches: say so, don't open something else
        return Work(code, code, folder, _openable(folder / "index.html") if folder else [], None, "", "the course page")
    label = pick.stem if pick is not None and pick.is_file() else pick.name if pick is not None else best_due.title
    link = best_due.url if best_due is not None and best_due.url.startswith("https://") else ""
    return Work(code, label, pick, _openable(pick, want) if pick is not None else [], best_due, link, why)
