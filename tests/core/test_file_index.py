"""v0.39.0: the index of his files. Every name in his four places, in memory, current as files change, and shown in
the life map under Computer. (29 Nov: "he should have an index maintained of all the files in the folders he has
access to that updates in real time, so he knows where everything is and where to find it".)"""
import asyncio
import os
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from jarvis.reach import index, ls
from jarvis.tools.where_is import handler as where_is


def world(tmp_path):
    """A made-up laptop: Class Content lies on the Desktop, as his does."""
    places = {"desktop": tmp_path / "Desktop", "documents": tmp_path / "Documents", "downloads": tmp_path / "Downloads",
              "class_content": tmp_path / "Desktop" / "Class Content"}
    for part in ("Desktop/Class Content/NUM 133 - Numbers I/Tests & Exams/Practice Problem Sets/PPS8 - RLO8 Applications of Derivatives I (L17-L19).pdf",
                 "Desktop/Class Content/NUM 133 - Numbers I/_tools/render.py",
                 "Desktop/notes for mum.txt",
                 "Documents/Resumes/Resume 2026.docx",
                 "Documents/code/node_modules/left-pad/index.js",
                 "Documents/code/.git/config",
                 "Downloads/PPS8 - RLO8 Applications of Derivatives I (L17-L19).pdf",
                 "Downloads/setup.exe",
                 "Downloads/Lab 3 report draft.docx"):
        f = tmp_path / part
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 2048)
    ls.forget()
    return places


def wait_for(check, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_it_knows_where_everything_is_without_touching_the_disk(tmp_path, monkeypatch):
    idx = index.Index(world(tmp_path), watch=False)
    assert idx.walk() >= 8
    real, calls = os.scandir, []
    monkeypatch.setattr(os, "scandir", lambda p: calls.append(str(p)) or real(p))
    hits = idx.find("pps 8")                                   # his short code finds "PPS8 - RLO8 ..."
    assert [h.place for h in hits] == ["class_content", "downloads"] or [h.place for h in hits] == ["downloads", "class_content"]
    assert idx.label(hits[0]).split(" > ")[0] in ("Class Content", "Downloads")
    assert [idx.label(h) for h in idx.find("resume")] == ["Documents > Resumes", "Documents > Resumes > Resume 2026.docx"] \
        or [h.name for h in idx.find("resume")][0].startswith("Resume")
    assert idx.find("lab 3 report", place="downloads")[0].name == "Lab 3 report draft.docx"
    assert idx.find("left-pad") == [] and idx.find("render") == [] and idx.find("config") == []   # program files are left out
    assert idx.find("zzz") == [] and calls == []
    stats = idx.stats()
    assert stats["class_content"]["files"] == 1 and stats["downloads"]["files"] == 3
    assert stats["desktop"]["files"] == 1                      # Class Content is counted as itself, not again in Desktop


def test_it_follows_changes_as_they_happen(tmp_path):
    pytest.importorskip("watchfiles")
    places = world(tmp_path)
    idx = index.Index(places)
    idx.start()
    try:
        assert wait_for(lambda: idx.walked and idx.live)
        time.sleep(0.5)                                        # the watcher is listening
        new = places["downloads"] / "Assignment 4 rubric.pdf"
        new.write_bytes(b"x")
        assert wait_for(lambda: [h.name for h in idx.find("rubric")] == ["Assignment 4 rubric.pdf"]), "a new file"
        new.rename(places["documents"] / "A4 marking guide.pdf")
        assert wait_for(lambda: not idx.find("rubric") and idx.find("marking guide")), "a move and a rename"
        folder = places["downloads"] / "Unzipped" / "inner"
        folder.mkdir(parents=True)
        (folder / "circuit diagram.png").write_bytes(b"x")
        assert wait_for(lambda: [idx.label(h) for h in idx.find("circuit diagram")] == ["Downloads > Unzipped > inner > circuit diagram.png"]), "a new folder, all the way down"
        (places["documents"] / "A4 marking guide.pdf").unlink()
        assert wait_for(lambda: not idx.find("marking guide")), "a deletion"
        assert idx.changes >= 3
    finally:
        idx.stop()


def test_jarvis_asks_it_and_opens_only_what_is_safe(tmp_path, monkeypatch):
    places = world(tmp_path)
    index.use(index.Index(places, watch=False))
    opened = []
    monkeypatch.setattr(where_is, "OPEN", opened.append)
    monkeypatch.setattr(where_is, "in_front", lambda opener, desk, **kw: opener)
    ctx = SimpleNamespace(here=True, desktop=None, opened=None)
    try:
        out = asyncio.run(where_is.run({"what": "pps8"}, ctx)).content
        assert "Class Content > NUM 133 - Numbers I > Tests & Exams > Practice Problem Sets > PPS8" in out
        assert "Downloads > PPS8" in out and "same file in two places" in out and opened == []
        out = asyncio.run(where_is.run({"what": "pps8", "open": True}, ctx)).content
        assert "Opened on his laptop" in out and len(opened) == 1           # the same file twice is one clear match
        out = asyncio.run(where_is.run({"what": "resume 2026", "open": True}, ctx)).content
        assert "Opened on his laptop: Resume 2026.docx" in out
        out = asyncio.run(where_is.run({"what": "setup", "open": True}, ctx)).content
        assert "Downloads > setup.exe" in out and "never opened" in out and len(opened) == 2   # found, never run
        out = asyncio.run(where_is.run({"what": "quantum notes"}, ctx)).content
        assert "Nothing named like" in out and "Canvas" in out
        away = asyncio.run(where_is.run({"what": "resume 2026", "open": True}, SimpleNamespace(here=False))).content
        assert "isn't at the laptop" in away
        assert "Downloads > PPS8" in index.elsewhere("pps 8") and "where_is" in index.elsewhere("pps 8")
    finally:
        index.use(None)
    assert index.elsewhere("pps 8") == ""


def test_the_life_map_gets_computer_with_a_branch_per_place(tmp_path):
    idx = index.Index(world(tmp_path), watch=False)
    idx.walk()
    out = index.branches(idx, set(), "you", [], datetime.now())
    ids = [b["id"] for b, _ in out]
    assert ids[0] == "computer" and set(ids[1:]) == {"computer-class-content", "computer-desktop", "computer-documents", "computer-downloads"}
    top, card = out[0]
    assert top["parent"] == "you" and "files indexed" in top["summary"] and len(card["key_facts"]) == 4
    dl = next(c for b, c in out if b["id"] == "computer-downloads")
    assert "3 files" in dl["rollup"] and "today" in dl["rollup"] and len(dl["files"]) == 3
    said = index.facts(idx, [], datetime.now())
    assert {f["id"] for f in said} >= set(card["key_facts"]) | set(dl["key_facts"])      # every id on a card is a real fact
    assert any(f["branch_id"] == "computer" and f["statement"].startswith("Downloads: 3 files") for f in said)
    # ... and all of it is in the shapes the hub accepts
    import json
    from pathlib import Path

    import jsonschema
    from referencing import Registry, Resource

    folder = Path(__file__).resolve().parents[2] / "contracts"
    docs = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.schema.json")}
    registry = Registry().with_resources([(d.get("$id") or n, Resource.from_contents(d)) for n, d in docs.items()]
                                         + [(n, Resource.from_contents(d)) for n, d in docs.items()])
    for b, c in out:
        jsonschema.Draft202012Validator(docs["branch.schema.json"], registry=registry).validate(b)
        jsonschema.Draft202012Validator(docs["branch_card.schema.json"], registry=registry).validate(c)
    for f in said:
        jsonschema.Draft202012Validator(docs["fact.schema.json"], registry=registry).validate(f)
    # his own branch with a name like it is used instead of a second one ("or the closest matching one")
    mine = [{"id": "my-laptop", "name": "My laptop", "parent": "you", "status": "active"}]
    out = index.branches(idx, {"my-laptop"}, "you", mine, datetime.now())
    assert all(b["id"] != "computer" for b, _ in out) and {b["parent"] for b, _ in out} == {"my-laptop"}


def test_before_the_first_walk_it_says_so_instead_of_saying_no(tmp_path, monkeypatch):
    idx = index.Index(world(tmp_path), watch=False)
    idx._threads = [object()]                                  # as when the core has started it and it is still reading
    index.use(idx)
    try:
        out = asyncio.run(where_is.run({"what": "resume"}, SimpleNamespace(here=False))).content
        assert "Nothing named like" in out and "still being read" in out
    finally:
        index.use(None)
