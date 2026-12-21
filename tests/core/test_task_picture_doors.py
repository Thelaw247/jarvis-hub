"""v0.47.0: the doors a research picture goes through. The core gives it to paired hubs only and only by exact key;
the hub passes it on as a JPEG and nothing else."""
from __future__ import annotations

import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis.core.app import create_app
from jarvis.core.config import Config
from jarvis.core.sessions import HubSessions
from jarvis.tasks import pictures
from jarvis_hub import live

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
KEY = "task-131246-1-0.jpg"


@pytest.fixture
def config(tmp_path):
    return Config.from_env({}, root=tmp_path / "Jarvis", extra_hosts=("testserver",), keystore="memory", hub_feed=False)


def test_the_core_gives_a_picture_to_a_paired_hub_by_exact_key_only(config):
    pictures.folder(config.root).mkdir(parents=True)
    (pictures.folder(config.root) / KEY).write_bytes(JPEG)
    (config.root / "cache" / "secret.jpg").write_bytes(b"not for anyone")
    app = create_app(config, log_to_stderr=False)
    token = HubSessions(config.data_dir / "hub_sessions.json").pair("test-hub")
    with TestClient(app) as c:
        assert c.get(f"/api/task-picture/{KEY}").status_code == 401             # not paired: nothing
        head = {"X-Jarvis-Session": token}
        got = c.get(f"/api/task-picture/{KEY}", headers=head)
        assert got.status_code == 200 and got.content == JPEG
        assert got.headers["content-type"] == "image/jpeg" and got.headers["x-content-type-options"] == "nosniff"
        for bad in ("task-131246-1-1.jpg", "secret.jpg", "..%2Fsecret.jpg", "task-131246-1-0.jpg.part", "task-1-0.jpg"):
            assert c.get(f"/api/task-picture/{bad}", headers=head).status_code == 404, bad
    logging.getLogger().handlers.clear()


def test_the_hub_passes_on_a_jpeg_and_nothing_else():
    asked = []

    def core(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, request.headers.get("x-jarvis-session")))
        if request.url.path.endswith("-0.jpg"):
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        if request.url.path.endswith("-1.jpg"):
            return httpx.Response(200, content=b"<html><script>1</script></html>", headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    app = FastAPI()
    app.include_router(live.build_router(("http://core.test", "tok"), transport=httpx.MockTransport(core)))
    with TestClient(app) as c:
        got = c.get(f"/api/task-picture/{KEY}")
        assert got.status_code == 200 and got.content == JPEG and got.headers["content-type"] == "image/jpeg"
        assert asked == [(f"/api/task-picture/{KEY}", "tok")]
        assert c.get("/api/task-picture/task-131246-1-1.jpg").status_code == 404   # the core "sent" a page: dropped
        assert c.get("/api/task-picture/task-131246-1-2.jpg").status_code == 404
        before = len(asked)
        assert c.get("/api/task-picture/anything-else.jpg").status_code == 404
        assert len(asked) == before                                               # a key that is not ours is never asked for
