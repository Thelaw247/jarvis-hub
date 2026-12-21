"""v0.37.0: the life map holds the different parts of his life, and he reshapes it by asking. Also: folder
listings that are quick on OneDrive (look was cut off at 20 s on 29 Nov)."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from jarvis.reach import lifemap
from jarvis.reach.ls import forget, ls
from jarvis.tools.base import ToolError
from jarvis.tools.life_map import handler
from jarvis.tools.look import handler as look


def test_he_builds_the_map_by_asking_and_nothing_is_ever_deleted(tmp_path):
    drawn = []

    async def refresh(): drawn.append(True)

    ctx = SimpleNamespace(root=tmp_path, refresh=refresh)
    say = lambda **a: asyncio.run(handler.run(a, ctx)).content   # noqa: E731
    assert "nothing yet" in say(action="show")
    assert say(action="add", name="Projects", summary="Things I am building").startswith("Added Projects.")
    say(action="add", name="Side Project X", under="Projects", summary="A made-up app")
    say(action="add", name="Gym", under="Health")                                   # a parent that isn't there yet
    say(action="note", name="side project x", note="Launch planned for spring")
    assert "Projects: Side Project X" in say(action="show") and len(drawn) == 4
    with pytest.raises(ToolError, match="already on the map"):
        say(action="add", name="projects")
    with pytest.raises(ToolError, match="isn't on the map. On it now: Projects, Side Project X, Gym"):
        say(action="note", name="Taxes", note="x")
    assert "put away (not deleted)" in say(action="archive", name="Gym")
    rows = json.loads((tmp_path / "data" / "life.json").read_text())["branches"]
    assert [r["name"] for r in rows] == ["Projects", "Side Project X", "Gym"] and rows[2]["status"] == "archived"
    assert "Gym" not in say(action="show") and "back on the map" in say(action="restore", name="Gym")


def test_the_hub_draws_them_as_branches_with_cards_beside_school(tmp_path):
    lifemap.save(tmp_path, [{"id": "projects", "name": "Projects", "summary": "Things I am building"},
                            {"id": "side-project-x", "name": "Side Project X", "parent": "projects", "notes": ["Launch in spring"]},
                            {"id": "gym", "name": "Gym", "parent": "nowhere", "tier": 2},
                            {"id": "school", "name": "School"}, {"name": "no id"}])
    out = lifemap.branches(tmp_path, have={"school"}, top="you")                    # School comes from his class files
    by = {b["id"]: (b, card) for b, card in out}
    assert set(by) == {"projects", "side-project-x", "gym"}
    assert by["projects"][0] == {"id": "projects", "parent": "you", "name": "Projects", "glyph": "PR", "kind": "area", "status": "active",
                                 "tier": 1, "summary": "Things I am building"}
    assert by["side-project-x"][0]["parent"] == "projects" and by["side-project-x"][0]["glyph"] == "SP" and by["side-project-x"][0]["kind"] == "leaf"
    assert by["side-project-x"][1] == {"branch_id": "side-project-x", "status": "active", "rollup": "", "key_facts": ["life-side-project-x-0"]}
    notes = lifemap.facts(tmp_path)
    assert [(f["id"], f["branch_id"], f["statement"], f["source"]["kind"]) for f in notes] == [("life-side-project-x-0", "side-project-x", "Launch in spring", "you")]
    assert by["gym"][0]["parent"] == "you" and by["gym"][0]["tier"] == 2            # a lost parent hangs under the root
    assert lifemap.branches(tmp_path / "missing", set(), "you") == []


def test_listings_are_one_pass_cached_and_a_slow_folder_stops_early(tmp_path, monkeypatch):
    (tmp_path / "b").mkdir()
    (tmp_path / "a.txt").write_text("hello")
    (tmp_path / ".hidden").write_text("x")
    forget()
    rows = ls(tmp_path)
    assert [(r.name, r.is_dir, r.size) for r in rows] == [("b", True, 0), ("a.txt", False, 5)]
    (tmp_path / "new.txt").write_text("x")
    assert len(ls(tmp_path)) == 2                                                   # within the short cache: no second read
    forget()
    assert len(ls(tmp_path)) == 3 and ls(tmp_path / "a.txt") == () and ls(tmp_path / "nope") == ()
    for i in range(30):
        (tmp_path / "b" / f"f{i}.txt").write_text("x")
    forget()
    lines, more, late = look.tree(tmp_path, budget_s=-1.0)                          # time already up: say so, don't hang
    assert late is True and lines == []
    lines, more, late = look.tree(tmp_path)
    assert late is False and len(lines) == 33 and lines[0].startswith("b/  (30 inside)")
