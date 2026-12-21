"""A job's drafts and its record (v0.36.0, the thinking gear). JARVIS_DESIGN_THINKS_FIRST.md.

When Jarvis thinks a job through (jarvis.tasks, on Opus) and it calls for new files, the files are written HERE
first, in <Jarvis folder>/jobs/<job>/, not in De Wet's folders. He is told what is ready; on his one yes they all go
in together through the same rules as the files ability (his four folders only, text kinds only, never overwrite,
undo). Nothing reaches his folders before that yes, and a job he never answers leaves them untouched.

Also here: briefs. One short page per area of his life in <Jarvis folder>/briefs/, read by the thinking gear before
it does anything. `learn` adds a dated lesson to an area's page (his decision of 29 Nov: lessons about how to do his
work are saved without asking; facts about him still need his yes and go to memory). `refresh_map` rewrites the map
of his Class Content folder from a walk of it. Briefs and jobs hold his data: they live beside Jarvis's memory and
never go in git."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from jarvis.reach import files

MAX_DRAFTS, BRIEF_CHARS, LESSON_CHARS = 30, 9000, 300


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:48] or "general"


def folder(root: Path, job: str) -> Path:
    return Path(root) / "jobs" / _slug(job)


def _manifest(root: Path, job: str) -> dict:
    try:
        return json.loads((folder(root, job) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"job": job, "drafts": []}


def _save(root: Path, job: str, data: dict) -> None:
    here = folder(root, job)
    here.mkdir(parents=True, exist_ok=True)
    (here / "manifest.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


def stage(root: Path, job: str, args: dict, table: dict[str, Path] | None = None) -> str:
    """Hold one new file for this job. Checked now against his folder, so a clash is found while planning, not at
    the end: raises files.Refused with words when it exists, has a twin, or is not a kind Jarvis writes."""
    if not job:
        raise files.Refused("Drafts belong to a job. This only works inside a task.")
    table = table if table is not None else files.places()
    place, path, content = str(args.get("place") or ""), str(args.get("path") or ""), str(args.get("content") or "")
    made = files.plan({"action": "create", "place": place, "path": path, "content": content}, table)
    dst: Path = made["dst"]
    twins = [p.name for p in dst.parent.iterdir() if p.stem.lower() == dst.stem.lower()] if dst.parent.is_dir() else []
    if twins:
        raise files.Refused(f"{files.label(table, dst.parent)} already has {', '.join(twins)}. Use that one, or say why a "
                            "second is needed and give it a clearly different name.")
    data = _manifest(root, job)
    drafts = [d for d in data["drafts"] if not d.get("applied")]
    if any(d["place"] == place and d["path"].lower() == path.lower() for d in drafts):
        raise files.Refused(f"{path} is already drafted in this job. One draft per file.")
    if len(drafts) >= MAX_DRAFTS:
        raise files.Refused("That is a lot of files for one job. Finish with these and tell him what is left.")
    name = f"{len(data['drafts']) + 1:02d}{dst.suffix.lower()}"
    out = folder(root, job) / "out"
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text(content, encoding="utf-8")
    data["drafts"].append({"place": place, "path": path, "file": name, "chars": len(content), "applied": False})
    _save(root, job, data)
    return f"Drafted {files.label(table, dst)} ({len(content)} characters). It goes into his folder when he says yes."


def staged(root: Path, job: str) -> list[dict]:
    return [d for d in _manifest(root, job)["drafts"] if not d.get("applied")]


def latest(root: Path) -> str | None:
    """The newest job that still has drafts waiting for his yes."""
    base = Path(root) / "jobs"
    try:
        found = sorted((p for p in base.iterdir() if (p / "manifest.json").is_file()),
                       key=lambda p: (p / "manifest.json").stat().st_mtime, reverse=True)
    except OSError:
        return None
    return next((p.name for p in found if staged(root, p.name)), None)


def describe(root: Path, job: str, table: dict[str, Path] | None = None) -> list[str]:
    table = table if table is not None else files.places()
    out = []
    for d in staged(root, job):
        try:
            out.append(files.label(table, files.spot(table, d["place"], d["path"])))
        except files.Refused:
            out.append(d["path"])
    return out


def apply(root: Path, job: str, table: dict[str, Path] | None = None, log: Path | None = None) -> dict:
    """His yes: every waiting draft goes into place. → {"made": [labels], "failed": [(label, why)]}. A file that
    appeared there in the meantime is never overwritten: it is reported and its draft stays."""
    table = table if table is not None else files.places()
    data = _manifest(root, job)
    made, failed = [], []
    for d in data["drafts"]:
        if d.get("applied"):
            continue
        try:
            dst = files.spot(table, d["place"], d["path"])
            content = (folder(root, job) / "out" / d["file"]).read_text(encoding="utf-8")
            dst.parent.mkdir(parents=True, exist_ok=True)   # a new subfolder for the hand-in is part of the yes
            answer = files.run({"action": "create", "place": d["place"], "path": d["path"], "content": content},
                               table=table, log=log or files.undo_log(root))
        except (files.Refused, OSError) as exc:
            failed.append((d["path"], str(exc)[:160]))
            continue
        if answer.get("ok"):
            d["applied"] = True
            made.append(files.label(table, dst))
        else:
            failed.append((d["path"], str(answer.get("why") or "it wouldn't go in")[:160]))
    _save(root, job, data)
    from jarvis.reach.ls import forget  # noqa: PLC0415

    forget()   # the folder changed: the next look reads it afresh
    return {"made": made, "failed": failed}


def record(root: Path, task: Any) -> None:
    """What the job was and how it went, for the review that makes the next one better. No conversation text."""
    here = folder(root, task.id)
    here.mkdir(parents=True, exist_ok=True)
    (here / "job.json").write_text(json.dumps({
        "id": task.id, "kind": task.kind, "goal": task.goal, "state": task.state, "why": task.why,
        "started": task.started, "ended": task.ended, "cost_usd": round(task.cost_usd, 4), "steps": list(task.steps)[-80:],
        "result": task.result[:4000], "drafts": [d["path"] for d in _manifest(root, task.id)["drafts"]]}, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------- briefs
def briefs_folder(root: Path) -> Path:
    return Path(root) / "briefs"


def learn(root: Path, area: str, lesson: str, now: float | None = None) -> str:
    lesson = " ".join(str(lesson).split())[:LESSON_CHARS]
    if len(lesson) < 8:
        raise files.Refused("Say the lesson in a full sentence: what to do next time.")
    page = briefs_folder(root) / f"{_slug(area)}.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    old = page.read_text(encoding="utf-8") if page.is_file() else f"# {area.strip() or 'General'}\n\nLessons from De Wet's corrections (newest last):\n"
    if lesson.lower() in old.lower():
        return f"Already noted for {area}."
    page.write_text(old.rstrip("\n") + f"\n- {time.strftime('%Y-%m-%d', time.localtime(now))}: {lesson}\n", encoding="utf-8")
    return f"Noted for {area}: {lesson}"


def refresh_map(root: Path, cc: Any) -> None:
    """The map of his Class Content folder, rewritten from what is really there (names and counts only)."""
    if cc is None:
        return
    from jarvis.reach import workfiles  # noqa: PLC0415

    lines = ["# Class Content: where things are", "",
             "Written by Jarvis from a walk of the folder; refreshed before every job. Names and counts only.", ""]
    for c in cc.courses():
        base = workfiles.course_folder(cc, str(c["course"]))
        if base is None:
            continue
        lines.append(f"## {base.name}")
        try:
            sections = sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
        except OSError:
            continue
        for sec in sections:
            try:
                kids = sorted(k.name for k in sec.iterdir() if not k.name.startswith(("_", ".")))
            except OSError:
                kids = []
            shown = "; ".join(kids[:6]) + (f"; and {len(kids) - 6} more" if len(kids) > 6 else "")
            lines.append(f"- {sec.name}/ ({len(kids)}): {shown}" if kids else f"- {sec.name}/ (empty)")
        lines.append("")
    page = briefs_folder(root) / "class-content-map.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("\n".join(lines), encoding="utf-8")


def skill_index(root: Path) -> str:
    """His Claude study skills, kept as reference pages in briefs/skills/<name>/SKILL.md (v0.36.1; his yes of
    29 Nov). One line each, from the page's own description, so the thinking gear knows which one to read."""
    try:
        pages = sorted((briefs_folder(root) / "skills").glob("*/SKILL.md"))
    except OSError:
        return ""
    lines = []
    for page in pages:
        try:
            head = page.read_text(encoding="utf-8")[:3000]
        except OSError:
            continue
        m = re.search(r"^description:\s*[\"']?(.+)$", head, re.M)
        about = " ".join((m.group(1) if m else "").split()).strip("\"'")
        lines.append(f"- briefs/skills/{page.parent.name}/SKILL.md: {about[:170]}")
    return "\n".join(lines)


LESSON_LINE = re.compile(r"^- (\d{4}-\d{2}-\d{2}): (.+)$")
_lessons_seen: dict[str, tuple[tuple, str]] = {}


def lessons(root: Path, most: int = 24, chars: int = 2400) -> str:
    """What he has taught Jarvis about how to do his work, for the VOICE model (v0.51.0). Until now only the thinking
    gear read the briefs, so a lesson could never change a conversation: on 15 Dec there was one lesson on disk and
    the model he talks to had never seen one. Newest first, capped, read again only when a brief changes (the text
    sits in the cached part of the prompt). Never raises."""
    try:
        pages = [p for p in briefs_folder(root).glob("*.md") if p.is_file() and p.name != "class-content-map.md"]
        stamp = tuple(sorted((p.name, p.stat().st_mtime_ns) for p in pages))
    except OSError:
        return ""
    kept = _lessons_seen.get(str(root))
    if kept is not None and kept[0] == stamp:
        return kept[1]
    found: list[tuple[str, str, str]] = []
    for page in pages:
        try:
            for line in page.read_text(encoding="utf-8").splitlines():
                hit = LESSON_LINE.match(line.strip())
                if hit:
                    found.append((hit.group(1), page.stem.replace("-", " "), hit.group(2).strip()))
        except OSError:
            continue
    found.sort(key=lambda x: x[0], reverse=True)
    lines, used = [], 0
    for _day, area, lesson in found[:most]:
        line = f"- {area}: {lesson}"
        if used + len(line) > chars:
            break
        lines.append(line)
        used += len(line)
    text = ("What he has taught you about how he wants things done (his corrections; follow them without being asked "
            "and without mentioning them):\n" + "\n".join(lines)) if lines else ""
    _lessons_seen[str(root)] = (stamp, text)
    return text


def briefs(root: Path) -> str:
    """Every brief, for the thinking gear's first read. Lessons first (they are the corrections), the map last."""
    try:
        pages = sorted(briefs_folder(root).glob("*.md"), key=lambda p: (p.name == "class-content-map.md", p.name))
    except OSError:
        return ""
    text = "\n\n".join(p.read_text(encoding="utf-8").strip() for p in pages if p.is_file())
    return text[:BRIEF_CHARS]
