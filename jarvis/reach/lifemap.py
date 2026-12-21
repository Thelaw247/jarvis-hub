"""His life map beyond school (v0.37.0): the areas, projects and standing things of his life as branches of the
hub's tree. JARVIS_DESIGN_LIFE_TREE.md.

29 Nov: "in the life map, map out the different things about my life". The tree showed only what memory held and
his courses. This adds a plain file he and Jarvis both shape: <Jarvis folder>/data/life.json, a list of branches in
the shape of contracts/branch.schema.json plus an optional "notes" list shown on the branch's card. It is his data:
it lives beside Jarvis's memory and never goes in git. Jarvis changes it only when he asks (the life_map ability),
and nothing is ever deleted: a branch he drops is archived."""
from __future__ import annotations

import json
import re
from pathlib import Path

KINDS = ("area", "branch", "leaf")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40]


def path(root: Path) -> Path:
    return Path(root) / "data" / "life.json"


def load(root: Path) -> list[dict]:
    try:
        rows = json.loads(path(root).read_text(encoding="utf-8")).get("branches") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("id") and r.get("name")]


def save(root: Path, rows: list[dict]) -> None:
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"branches": rows}, indent=1, ensure_ascii=False), encoding="utf-8")


def glyph(name: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name)
    return ("".join(w[0] for w in words[:2]) if len(words) > 1 else (words[0][:2] if words else "?")).upper()


def branches(root: Path, have: set[str], top: str) -> list[tuple[dict, dict | None]]:
    """For the hub: each branch (and its card) that memory and the courses don't already provide. A parent that
    doesn't exist hangs under the root, so one bad line never hides a branch."""
    rows = load(root)
    ids = {r["id"] for r in rows} | set(have) | {top}
    out: list[tuple[dict, dict | None]] = []
    for r in rows:
        if r["id"] in have:
            continue
        kids = sum(1 for k in rows if k.get("parent") == r["id"] and k.get("status") != "archived")
        kind = r.get("kind") if r.get("kind") in KINDS else ("area" if r.get("parent") in (None, top) else "leaf")
        b = {"id": r["id"], "parent": r.get("parent") if r.get("parent") in ids else top, "name": str(r["name"])[:60],
             "glyph": str(r.get("glyph") or glyph(r["name"]))[:3], "kind": "branch" if kind == "leaf" and kids else kind,
             "status": r.get("status") if r.get("status") in ("active", "proposed", "archived") else "active",
             "tier": 2 if r.get("tier") == 2 else 1}
        if r.get("summary"):
            b["summary"] = str(r["summary"])[:200]
        notes = [str(n)[:200] for n in r.get("notes") or []][:8]
        card = ({"branch_id": b["id"], "status": b["status"], "rollup": str(r.get("summary") or "")[:300],
                 "key_facts": [f"life-{b['id']}-{i}" for i in range(len(notes))]} if (notes or r.get("summary")) else None)
        out.append((b, card))
    return out


def facts(root: Path, have: set[str] | None = None) -> list[dict]:
    """A branch's notes as the hub draws them: facts on that branch, said by him (v0.39.0: the card's key_facts are
    fact ids, so the notes written there as plain text since v0.37.0 never showed)."""
    out: list[dict] = []
    for r in load(root):
        if r["id"] in (have or set()):
            continue
        for i, n in enumerate([str(n)[:200] for n in r.get("notes") or []][:8]):
            out.append({"id": f"life-{r['id']}-{i}", "branch_id": r["id"], "statement": n,
                        "source": {"kind": "you", "label": "You told Jarvis"}, "confidence": "sure",
                        "tier": 2 if r.get("tier") == 2 else 1})
    return out


def find(rows: list[dict], name: str) -> dict | None:
    want = slug(name)
    return next((r for r in rows if r["id"] == want or slug(r["name"]) == want), None)


def change(root: Path, action: str, name: str, *, under: str = "", summary: str = "", note: str = "", new_name: str = "") -> str:
    """add | note | rename | move | archive | restore. → words for Jarvis. Raises ValueError with words."""
    rows = load(root)
    name = " ".join(str(name).split())
    if not name:
        raise ValueError("Say which part of his life.")
    row = find(rows, name)
    parent = None
    if under:
        up = find(rows, under)
        parent = up["id"] if up else slug(under)   # "school" and the courses live outside this file: their ids are their slugs
    if action == "add":
        if row is not None and row.get("status") != "archived":
            raise ValueError(f"{row['name']} is already on the map. Use note, rename or move.")
        if row is None:
            row = {"id": slug(name), "name": name}
            rows.append(row)
        row.update({"parent": parent, "status": "active", **({"summary": summary} if summary else {})})
        said = f"Added {name}" + (f" under {under}" if under else "") + "."
    elif row is None:
        near = ", ".join(r["name"] for r in rows if r.get("status") != "archived")[:300]
        raise ValueError(f"{name} isn't on the map. On it now: {near or 'nothing yet'}.")
    elif action == "note":
        if not (note or summary):
            raise ValueError("Say what to note.")
        if summary:
            row["summary"] = summary
        if note:
            row["notes"] = [*(row.get("notes") or []), note][-8:]
        said = f"Noted on {row['name']}."
    elif action == "rename":
        if not new_name:
            raise ValueError("Say the new name.")
        row["name"], said = new_name, f"{name} is now {new_name}."
    elif action == "move":
        row["parent"], said = parent, f"Moved {row['name']} under {under or 'the top'}."
    elif action in ("archive", "restore"):
        row["status"] = "archived" if action == "archive" else "active"
        said = f"{row['name']} is {'put away (not deleted)' if action == 'archive' else 'back on the map'}."
    else:
        raise ValueError("Use add, note, rename, move, archive or restore.")
    save(root, rows)
    return said


def outline(root: Path) -> str:
    rows = [r for r in load(root) if r.get("status") != "archived"]
    tops = [r for r in rows if not r.get("parent") or all(r.get("parent") != x["id"] for x in rows)]
    lines = []
    for t in tops:
        kids = [k["name"] for k in rows if k.get("parent") == t["id"]]
        lines.append(f"{t['name']}" + (f": {', '.join(kids)}" if kids else ""))
    return "; ".join(lines)
