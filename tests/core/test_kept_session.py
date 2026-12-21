"""v0.29.0: Chrome keeps none of the Canvas sign-in once its window closes, so Jarvis keeps the session himself:
the sign-in's own cookies, encrypted on disk, put back whenever his browser starts. He never reads what is typed."""
import asyncio
from types import SimpleNamespace

from jarvis.browser.service import BrowserService
from jarvis.browser.session import KeptSession, tidy

COOKIES = [
    {"name": "canvas_session", "value": "s3cr3t", "domain": "canvas.usask.ca", "path": "/", "expires": -1, "httpOnly": True, "secure": True, "sameSite": "None"},
    {"name": "TGC", "value": "t", "domain": ".cas.usask.ca", "path": "/cas", "expires": -1, "secure": True},
    {"name": "MFATRUSTED", "value": "m", "domain": "cas.usask.ca", "path": "/", "expires": 1798000000.5},
    {"name": "sid", "value": "bank", "domain": "www.mybank.example", "path": "/", "expires": -1},
    {"name": "x", "value": "y", "domain": "notusask.ca.evil.example", "path": "/"},
]


def seal(b): return b"sealed:" + b[::-1]
def unseal(b): return b[len(b"sealed:"):][::-1] if b.startswith(b"sealed:") else None


def test_only_the_sign_ins_own_sites_are_kept_and_session_cookies_come_back_as_session_cookies():
    kept = tidy(COOKIES)
    assert [c["name"] for c in kept] == ["canvas_session", "TGC", "MFATRUSTED"]          # nothing from any other site
    assert "expires" not in kept[0] and kept[2]["expires"] == 1798000000.5 and kept[0]["httpOnly"] is True


def test_it_survives_a_restart_encrypted_and_never_in_the_clear(tmp_path):
    path = tmp_path / "browser" / "session.bin"
    first = KeptSession(path, seal=seal, unseal=unseal)
    assert first.cookies() == [] and first.keep(COOKIES) == 3
    raw = path.read_bytes()
    assert raw.startswith(b"sealed:") and b"s3cr3t" not in raw and b"canvas_session" not in raw
    again = KeptSession(path, seal=seal, unseal=unseal)                                   # the core restarted
    assert [c["name"] for c in again.cookies()] == ["canvas_session", "TGC", "MFATRUSTED"]
    again.forget()
    assert KeptSession(path, seal=seal, unseal=unseal).cookies() == [] and path.exists()
    nowhere = KeptSession(tmp_path / "x.bin", seal=lambda b: None, unseal=lambda b: None)  # no Windows protection: memory only
    assert nowhere.keep(COOKIES) == 3 and not (tmp_path / "x.bin").exists() and len(nowhere.cookies()) == 3


class Page:
    def __init__(self): self.closed, self.went = False, []
    async def goto(self, url, **kw): self.went.append(url)
    async def bring_to_front(self): pass
    def is_closed(self): return self.closed


def browser(tmp_path, page, answers):
    service = BrowserService(tmp_path, channel="chrome")
    service.kept = KeptSession(tmp_path / "browser" / "session.bin", seal=seal, unseal=unseal)
    looked, closed = [], []

    class Ctx:
        async def new_page(self): return page
        async def cookies(self): return COOKIES

    async def context(*, visible=False):
        looked.append(visible)
        return Ctx()

    async def close():
        closed.append(True)

    async def signed_in(ctx):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    service.context, service._close_unlocked = context, close   # noqa: SLF001
    return service, signed_in, looked, closed


def test_the_window_closes_by_itself_once_he_is_in_and_the_session_is_kept(tmp_path):
    page = Page()
    service, signed_in, looked, closed = browser(tmp_path, page, [False, RuntimeError("mid-redirect"), True])
    ok = asyncio.run(service.sign_in_here("https://canvas.usask.ca/", signed_in, every_s=0.0))
    assert ok is True and looked == [True] and closed == [True] and page.went == ["https://canvas.usask.ca/"]
    assert [c["name"] for c in service.kept.cookies()] == ["canvas_session", "TGC", "MFATRUSTED"]


def test_closing_the_window_or_running_out_of_time_keeps_nothing(tmp_path):
    page = Page()
    service, signed_in, _, closed = browser(tmp_path, page, [False] * 50)
    page.closed = True
    assert asyncio.run(service.sign_in_here("https://canvas.usask.ca/", signed_in, every_s=0.0)) is False
    assert service.kept.cookies() == [] and closed == [True]
    service2, signed_in2, _, _ = browser(tmp_path, Page(), [False] * 50)
    assert asyncio.run(service2.sign_in_here("https://canvas.usask.ca/", signed_in2, every_s=0.0, timeout_s=0.01)) is False


def test_the_sign_in_tool_tells_jarvis_when_it_worked(tmp_path):
    from jarvis.tools.sign_in import handler

    told, canvas = [], SimpleNamespace(needs_sign_in=True)

    class Browser:
        async def sign_in_here(self, url, signed_in, **kw): return True

    async def resume(note): told.append(note)

    async def scene():
        ctx = SimpleNamespace(browser=Browser(), canvas=canvas, resume=resume)
        said = await handler.run({"site": "canvas"}, ctx)
        await asyncio.sleep(0.05)
        return said.content

    said = asyncio.run(scene())
    assert "closes by itself" in said and canvas.needs_sign_in is False
    assert len(told) == 1 and "signed in to Canvas now and the sign-in has been kept" in told[0]
