"""v0.28.1: Canvas with his own access key. The browser sign-in never lasted (Chrome keeps no session cookies once
the window closes), so a saved key is used first: no browser, nothing to lose."""
import asyncio

import httpx
import pytest

from jarvis.canvas import CanvasClient, CanvasError, SignInNeeded, key_fetch
from jarvis.canvas.client import Response
from jarvis.secrets.providers import Canvas, default_providers


def canvas(seen, status=200):
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("authorization")))
        if request.url.path == "/files/9/download":
            return httpx.Response(302, headers={"location": "https://files.example-cdn.com/9?sig=abc"})
        if request.url.host == "files.example-cdn.com":
            return httpx.Response(200, content=b"%PDF")
        return httpx.Response(status, json=[{"id": 1, "course_code": "XX 101", "name": "Things"}])
    return httpx.MockTransport(answer)


def test_with_a_key_canvas_is_asked_directly_and_the_browser_is_never_started():
    seen, browser = [], []

    async def browser_fetch(url):
        browser.append(url)
        return Response(200, {}, b"[]", url)

    client = CanvasClient(key_fetch(lambda: "tok-123", browser_fetch, transport=canvas(seen)))
    rows = asyncio.run(client.get_json("/api/v1/courses"))
    assert rows[0]["course_code"] == "XX 101" and browser == []
    assert seen[0][0].startswith("https://canvas.usask.ca/api/v1/courses") and seen[0][1] == "Bearer tok-123"


def test_the_key_only_ever_goes_to_canvas_itself():
    seen = []
    fetch = key_fetch(lambda: "tok-123", None, transport=canvas(seen))
    got = asyncio.run(fetch("https://canvas.usask.ca/files/9/download"))
    assert got.body == b"%PDF" and [auth for _, auth in seen] == ["Bearer tok-123", None]   # the file host never sees it
    asyncio.run(fetch("http://canvas.usask.ca/api/v1/courses"))
    assert seen[-1][1] is None                                                              # nor an unencrypted address


def test_no_key_means_the_browser_way_and_a_dead_key_says_so_plainly():
    used = []

    async def browser_fetch(url):
        used.append(url)
        return Response(401, {}, b"", url)

    with pytest.raises(SignInNeeded):
        asyncio.run(CanvasClient(key_fetch(lambda: None, browser_fetch)).get("/api/v1/courses"))
    assert len(used) == 2   # v0.29.1: a 401 that doesn't say why is checked once against "who am I" before asking him to sign in
    with pytest.raises(CanvasError, match="refused the Canvas key saved in Controls, Keys") as err:
        asyncio.run(CanvasClient(key_fetch(lambda: "old", browser_fetch, transport=canvas([], status=401))).get("/api/v1/courses"))
    assert not isinstance(err.value, SignInNeeded) and len(used) == 2


def test_the_keys_page_has_a_canvas_row_that_checks_the_key_against_canvas():
    row = next(p for p in default_providers() if p.id == "canvas")
    assert isinstance(row, Canvas) and not row.default and row.checkable   # optional: USask allows no tokens
    asked = []

    class Http:
        async def get(self, url, **kw):
            asked.append((url, kw["headers"]["Authorization"]))
            return httpx.Response(200 if kw["headers"]["Authorization"].endswith("good") else 401)

    ok = asyncio.run(Canvas("canvas", "Canvas (USask)", "Canvas key", http=Http)._check("good", None))
    bad = asyncio.run(Canvas("canvas", "Canvas (USask)", "Canvas key", http=Http)._check("nope", None))
    assert ok.ok is True and bad.ok is False and asked[0] == ("https://canvas.usask.ca/api/v1/users/self", "Bearer good")
