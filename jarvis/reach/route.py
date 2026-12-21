"""A route between two places, for the route window (v0.49.0, his ask of 13 Dec after Huw's Rose: the map and route
tile when she plans an outing).

Three small public lookups, each a plain GET with nothing of his attached but the two place names he said:
- where each place is: OpenStreetMap's Nominatim (one request per place, results near Saskatoon first);
- the way between them: the FOSSGIS routing server (car, bicycle or on foot).
What comes back is reduced to what the window draws: the two names, the distance, the time, and the line of the
route as up to 160 points inside a 1000 x 1000 box (north up, true proportions). No map pictures are loaded, so the
hub contacts nobody. A link opens the same directions in his own browser when he wants the real map.
"""
from __future__ import annotations

import math
from typing import Any
from urllib.parse import urlencode

SEARCH = "https://nominatim.openstreetmap.org/search"
ROUTER = "https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{a};{b}"
PROFILES = {"drive": "car", "bike": "bike", "walk": "foot"}
GOOGLE_MODE = {"drive": "driving", "bike": "bicycling", "walk": "walking"}
NEAR = "-108.4,53.2,-105.0,51.2"      # a box around Saskatoon: results inside it come first (they are not required)
AGENT = "Jarvis personal assistant (one user; github.com/Thelaw247/Jarvis)"
TIMEOUT_S, POINTS, BOX = 8.0, 160, 1000


class NoRoute(Exception):
    """Said to him as it is."""


def thin(line: list[list[float]], most: int = POINTS) -> list[list[float]]:
    """At most `most` points, evenly taken, always with the first and the last."""
    if len(line) <= most:
        return line
    step = (len(line) - 1) / (most - 1)
    return [line[round(i * step)] for i in range(most)]


def boxed(line: list[list[float]], box: int = BOX) -> list[list[int]]:
    """[lon, lat] points as whole numbers inside a box, north up, x squeezed by the latitude so a kilometre east
    is as long as a kilometre north, the longer side filling the box and the route centred in it."""
    if not line:
        return []
    k = math.cos(math.radians(sum(p[1] for p in line) / len(line)))
    xs, ys = [p[0] * k for p in line], [p[1] for p in line]
    w, h = (max(xs) - min(xs)) or 1e-9, (max(ys) - min(ys)) or 1e-9
    scale = box / max(w, h)
    ox, oy = (box - w * scale) / 2, (box - h * scale) / 2
    return [[round(ox + (x - min(xs)) * scale), round(oy + (max(ys) - y) * scale)] for x, y in zip(xs, ys, strict=True)]


def link(a: tuple[float, float], b: tuple[float, float], mode: str) -> str:
    """The same directions in Google Maps, for his own browser. (lat, lon) pairs."""
    return "https://www.google.com/maps/dir/?" + urlencode({"api": 1, "origin": f"{a[0]:.5f},{a[1]:.5f}",
                                                           "destination": f"{b[0]:.5f},{b[1]:.5f}",
                                                           "travelmode": GOOGLE_MODE.get(mode, "driving")})


async def _place(client: Any, name: str) -> dict:
    reply = await client.get(SEARCH, params={"q": name, "format": "jsonv2", "limit": 1, "viewbox": NEAR, "bounded": 0,
                                             "accept-language": "en"})
    found = reply.json() if reply.status_code == 200 else []
    if not found:
        raise NoRoute(f"I couldn't find a place called {name!r}. A fuller name or the town helps.")
    top = found[0]
    short = ", ".join(str(top.get("display_name", name)).split(", ")[:2])
    return {"name": short[:80] or name[:80], "lat": float(top["lat"]), "lon": float(top["lon"])}


async def find(start: str, end: str, mode: str = "drive", client: Any = None) -> dict:
    """contracts/route.schema.json for the way from `start` to `end`. Raises NoRoute with words for him."""
    mode = mode if mode in PROFILES else "drive"
    own = client is None
    if own:
        import httpx  # noqa: PLC0415

        client = httpx.AsyncClient(timeout=TIMEOUT_S, headers={"User-Agent": AGENT})
    try:
        a = await _place(client, start)
        b = await _place(client, end)
        url = ROUTER.format(profile=PROFILES[mode], a=f"{a['lon']:.6f},{a['lat']:.6f}", b=f"{b['lon']:.6f},{b['lat']:.6f}")
        reply = await client.get(url, params={"overview": "simplified", "geometries": "geojson", "steps": "false"})
        data = reply.json() if reply.status_code == 200 else {}
        routes = data.get("routes") or []
        if data.get("code") != "Ok" or not routes:
            raise NoRoute(f"I found both places, but no way between them {('by ' + mode) if mode != 'drive' else 'by road'}.")
        best = routes[0]
        line = [[float(x), float(y)] for x, y in best["geometry"]["coordinates"]]
        return {"from": {"name": a["name"]}, "to": {"name": b["name"]}, "mode": mode,
                "km": round(float(best["distance"]) / 1000, 1), "minutes": max(1, round(float(best["duration"]) / 60)),
                "line": boxed(thin(line)), "link": link((a["lat"], a["lon"]), (b["lat"], b["lon"]), mode)}
    except NoRoute:
        raise
    except Exception as e:  # noqa: BLE001 - the network, or an answer in a shape we don't know
        raise NoRoute("The map service isn't answering right now.") from e
    finally:
        if own:
            await client.aclose()
