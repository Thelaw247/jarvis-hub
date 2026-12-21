"""The learning loop (v0.20.0): Jarvis remembers what De Wet tells him, uses it, and asks once when he lacks something.

His ask of 2026-11-22: "jarvis learns preferences but asks me if it needs context ... so it functions like actual
memory". The store itself (jarvis.memory) has been there since v0.5.0; nothing wrote his words into it or read them
back during a conversation. Three paths, as in the research (JARVIS_RESEARCH_CONTEXT_ARCHITECTURE.md "three ways to
write memory"; LangMem's hot path and background formation):

- On purpose, during the turn: the `remember` tool, when he states a preference, a rule, a correction or a name, or
  answers a question Jarvis asked. Pinned: his word is never overwritten by a guess.
- In the background, after the reply has been spoken: one small model call reads the exchange and notes the durable
  things he said that the talker did not pick up. They are not saved: Jarvis offers them once ("want me to remember
  that?") and he decides (his rule of 2026-11-22: always check with him first). Latency: none on the turn.
- Reading: before each answer the store's fast recall (MEMORY section 7.3) looks up what bears on his words and hands it
  to the talker, with at most 80 ms allowed; his standing preferences ride in the now card.

Rules that keep it honest: only what HE said is saved (never Jarvis's own reply, never a guess); a changed mind retires
the old fact and keeps its history; "Pause memory" and "Off the record" in Controls stop both writing paths; every save
shows on the hub so he can say "forget that"; logs carry ids and counts only (C21).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from typing import Any

log = logging.getLogger("jarvis.core.learning")

RECALL_BUDGET_S = 0.08       # the most a turn may wait for memory before answering without it
LEARN_TIMEOUT_S = 25.0
MIN_WORDS = 4                # "yes", "stop", "thanks": nothing to learn
MAX_PER_TURN = 2
OFFER_TURNS, OFFER_TTL_S = 3, 3 * 3600   # an offer waits for a turn where Jarvis actually asks (13 Dec: it was handed
                                         # to a "that's all" turn, not asked, and lost; nothing was saved for two weeks)
KINDS = ("preference", "procedure", "correction", "decision", "commitment", "fact")
HIS = ("preference", "procedure", "correction", "decision", "commitment")   # his choices (claim_type intent)
EXTRACT = """You keep De Wet's long-term memory for his assistant Jarvis. You are given ONE exchange (sometimes with the one
just before it) and the lines already known. Decide what, if anything, is worth remembering for weeks.

The test for everything: if Jarvis did not know this next week, would he have to ask De Wet again, or get it wrong
again? If yes, it is worth keeping. If it only matters for the request in front of him, it is not.

The surest sign: "Just before" shows Jarvis had to ASK which one or what he meant (which headphones, which course,
which file, what a word of his means) and De Wet answered. That answer is what his words mean, and it is worth
keeping as a fact, in his terms: 'By "my headphones" he means his Soundcore Q30.' The same when he names something
his own way and Jarvis had to work out what it was ('Calls GE 132 "drawing and sketching".').

Save only what De Wet himself said that is one of:
- preference: how he likes something done
- procedure: a standing rule for Jarvis ("always...", "never...", "from now on...")
- correction: he corrected something Jarvis got wrong
- decision or commitment: something he decided or promised
- fact: a lasting fact about his life, people, courses or things, including what he calls something

Do not save: one-off requests and their details (a time, a file, a number that only this task needs), what he is
doing or feeling right now, questions, small talk, anything only Jarvis said, guesses, or anything already in Known. If he changed something in Known, return an update with that line's id. Most exchanges have nothing
to save: then return [].

Write each memory as one short sentence about him in the third person ("Prefers ...", "Calls GE 122 mechanics").
Answer with JSON only, at most two items:
[{"op": "add" or "update", "id": <the Known id, only for update>, "kind": "...", "text": "...", "about": "<course code or topic, optional>", "scope": "<when it applies, optional>"}]"""


SETTLED_MAX, SETTLED_CHARS = 8, 120
ASKS = re.compile(r"\b(which|what|who|whose|where|do you mean|did you mean)\b", re.I)
# v0.60.0: he asks outright and Jarvis says "Noted." without calling remember (the Bar's level 6, 20 Dec: four of
# seven memory cases kept nothing). His words are the yes, so the turn keeps them itself when the talker didn't.
OUTRIGHT = (
    re.compile(r"^(?:please\s+)?(?:remember|keep in mind|note)\s+(?:(?:that|this)\b:?\s*)?(?!to\b|when\b|what\b|where\b|who\b|how\b|if\b|why\b)(?P<it>.{6,})$", re.I),
    re.compile(r"^(?P<it>.{6,}?)[,.;]?\s*(?:please\s+)?(?:remember|keep|note) (?:that|this)\W*$", re.I),
    re.compile(r"^(?P<it>(?:from now on|going forward|from here on)\b.{6,})$", re.I),
    re.compile(r"^(?P<it>(?:always|never)\s+(?!mind\b)(?:open|pull|put|book|show|give|use|start|keep|call|say|ask|tell|send|play|set|wake|remind|schedule)\b.{4,})$", re.I),
)
_PERSON = ((r"\bI'm\b", "he's"), (r"\bI've\b", "he's"), (r"\bI'd\b", "he'd"), (r"\bI'll\b", "he'll"), (r"\bI\b", "he"),
           (r"\bmy\b", "his"), (r"\bme\b", "him"), (r"\bmine\b", "his"), (r"\bmyself\b", "himself"), (r"\bam\b", "is"))


def outright(said: str) -> tuple[str, str] | None:
    """(what to keep, in the third person; its kind) when he asked outright to remember something, else None."""
    said = " ".join(str(said or "").split()).strip()
    if not said or said.endswith("?") or re.match(r"^(?:do|did|can|could|will|would) you\b", said, re.I):
        return None
    for pattern in OUTRIGHT:
        found = pattern.match(said)
        if found:
            text = found.group("it").strip(" ,.;:")
            for mine, his in _PERSON:
                text = re.sub(mine, his, text, flags=re.I)
            text = re.sub(r"\b(when|whenever|if|before|after|once) he (?!(?:can|could|will|would|should|is|has|was|does|did|may|might|must|had)\b)(\w+?)(?<![sd])\b",
                          lambda m: f"{m.group(1)} he {m.group(2)}{'es' if m.group(2).endswith(('sh', 'ch', 'x', 'o')) else 's'}", text)
            text = re.sub(r"\bhe (like|love|hate|want|need|prefer|go|eat|study|work|use|take|get|keep|play|sleep|wake|train|read|write|walk|drive|call)\b",
                          lambda m: f"he {m.group(1)}{'es' if m.group(1) == 'go' else 's'}", text)
            text = re.sub(r"\bhe have\b", "he has", re.sub(r"\bhe do\b", "he does", text))
            low = text.lower()
            kind = ("procedure" if re.search(r"\b(from now on|going forward|always|never)\b", low) else
                    "commitment" if re.search(r"\b(promised|owe|will give|said he'd)\b", low) else
                    "decision" if re.search(r"\b(decided|dropping|dropped|going with|chose)\b", low) else "fact")
            return (text[:1].upper() + text[1:]).rstrip(".") + ".", kind
    return None


OFFERED = re.compile(r"\b(from now on|remember|for next time|keep that|note that)\b", re.I)
NOT_AN_ANSWER = re.compile(r"^(yes|yeah|yep|no|nope|nah|ok|okay|never ?mind|forget it|cancel|stop|nothing|i don'?t know)[\s.!,]*$", re.I)


def _clarifying(reply: str) -> str:
    """The question Jarvis asked, when his reply ended on one that asks which or what he meant ('' otherwise: an offer
    like "Shall I hold Wednesday?" is not a clarifying question, and neither is asking whether to remember)."""
    last = re.split(r"(?<=[.!?])\s+", " ".join(str(reply or "").split()))[-1] if reply else ""
    if not last.endswith("?") or not ASKS.search(last) or OFFERED.search(last):
        return ""
    return last[:SETTLED_CHARS]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


def _same(a: str, b: str) -> bool:
    """The same memory said twice (so it is not stored twice)."""
    wa, wb = set(_norm(a).split()), set(_norm(b).split())
    return bool(wa) and (wa == wb or len(wa & wb) / max(len(wa | wb), 1) >= 0.85)


class Learner:
    def __init__(self, memory: Any, keyed: Any, bus: Any, settings: Any = None, *, model: str = "claude-haiku-5-5",
                 client_factory: Any = None, after_save: Any = None) -> None:
        self.memory, self.keyed, self.bus, self.settings, self.model = memory, keyed, bus, settings, model
        self._factory = client_factory
        self._clients: dict[str, Any] = {}
        self.after_save = after_save          # the hub feed's refresh, so the Memory page and now card follow at once
        self.saved_this_turn = False          # the talker used `remember`: the background pass has nothing to add
        self.offers: list[dict] = []          # what the background pass noticed: {text, at, turns}; Jarvis asks once, he decides
        self._handed: list[str] = []          # the offers handed to the talker for the turn in progress
        self._tasks: set[asyncio.Task] = set()
        self.session = time.strftime("voice-%Y%m%d")
        # v0.29.3: what Jarvis asked and he answered, for the rest of this run (in memory only, never on disk, never
        # logged). He said "my Soundcore Q30" to "which headphones?" and was asked again a few turns later: the six
        # turns of history had rolled past it. This outlasts them; long-term memory still needs his yes.
        self.settled: list[tuple[str, str]] = []
        self._prev: tuple[str, str] | None = None

    # -- Controls -------------------------------------------------------------------------------------------------
    def paused(self) -> str | None:
        """Why nothing is being saved right now, or None. Controls: Pause memory, Off the record."""
        hub: dict = {}
        with contextlib.suppress(Exception):
            hub = self.settings.hub() if self.settings is not None else {}
        if hub.get("off_record"):
            return "this conversation is off the record"
        if hub.get("memory_paused"):
            return "memory is paused in Controls"
        return None

    # -- reading (hot path) ---------------------------------------------------------------------------------------
    async def recall(self, text: str) -> str:
        """What memory holds that bears on his words, as prompt lines ('' when nothing or not in time)."""
        if self.memory is None or len(text.split()) < 2:
            return self._settled().strip()
        try:
            got = await asyncio.wait_for(self.memory.hot_recall(text), RECALL_BUDGET_S)
        except Exception:  # noqa: BLE001 - too slow or unavailable: answer without it, never wait
            return (self._settled() + self._offer()).strip()
        lines = []
        card = got.get("branch_card") if isinstance(got, dict) else None
        if card:
            lines.append(f"About {card.get('branch_id')}: {card.get('status')}")
            lines += [f"- {f.get('statement')}" for f in (card.get("key_facts") or [])[:4] if isinstance(f, dict) and f.get("statement")]
        for hit in (got.get("facts") or [])[:5] if isinstance(got, dict) else []:
            line = getattr(hit, "line", None)
            lines.append(f"- {line() if callable(line) else getattr(hit, 'text', hit)}")
        out = ("# From memory (what he told you before: let it change your answer, and use it without saying you looked it up)\n" + "\n".join(lines))[:1200] if lines else ""
        return (out + self._settled() + self._offer()).strip()

    def _settled(self) -> str:
        if not self.settled:
            return ""
        return ("\n\n# Settled earlier in this conversation (he already told you: use it, never ask it again)\n"
                + "\n".join(f'- You asked "{q}" and he said "{a}".' for q, a in self.settled))

    def _offer(self) -> str:
        """What he said earlier that may be worth keeping, handed to the talker to ask him about. It stays until a
        turn where Jarvis really asks (or a few turns go by without one, or a few hours): handing it over once and
        dropping it lost the one thing noticed on 13 Dec ("my headphones" = the Q30) to a "that's all"."""
        now = time.time()
        self.offers = [o for o in self.offers if o["turns"] < OFFER_TURNS and now - o["at"] < OFFER_TTL_S]
        offers = self.offers[:2]
        if not offers:
            return ""
        for o in offers:
            o["turns"] += 1
        self._handed = [o["text"] for o in offers]
        return ("\n\n# Worth offering to remember (ask him once, in a few words, when it fits this turn; save only if he "
                "says yes; if it doesn't fit now, leave it: it comes back on a later turn)\n"
                + "\n".join(f"- {o['text']}" for o in offers))

    # -- writing ---------------------------------------------------------------------------------------------------
    async def save(self, text: str, kind: str = "preference", *, his_words: str = "", about: str | None = None,
                   scope: str | None = None, replaces: str | int | None = None, explicit: bool = True) -> str:
        """Store one thing he said. Returns one plain line for Jarvis (saved, already known, or why not)."""
        from jarvis.memory.model import ClaimIn, EpisodeIn  # noqa: PLC0415

        text = " ".join(str(text).split())
        if self.memory is None:
            return "Not saved: the memory store isn't running on this laptop."
        why = self.paused()
        if why:
            return f"Not saved: {why}."
        if len(text) < 6:
            return "Not saved: say what to remember in one sentence."
        kind = kind if kind in KINDS else "preference"
        hits = []
        with contextlib.suppress(Exception):
            hits = await self.memory.search(text, k=4)
        if any(_same(text, h.text) for h in hits):
            return "Already in memory: nothing to add."
        old = None
        if replaces not in (None, ""):
            if isinstance(replaces, int) or str(replaces).isdigit():
                old = int(replaces)
            else:
                with contextlib.suppress(Exception):
                    found = [h for h in await self.memory.search(str(replaces), k=3) if h.claim_type == "intent" or h.kind in KINDS]
                    old = found[0].fact_id if found else None
        branch = suggested = None
        if about:
            with contextlib.suppress(Exception):
                branch = about if await self.memory.branch_card(about) is not None else None
            suggested = None if branch else about
        claim = ClaimIn(text=text, kind=kind, claim_type="intent" if kind in HIS else "world", scope=scope or None,
                        confidence=0.95 if explicit else 0.7, explicit=True, branch=branch, suggested_branch=suggested,
                        importance=0.7 if explicit else 0.5, pinned=explicit)
        episode = EpisodeIn(content=(his_words or text)[:2000], channel="voice", speaker="user", session_id=self.session, explicit=explicit)
        try:
            if old is not None:
                await self.memory.invalidate(old, session_id=self.session)
            result = await self.memory.add_episode(episode, [claim])
        except Exception as exc:  # noqa: BLE001
            log.warning("learning.save_failed", extra={"error": type(exc).__name__})
            return f"Not saved: memory refused it ({type(exc).__name__})."
        if getattr(result, "blocked", False):
            return "Not saved: this is something he asked Jarvis to forget, or it is marked private."
        log.info("learning.saved", extra={"kind": kind, "count": 1, "status": "updated" if old is not None else "added"})
        self.saved_this_turn = self.saved_this_turn or explicit
        with contextlib.suppress(Exception):
            self.bus.publish("toast", {"id": f"learned-{int(time.time() * 1000)}", "kind": "notice", "ttl_ms": 6000,
                                       "text": f"{'Updated' if old is not None else 'Remembered'}: {text[:140]}"})
        if self.after_save is not None:
            with contextlib.suppress(Exception):
                await self.after_save()
        return f"{'Updated' if old is not None else 'Saved'} in memory: {text}"

    async def forget(self, what: str) -> str:
        """Retire the memory that best matches his words. He asked, so it happens whatever Controls say."""
        if self.memory is None:
            return "The memory store isn't running on this laptop."
        hits = []
        with contextlib.suppress(Exception):
            hits = await self.memory.search(what, k=3)
        if not hits:
            return "Nothing in memory matches that, so nothing was forgotten."
        hit = hits[0]
        try:
            await self.memory.forget(fact_ids=[hit.fact_id], session_id=self.session)
        except Exception as exc:  # noqa: BLE001
            return f"I couldn't forget it ({type(exc).__name__})."
        log.info("learning.forgot", extra={"count": 1})
        with contextlib.suppress(Exception):
            self.bus.publish("fact.updated", {"id": f"f-{hit.fact_id}", "forgotten": True})
        if self.after_save is not None:
            with contextlib.suppress(Exception):
                await self.after_save()
        return f"Forgotten: {hit.text}"

    # -- the background pass ---------------------------------------------------------------------------------------
    async def keep_outright(self, user: str) -> str:
        """He asked outright to remember something and the turn kept nothing: keep his words (v0.60.0)."""
        found = outright(user)
        if found is None:
            return ""
        line = await self.save(found[0], found[1], his_words=user, explicit=True)
        self.saved_this_turn = False          # this runs after the turn: it must not mark the next one
        log.info("learning.kept_outright", extra={"status": line.split(":")[0]})
        return line

    def heard(self, user: str, reply: str) -> None:
        """A turn has been answered. Look at it afterwards; the turn itself never waits. Never raises."""
        explicit, self.saved_this_turn = self.saved_this_turn, False
        if not explicit and outright(user) is not None and self.memory is not None and not self.paused():
            with contextlib.suppress(RuntimeError):
                task = asyncio.get_running_loop().create_task(self.keep_outright(user), name="jarvis-keep")
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
                explicit = True       # his words are kept: nothing about them is offered back to him
        handed, self._handed = self._handed, []
        if handed and (explicit or (OFFERED.search(reply) and "?" in reply)):
            # he was asked (or it was saved on the spot): whatever he answers, it is not offered again
            self.offers = [o for o in self.offers if o["text"] not in handed]
        before, self._prev = self._prev, (user, reply)
        asked = _clarifying(before[1]) if before else ""
        answered = bool(asked) and bool(user.strip()) and not NOT_AN_ANSWER.match(user.strip())
        if answered:
            self.settled = [s for s in self.settled if s[0] != asked][-(SETTLED_MAX - 1):] + [(asked, " ".join(user.split())[:SETTLED_CHARS])]
        if explicit or self.memory is None or self.paused() or (len(user.split()) < MIN_WORDS and not answered):
            return
        if OFFERED.search(reply) and reply.rstrip().endswith("?"):
            return      # Jarvis is already asking whether to keep it: the yes goes through `remember`, not through here
        try:
            task = asyncio.get_running_loop().create_task(self._learn_quietly(user, reply, before if answered else None), name="jarvis-learn")
        except RuntimeError:
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _learn_quietly(self, user: str, reply: str, before: tuple[str, str] | None = None) -> None:
        try:
            await asyncio.wait_for(self.learn(user, reply, before), LEARN_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 - learning is never allowed to disturb the conversation
            log.info("learning.skipped", extra={"error": type(exc).__name__})

    async def _client(self, key: str) -> Any:
        if key not in self._clients:
            if self._factory is None:
                from jarvis.voice.talker_t1 import _anthropic_client  # noqa: PLC0415

                self._factory = _anthropic_client
            self._clients = {key: await asyncio.to_thread(self._factory, key)}
        return self._clients[key]

    async def learn(self, user: str, reply: str, before: tuple[str, str] | None = None) -> list[str]:
        """One small model call over one exchange -> at most two things worth offering to remember. Nothing is saved
        here: they wait in `offers` for Jarvis to ask him about, once. Returns what was noticed."""
        known = []
        with contextlib.suppress(Exception):
            known = await self.memory.search(f"{before[0]} {user}" if before else user, k=5)
        listing = "\n".join(f"[{h.fact_id}] {h.text}" for h in known) or "(nothing related)"
        context = f"Just before:\nDe Wet said: {before[0][:300]}\nJarvis asked: {before[1][:300]}\n\nThen:\n" if before else ""

        async def run(key: str) -> str:
            client = await self._client(key)
            msg = await client.messages.create(
                model=self.model, max_tokens=300, system=EXTRACT,
                messages=[{"role": "user", "content": f"Known:\n{listing}\n\n{context}De Wet said: {user}\n\nJarvis replied: {reply[:600]}"}])
            return "".join(getattr(b, "text", "") for b in getattr(msg, "content", []) or [])

        raw = await self.keyed.call(run)
        found = re.search(r"\[.*\]", raw or "", re.S)
        try:
            items = json.loads(found.group(0)) if found else []
        except ValueError:
            items = []
        ids = {h.fact_id for h in known}
        saved = []
        for item in [i for i in items if isinstance(i, dict) and str(i.get("text") or "").strip()][:MAX_PER_TURN]:
            replaces = item.get("id") if item.get("op") == "update" and item.get("id") in ids else None
            text = " ".join(str(item["text"]).split())
            if replaces is None and any(_same(text, h.text) for h in known):
                continue
            if all(text != o["text"] for o in self.offers):   # nothing is saved here: Jarvis asks, he decides (his rule)
                self.offers.append({"text": text, "at": time.time(), "turns": 0})
                saved.append(text)
        self.offers = self.offers[-4:]
        log.info("learning.noticed", extra={"count": len(saved)})
        return saved

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
