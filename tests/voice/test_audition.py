"""Voice audition (v0.31.0): the same lines on Flash and on Eleven v4 Turbo, so he can pick by ear. These tests pin
the two socket protocols as the docs give them, that a refusal on one take never stops the others, and that the
key reaches nothing but the connection."""
import asyncio
import base64
import json

from jarvis.voice import audition
from jarvis.voice.audition import LINES, TAKES

KEY = "sk_test_never_printed"
PCM = bytes(4800)   # 0.1 s


class Keyed:
    async def call(self, fn):
        return await fn(KEY)


class Socket:
    def __init__(self, url, answers):
        self.url, self.sent, self.answers = url, [], list(answers)

    async def send(self, text): self.sent.append(json.loads(text))

    async def recv(self):
        if not self.answers:
            raise ConnectionError("closed")
        return json.dumps(self.answers.pop(0))

    async def close(self): pass


def world(refuse_turbo=False):
    sockets, headers = [], []

    async def connect(url, hdrs):
        headers.append(dict(hdrs))
        audio = {"audio": base64.b64encode(PCM).decode()}
        if "text-to-dialogue" in url:
            if refuse_turbo:
                answers = [{"error": "model eleven_v4_turbo is not available for this voice"}]
            else:
                answers = [audio, {**audio, "is_final": False}, {"is_final": True}]
        else:
            answers = [audio, {"isFinal": True}]
        sockets.append(Socket(url, answers))
        return sockets[-1]

    return connect, sockets, headers


def test_each_model_is_spoken_to_in_its_own_protocol():
    connect, sockets, headers = world()
    clips = [asyncio.run(audition.render(Keyed(), "voice123", 1, take, connect=connect)) for take, _ in TAKES]
    a, b, c, d = sockets
    assert "/v1/text-to-speech/voice123/stream-input?model_id=eleven_flash_v2_5&output_format=pcm_24000" in a.url
    assert a.sent[0] == {"text": " ", "voice_settings": audition.NOW} and a.sent[1] == {"text": LINES[1][0] + " ", "flush": True}
    assert a.sent[2] == {"text": ""} and b.sent[0]["voice_settings"]["stability"] == 0.25
    assert "/v1/text-to-dialogue/stream-input?model_id=eleven_v4_turbo&output_format=pcm_24000" in c.url
    assert c.sent == [{"voices": ["voice123"]},
                      {"inputs": [{"text": LINES[1][0] + " ", "voice_id": "voice123", "new_turn": True}]},
                      {"close_socket": True}]
    assert d.sent[1]["inputs"][0]["text"].startswith("[dry, faintly amused]")      # only D carries directions
    assert all(h == {"xi-api-key": KEY} for h in headers)
    assert [len(x.audio) for x in clips] == [4800, 4800, 9600, 9600] and all(not x.error and x.first_ms >= 0 for x in clips)


def test_a_refused_model_is_reported_and_the_rest_still_play(tmp_path):
    connect, _, _ = world(refuse_turbo=True)
    played, said = [], []
    answers = iter(["r"] + [""] * len(LINES) + ["A"])
    code = asyncio.run(audition.run(tmp_path, ask=lambda _: next(answers), speak=played.append, connect=connect,
                                    keyed=Keyed(), voice_id="voice123", out=said.append, reports=tmp_path / "reports"))
    text = (tmp_path / "reports" / "voice-audition.txt").read_text()
    assert code == 0 and len(played) == 2 * len(LINES) + 2                          # A and B of every line, line 1 twice
    assert "A  today's voice" in text and f"{len(LINES)}/{len(LINES)} played" in text and f"0/{len(LINES)} played" in text
    assert "not available for this voice" in text and "His pick: A" in text
    assert KEY not in text and KEY not in "\n".join(said)                           # the key goes nowhere but the socket
    assert sorted(p.name for p in (tmp_path / "audition").iterdir())[:2] == ["line1-A.wav", "line1-B.wav"]


def test_no_voice_id_says_what_to_do(tmp_path):
    said = []
    assert asyncio.run(audition.run(tmp_path, voice_id="", keyed=Keyed(), out=said.append)) == 1
    assert "Controls > Keys > Voice" in said[0]


def test_the_lines_are_jarvis_and_the_directions_are_a_butlers():
    assert len(LINES) == 5 and all(plain.count("[") == 0 and directed.count("[") >= 1 for plain, directed in LINES)
    import re

    for plain, directed in LINES:
        assert re.sub(r"\[[^\]]*\]\s*", "", directed).replace(" - ", ", ").split()[:3] == plain.replace(" - ", ", ").split()[:3]
        assert not re.search(r"shout|scream|cry|sob|laugh", directed, re.I)


def test_the_pace_round_steps_from_his_pick_to_the_brisk_one_and_reports_the_seconds(tmp_path):
    connect, sockets, _ = world()
    said = []
    answers = iter([""] * len(LINES) + ["H"])
    code = asyncio.run(audition.run(tmp_path, ask=lambda _: next(answers), speak=lambda a: None, connect=connect, keyed=Keyed(),
                                    voice_id="voice123", out=said.append, reports=tmp_path / "reports", takes=audition.PACE_TAKES))
    f, h, i, g = sockets[:4]
    assert code == 0 and all("text-to-dialogue" in s.url for s in sockets)
    assert all(s.sent[0] == {"voices": ["voice123"], "voice_settings": {"stability": 0.75}} for s in (f, h, i, g))   # no speed: v4 has none
    starts = [s.sent[1]["inputs"][0]["text"][:26] for s in (f, h, i, g)]
    assert starts[0].startswith("Good evening") and starts[1].startswith("[a touch brisk] Good") and starts[2].startswith("[brisk] Good")
    assert starts[3].startswith("[brisk, matter-of-fact] ")
    text = (tmp_path / "reports" / "voice-audition-pace.txt").read_text()
    assert "H  a touch brisk" in text and "s of speech" in text and "His pick: H" in text
