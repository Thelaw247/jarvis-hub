"""v0.32.0: Jarvis can speak with Eleven v4 Turbo (his pick at the audition of 28 Nov). It lives on another socket
with another protocol: one connection per reply, a warm spare, and closing the connection as the only "stop"."""
import asyncio
import base64
import json

from jarvis.voice.config import VoiceConfig
from jarvis.voice.tts_dialogue import DialogueTTS, Speech, SwitchedPhrases

KEY = "sk_test"


class Keyed:
    async def call(self, fn):
        return await fn(KEY)


class Socket:
    def __init__(self, url):
        self.url, self.sent, self.closed = url, [], False
        self.inbox: asyncio.Queue = asyncio.Queue()

    async def send(self, text):
        msg = json.loads(text)
        self.sent.append(msg)
        if msg.get("inputs"):
            self.inbox.put_nowait({"audio": base64.b64encode(msg["inputs"][0]["text"].encode()).decode()})
        if msg.get("close_socket"):
            self.inbox.put_nowait({"is_final": True})

    async def recv(self):
        msg = await self.inbox.get()
        if msg is None:
            raise ConnectionError("closed")
        return json.dumps(msg)

    async def close(self):
        self.closed = True
        self.inbox.put_nowait(None)


def rig(fail=False):
    sockets = []

    async def connect(url, headers):
        if fail:
            raise OSError("no route")
        assert headers == {"xi-api-key": KEY}
        sockets.append(Socket(url))
        return sockets[-1]

    cfg = VoiceConfig(voice_id="voice123", tts_keepalive_s=0.04)
    return DialogueTTS(cfg, Keyed(), connect=connect), sockets


async def said(tts, ctx):
    return b"".join([c async for c in tts.audio(ctx)]).decode()


def test_one_connection_per_reply_with_a_spare_kept_warm():
    async def scene():
        tts, sockets = rig()
        await tts.start()
        assert len(sockets) == 1 and "text-to-dialogue/stream-input?model_id=eleven_v4_turbo&output_format=pcm_24000" in sockets[0].url
        assert sockets[0].sent == [{"voices": ["voice123"], "voice_settings": {"stability": 0.75}}]   # take F; v4 has no speed
        await tts.open("turn-1")                     # takes the warm one; no handshake on the turn
        await tts.send("turn-1", "Twenty to nine.")
        await tts.send("turn-1", "The lab is at ten.")
        await tts.flush("turn-1")
        heard = await said(tts, "turn-1")
        await asyncio.sleep(0.01)
        first = sockets[0]
        assert heard == "[warm] Twenty to nine. The lab is at ten. " and first.closed   # v0.57.0: never read flat
        assert first.sent[1] == {"inputs": [{"text": "[warm] Twenty to nine. ", "voice_id": "voice123", "new_turn": True}]}
        assert first.sent[2] == {"flush": True} and first.sent[3]["inputs"][0]["new_turn"] is False
        assert first.sent[-1] == {"close_socket": True}
        assert len(sockets) == 2 and not sockets[1].closed      # the next reply's connection is already open
        await asyncio.sleep(0.1)
        assert {"keep_alive": True} in sockets[1].sent          # and kept alive while it waits
        await tts.aclose()
        assert sockets[1].closed
    asyncio.run(scene())


def test_talking_over_him_closes_that_reply_and_nothing_else():
    async def scene():
        tts, sockets = rig()
        await tts.start()
        await tts.open("turn-1")
        await tts.send("turn-1", "A long answer that he interrupts")
        await asyncio.sleep(0.01)
        await tts.cancel("turn-1")
        assert sockets[0].closed and await said(tts, "turn-1") == ""
        await tts.send("turn-1", "more")                         # late text for a cancelled reply goes nowhere
        await tts.open("turn-2")
        await tts.send("turn-2", "Yes?")
        await tts.flush("turn-2")
        assert await said(tts, "turn-2") == "[warm] Yes? " and tts.connects >= 2
        assert await tts.synthesize("Mm.") == b"Mm. "            # the phrase cache renders on a connection of its own
        await tts.aclose()
    asyncio.run(scene())


class Plain:
    connects = 0

    def __init__(self): self.opened, self.closed = [], False
    async def start(self): pass
    async def reconnect(self): pass
    async def open(self, ctx): self.opened.append(ctx)
    async def send(self, ctx, text): pass
    async def flush(self, ctx): pass
    async def cancel(self, ctx): pass
    async def synthesize(self, text): return b"flash"
    async def aclose(self): self.closed = True

    async def audio(self, ctx):
        yield b"flash:" + ctx.encode()


def test_his_switch_chooses_the_voice_and_a_dead_line_falls_back_to_flash():
    async def scene():
        clock = [0.0]
        plain = Plain()
        good, _ = rig()
        speech = Speech(plain, good, on=False, clock=lambda: clock[0])
        await speech.open("t1")
        assert plain.opened == ["t1"] and b"".join([c async for c in speech.audio("t1")]) == b"flash:t1"
        await speech.set_on(True)                                 # from his next reply
        await speech.open("t2")
        await speech.send("t2", "Good evening.")
        await speech.flush("t2")
        assert b"".join([c async for c in speech.audio("t2")]) == b"[warm] Good evening. " and plain.opened == ["t1"]
        await speech.set_on(False)
        await speech.open("t3")
        assert plain.opened == ["t1", "t3"]
        await good.aclose()

        dead, _ = rig(fail=True)
        speech = Speech(plain, dead, on=True, clock=lambda: clock[0])
        await speech.start()                                      # a failed warm-up is not an error
        await speech.open("t4")                                   # can't reach v4: this reply is Flash, at once
        assert plain.opened[-1] == "t4" and speech.fallbacks == 1 and not speech.expressive_now
        assert await speech.synthesize("Mm.") == b"flash"
        clock[0] = 61.0
        assert speech.expressive_now                              # tried again after a minute
        phrases = SwitchedPhrases("plain-cache", "v4-cache", speech)
        assert phrases.upper() == "V4-CACHE"
        clock[0] = 0.0
        speech._rest_until = 30.0   # noqa: SLF001
        assert phrases.upper() == "PLAIN-CACHE"                   # fillers follow whichever voice is speaking
    asyncio.run(scene())


def test_the_setting_is_a_boolean_and_off_by_default(tmp_path):
    from jarvis.core import hub_settings
    from jarvis.core.settings import CoreSettings

    assert hub_settings.is_valid(True, hub_settings.setting_schema("expressive_voice"))
    assert not hub_settings.is_valid("yes", hub_settings.setting_schema("expressive_voice"))
    settings = CoreSettings(tmp_path / "settings.json")
    assert settings.hub().get("expressive_voice") is not True
    settings.set_hub("expressive_voice", True)
    assert CoreSettings(tmp_path / "settings.json").hub()["expressive_voice"] is True


def test_the_orb_is_red_only_while_a_part_of_jarvis_is_down():
    """v0.33.0, his decision: red on the orb means something is wrong with Jarvis. Overdue work is a quiet line."""
    from jarvis.voice.service import BusEvents

    class Bus:
        def __init__(self): self.sent = []
        def publish(self, kind, data): self.sent.append((kind, data))

    async def scene():
        bus, down = Bus(), [False]
        events = BusEvents(bus)
        events.trouble = lambda: down[0]
        await events.publish("orb.state", {"state": "idle"})
        down[0] = True
        await events.publish("orb.state", {"state": "speaking"})
        await events.publish("orb.state", {"state": "speaking", "level": 0.4})       # carried on every state, levels too
        await events.publish("turn.heard", {"text": "x"})
        down[0] = False
        await events.publish("orb.state", {"state": "idle"})
        return bus.sent

    sent = asyncio.run(scene())
    assert sent[0] == ("orb.state", {"state": "idle"}) and sent[1] == ("orb.state", {"state": "speaking", "alert": "crit"})
    assert sent[2][1]["alert"] == "crit" and sent[3] == ("turn.heard", {"text": "x"}) and sent[4] == ("orb.state", {"state": "idle"})


def test_a_pace_direction_rides_in_front_of_every_piece_and_is_off_until_he_picks_one():
    async def scene():
        tts, sockets = rig()
        assert tts.config.expressive_direction == ""
        tts.config = VoiceConfig(voice_id="voice123", tts_keepalive_s=5, expressive_direction="[brisk] ")
        await tts.open("t")
        await tts.send("t", "Twenty to nine.")
        await tts.send("t", "The lab is at ten.")
        await tts.flush("t")
        texts = [m["inputs"][0]["text"] for m in sockets[0].sent if m.get("inputs")]
        await tts.aclose()
        return texts
    assert asyncio.run(scene()) == ["[brisk] Twenty to nine. ", "[brisk] The lab is at ten. "]


def test_a_reply_with_no_direction_of_its_own_gets_one_at_its_start_only():
    """v0.57.0: one reply in three of "that's everything for tonight" came with no direction and was read flat."""
    async def scene():
        tts, sockets = rig()
        texts = []
        for ctx, pieces in (("a", ["Very good, sir.", "Sleep well."]), ("b", ["[dry] Indeed.", "Noted."]),
                            ("c", ["I'm sorry, that's rough.", "Friday's quiz counts for less."])):
            await tts.open(ctx)
            for p in pieces:
                await tts.send(ctx, p)
            await tts.flush(ctx)
        for sock in sockets:
            texts += [m["inputs"][0]["text"] for m in sock.sent if m.get("inputs")]
        await tts.aclose()
        return texts
    assert asyncio.run(scene()) == ["[warm] Very good, sir. ", "Sleep well. ", "[dry] Indeed. ", "Noted. ",
                                    "[concerned] I'm sorry, that's rough. ", "Friday's quiz counts for less. "]
