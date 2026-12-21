"""Pictures for a finished research (v0.47.0, his ask of 13 Dec: "build the product photos one ... let's see that
part of it come to life").

When a research names things with links ("[Burton Cultivator](https://shop/...)"), the page behind each link usually
says which picture stands for it (the og:image line every shop puts in its page for link previews). This fetches
that picture, makes a small copy, and the task's window shows the copies with the names under them.

What this means for him, and the care taken:

- It is the first time a research makes THIS LAPTOP contact the shops it read about (the reading itself happens on
  Anthropic's side). Each shop sees one ordinary page request and one picture request, as if he had opened the link.
- A link comes out of text written from web pages, so it is treated as outside content (C41). Only https, only
  public addresses (a link that resolves to this laptop or his home network is refused, at every redirect), at most
  six links, small size and time limits, GET only, no cookies, nothing of his sent along.
- The picture is never shown as it arrived. Only real picture formats (told by their first bytes) are decoded, and
  each is saved again as a small JPEG (Pillow, else PyMuPDF), so only pixels survive. No decoder on this laptop: no pictures, and the research is unaffected.
- The copies live in <Jarvis>/cache/task-pictures (never git). The log gets counts and timings only.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import re
import socket
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

log = logging.getLogger("jarvis.tasks")

MOST = 6                       # pictures per task
PAGE_BYTES, PICTURE_BYTES = 400_000, 4_000_000
TIMEOUT_S, HOPS, WIDTH = 6.0, 3, 360
LINK = re.compile(r"\[([^\]\n]{2,80})\]\((https://[^)\s]{8,400})\)")
META = re.compile(r"<meta\b[^>]*>", re.I)
ATTR = re.compile(r"""([a-z:_-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
KEY = re.compile(r"^task-[0-9]{6}-[0-9]{1,4}-[0-9]\.jpg$")
HEADERS = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def folder(root: Path) -> Path:
    return root / "cache" / "task-pictures"


def picture_path(root: Path, key: str) -> Path | None:
    """The saved copy for a key the hub asks for, or None (also for anything that is not exactly one of our keys)."""
    if not KEY.fullmatch(key or ""):
        return None
    path = folder(root) / key
    return path if path.is_file() else None


def links(text: str, most: int = MOST) -> list[tuple[str, str]]:
    """(name, link) for the things a result names, in order, each link once. The list under "Sources:" is left out:
    those are articles, and an article's picture is not a picture of the thing."""
    body = re.split(r"(?im)^\**sources:?\**\s*$", text or "", maxsplit=1)[0]
    out, seen = [], set()
    for name, url in LINK.findall(body):
        name = re.sub(r"[*_`]", "", name).strip()
        if url in seen or not name:
            continue
        seen.add(url)
        out.append((name[:80], url))
        if len(out) >= most:
            break
    return out


def public(url: str, resolve=socket.getaddrinfo) -> bool:
    """True only for an https link to a public address: not this laptop, not his home network, not a bare number."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or not host or parts.username or parts.port not in (None, 443):
            return False
        with contextlib.suppress(ValueError):
            ipaddress.ip_address(host)
            return False                                   # a number in place of a name: never
        found = {info[4][0] for info in resolve(host, 443, type=socket.SOCK_STREAM)}
        return bool(found) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)
    except Exception:  # noqa: BLE001 - cannot be checked: not fetched
        return False


def picture_link(html: str, page: str) -> str | None:
    """The picture a page offers for link previews (og:image, else twitter:image), as a full https link."""
    found: dict[str, str] = {}
    for tag in META.findall(html or ""):
        attrs = {k.lower(): (a or b) for k, a, b in ATTR.findall(tag)}
        name = (attrs.get("property") or attrs.get("name") or "").lower()
        if name in ("og:image", "og:image:secure_url", "twitter:image", "twitter:image:src") and attrs.get("content"):
            found.setdefault(name, attrs["content"].strip())
    for name in ("og:image:secure_url", "og:image", "twitter:image", "twitter:image:src"):
        if name in found:
            link = urljoin(page, found[name].replace("&amp;", "&"))
            return link if link.startswith("https://") else None
    return None


def kind_of(data: bytes) -> str | None:
    """Which picture format the bytes really are, from their first bytes (never from what the site says they are)."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def small_copy(data: bytes) -> bytes | None:
    """Decode the picture and save it again, small, as a JPEG. Only pixels come out the other side. Only real picture
    formats are decoded at all: anything else (a page, a drawing with scripts in it, a document) is dropped unread."""
    kind = kind_of(data or b"")
    if kind is None:
        return None
    with contextlib.suppress(Exception):
        import io  # noqa: PLC0415

        from PIL import Image  # noqa: PLC0415

        Image.MAX_IMAGE_PIXELS = 40_000_000                # a picture that unpacks to something enormous is refused
        with Image.open(io.BytesIO(data), formats=[kind.upper()]) as im:
            if im.width < 40 or im.height < 40:
                return None
            im = im.convert("RGB")
            if im.width > WIDTH:
                im = im.resize((WIDTH, max(1, round(im.height * WIDTH / im.width))))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=80)
            return out.getvalue()
    if kind == "webp":
        return None                                        # the other decoder does not read this format
    with contextlib.suppress(Exception):
        import fitz  # noqa: PLC0415 - PyMuPDF, installed with Jarvis's tools

        with fitz.open(stream=data, filetype=kind) as doc:
            page = doc[0]
            if page.rect.width < 40 or page.rect.height < 40:
                return None
            zoom = min(1.0, WIDTH / page.rect.width)
            return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("jpeg")
    return None


async def _get(client: Any, url: str, limit: int, kinds: tuple[str, ...], check=public) -> tuple[bytes, str] | None:
    """One GET that follows at most three redirects, checking every address on the way. (body, final link) or None."""
    for _ in range(HOPS + 1):
        if not await asyncio.to_thread(check, url):
            return None
        async with client.stream("GET", url) as reply:
            if reply.status_code in (301, 302, 303, 307, 308) and reply.headers.get("location"):
                url = urljoin(url, reply.headers["location"])
                continue
            kind = reply.headers.get("content-type", "").split(";")[0].strip().lower()
            if reply.status_code != 200 or not kind.startswith(kinds):
                return None
            body = bytearray()
            async for chunk in reply.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    if kinds == ("text/html",):
                        break                              # the preview lines are at the top of a page
                    return None                            # a picture this large is not a preview picture
            return bytes(body[:limit]), url
    return None


async def gather(root: Path, task_id: str, text: str, *, client: Any = None, check=public,
                 shrink=small_copy) -> list[dict[str, str]]:
    """The pictures for a finished task, as the contract's `pictures` list. Never raises; [] when there are none."""
    wanted = links(text)
    if not wanted or not re.fullmatch(r"task-[0-9]{6}-[0-9]{1,4}", task_id):
        return []
    started = time.perf_counter()
    own = client is None
    if own:
        import httpx  # noqa: PLC0415

        client = httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, max_redirects=0,
                                   headers={"User-Agent": AGENT, "Accept-Language": "en-CA,en;q=0.8"})

    async def one(n: int, name: str, url: str) -> dict[str, str] | None:
        with contextlib.suppress(Exception):
            page = await _get(client, url, PAGE_BYTES, ("text/html",), check)
            link = picture_link(page[0].decode("utf-8", "replace"), page[1]) if page else None
            got = await _get(client, link, PICTURE_BYTES, ("image/",), check) if link else None
            small = await asyncio.to_thread(shrink, got[0]) if got else None
            if small:
                key = f"{task_id}-{n}.jpg"
                folder(root).mkdir(parents=True, exist_ok=True)
                part = folder(root) / (key + ".part")
                part.write_bytes(small)
                part.replace(folder(root) / key)
                return {"src": f"/api/task-picture/{key}", "alt": name, "href": url}
        return None

    try:
        found = await asyncio.wait_for(asyncio.gather(*(one(n, name, url) for n, (name, url) in enumerate(wanted))), 20.0)
    except Exception:  # noqa: BLE001 - too slow or no network: the research stands without pictures
        found = []
    finally:
        if own:
            with contextlib.suppress(Exception):
                await client.aclose()
    out = [p for p in found if p]
    log.info("task.pictures", extra={"count": len(out), "ms": round((time.perf_counter() - started) * 1000)})
    return out
