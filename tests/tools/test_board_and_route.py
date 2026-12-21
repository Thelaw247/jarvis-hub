"""v0.49.0: the research tile wall's data (board_of) and the route tool. Both read text or answers that come from
outside, so both are checked for what they refuse as much as for what they give."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from jarvis.reach import route
from jarvis.tasks import runner
from jarvis.tools import ToolContext
from jarvis.tools.base import ToolError
from jarvis.tools.show_route import handler

REPO = Path(__file__).resolve().parents[2]
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (REPO / "contracts").glob("*.schema.json")}
REGISTRY = Registry().with_resources((n, Resource.from_contents(d)) for n, d in SCHEMAS.items())


def valid(name: str, value) -> list:
    return [e.message for e in Draft202012Validator(SCHEMAS[f"{name}.schema.json"], registry=REGISTRY).iter_errors(value)]


ANSWER = """Get the Cultivator.

Sources:
- [A review](https://r.example/x)

```board
{"headline": {"value": "C$420", "label": "The pick: **Burton Cultivator**"},
 "charts": [{"title": "Price by board", "unit": "CAD", "bars": [{"label": "Cultivator", "value": 420}, {"label": "Agenda", "value": 450.004},
            {"label": "<img src=x onerror=alert(1)>", "value": 1}, {"label": "Bad", "value": "lots"}, {"label": "Neg", "value": -3}]},
            {"title": "One bar is not a chart", "bars": [{"label": "Only", "value": 1}]}],
 "cards": [{"title": "Why it wins", "text": "Soft and forgiving. [More](https://x.example)"}, {"title": "", "text": "no title"}],
 "script": "<script>alert(1)</script>"}
```"""


def test_the_board_is_read_as_data_cleaned_and_cut():
    text, board = runner.board_of(ANSWER)
    assert text.endswith("- [A review](https://r.example/x)") and "board" not in text      # the block never reaches the words
    assert board["headline"] == {"value": "C$420", "label": "The pick: Burton Cultivator"}
    assert [c["title"] for c in board["charts"]] == ["Price by board"]                       # one bar is no chart
    bars = board["charts"][0]["bars"]
    assert bars[:2] == [{"label": "Cultivator", "value": 420.0}, {"label": "Agenda", "value": 450.0}]
    assert [b["label"] for b in bars] == ["Cultivator", "Agenda", "img src=x onerror="]      # marks gone, cut to length; words, not numbers, dropped
    assert board["cards"] == [{"title": "Why it wins", "text": "Soft and forgiving. More"}]
    assert set(board) == {"headline", "charts", "cards"}                                     # nothing it didn't ask for
    task = runner.Task(id="task-131246-1", kind="research", goal="which board")
    task.board = board
    assert valid("agent_task", {**task.contract(), "files": [], "asks": []}) == []


@pytest.mark.parametrize("block", ["not json", "[1, 2]", '{"headline": {"value": "", "label": "x"}}', '{"charts": "many"}',
                                   '{"charts": [{"title": "t", "bars": [{"label": "a", "value": 1e999}, {"label": "b", "value": true}]}]}'])
def test_a_broken_board_costs_nothing(block):
    text, board = runner.board_of(f"The answer.\n\n```board\n{block}\n```")
    assert text == "The answer." and board is None
    assert runner.board_of("No board here.") == ("No board here.", None)


# ---- the route ---------------------------------------------------------------------------------------------
def web(places: dict, way: dict | None = None, status: int = 200):
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if request.url.host == "nominatim.openstreetmap.org":
            return httpx.Response(200, json=places.get(request.url.params["q"], []))
        return httpx.Response(status, json=way if way is not None else {"code": "NoRoute", "routes": []})

    return httpx.AsyncClient(transport=httpx.MockTransport(answer)), asked


PLACES = {"University of Saskatchewan, Saskatoon": [{"display_name": "University of Saskatchewan, Saskatoon, Saskatchewan, Canada", "lat": "52.1334", "lon": "-106.6314"}],
          "Wanuskewin": [{"display_name": "Wanuskewin Heritage Park, Corman Park, Saskatchewan", "lat": "52.2236", "lon": "-106.5953"}]}
WAY = {"code": "Ok", "routes": [{"distance": 17420.3, "duration": 1130.0,
                                 "geometry": {"coordinates": [[-106.6314 + i * 0.0002, 52.1334 + i * 0.0005] for i in range(400)]}}]}


def test_a_route_is_two_names_a_distance_a_time_and_a_line_in_a_box():
    client, asked = web(PLACES, WAY)
    found = asyncio.run(route.find("University of Saskatchewan, Saskatoon", "Wanuskewin", "bike", client=client))
    assert valid("route", found) == []
    assert found["from"]["name"] == "University of Saskatchewan, Saskatoon" and found["to"]["name"] == "Wanuskewin Heritage Park, Corman Park"
    assert (found["km"], found["minutes"], found["mode"]) == (17.4, 19, "bike")
    line = found["line"]
    assert len(line) == route.POINTS and line[0][1] > line[-1][1]                 # thinned; it went north, so up the box
    assert max(max(p) for p in line) <= 1000 and min(min(p) for p in line) >= 0
    assert found["link"].startswith("https://www.google.com/maps/dir/?") and "travelmode=bicycling" in found["link"]
    # what left the laptop: the two names, then the two points; three plain GETs and nothing else
    assert [r.method for r in asked] == ["GET"] * 3 and asked[2].url.host == "routing.openstreetmap.de" and "/routed-bike/" in asked[2].url.path
    assert [r.url.params["q"] for r in asked[:2]] == ["University of Saskatchewan, Saskatoon", "Wanuskewin"]


def test_a_place_or_a_way_that_cannot_be_found_is_said_plainly():
    client, _ = web(PLACES, WAY)
    with pytest.raises(route.NoRoute, match="couldn't find a place called 'Atlantis'"):
        asyncio.run(route.find("Atlantis", "Wanuskewin", client=client))
    client, _ = web(PLACES)
    with pytest.raises(route.NoRoute, match="no way between them by road"):
        asyncio.run(route.find("University of Saskatchewan, Saskatoon", "Wanuskewin", client=client))
    client, _ = web(PLACES, {"code": "Ok", "routes": [{"oops": 1}]})
    with pytest.raises(route.NoRoute, match="isn't answering"):
        asyncio.run(route.find("University of Saskatchewan, Saskatoon", "Wanuskewin", client=client))


def test_the_box_keeps_true_proportions_and_the_tool_puts_a_window_up():
    square = route.boxed([[-106.0, 52.0], [-106.0, 52.1], [-105.9, 52.1]])         # north 11 km, then east 6.8 km
    assert square[0][1] == 1000 and square[1][1] == 0 and 550 < square[2][0] - square[1][0] < 680
    assert route.thin([[i, i] for i in range(1000)], 10)[0] == [0, 0] and route.thin([[i, i] for i in range(1000)], 10)[-1] == [999, 999]
    client, _ = web(PLACES, WAY)
    ctx = ToolContext(root=Path("."), extra={"http": client})
    result = asyncio.run(handler.run({"from": "University of Saskatchewan, Saskatoon", "to": "Wanuskewin"}, ctx))
    kind, window = result.show
    assert kind == "window.push" and window["type"] == "route" and valid("window", window) == [] and valid("route", window["data"]) == []
    assert "17.4 km" in result.content and "19 min" in result.content
    with pytest.raises(ToolError, match="two places"):
        asyncio.run(handler.run({"to": "Wanuskewin"}, ctx))
    assert handler._time(135) == "2 h 15 min" and handler._time(120) == "2 h"
