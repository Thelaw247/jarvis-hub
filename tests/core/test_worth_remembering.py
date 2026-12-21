"""v0.29.3: he said "my Soundcore Q30" to "which headphones?", and a few turns later Jarvis asked again (27 Nov).
What Jarvis asked and he answered now lasts the whole conversation, and the background pass is shown the question,
so the answer can be offered for keeping. Long-term memory still needs his yes."""
import asyncio
import json
from types import SimpleNamespace

from jarvis.core.learning import EXTRACT, Learner, _clarifying


def test_only_a_which_one_question_counts_as_clarifying():
    assert _clarifying("I see two paired. Which headphones do you mean?") == "Which headphones do you mean?"
    assert _clarifying("Which course is that for?") and _clarifying("Do you mean GE 132?")
    assert _clarifying("A bold plan, sir. Shall I hold Wednesday evening, just in case?") == ""      # an offer
    assert _clarifying("Shall I remember which headphones you mean from now on?") == ""              # asking to keep it
    assert _clarifying("Connected.") == "" and _clarifying("") == ""


class Memory:
    def __init__(self): self.searched = []
    async def search(self, text, k=5):
        self.searched.append(text)
        return []
    async def hot_recall(self, text): return {"facts": []}


class Keyed:
    """Stands in for the key store and the model: records what the background pass was shown."""

    def __init__(self, answer): self.answer, self.shown = answer, []

    async def call(self, fn):
        outer = self

        class Messages:
            async def create(self, **kw):
                outer.shown.append(kw["messages"][0]["content"])
                return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(outer.answer))])

        return await fn("key")


def learner(answer):
    keyed = Keyed(answer)
    made = Learner(Memory(), keyed, bus=None, client_factory=lambda key: SimpleNamespace(messages=None))

    async def client(key):
        class Messages:
            async def create(self, **kw):
                keyed.shown.append(kw["messages"][0]["content"])
                return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(keyed.answer))])
        return SimpleNamespace(messages=Messages())

    made._client = client   # noqa: SLF001
    return made, keyed


async def settle(made):
    for _ in range(20):
        await asyncio.sleep(0.01)
        if not made._tasks:   # noqa: SLF001
            return


def test_what_he_answered_is_settled_for_the_conversation_and_offered_for_keeping():
    async def scene():
        made, keyed = learner([{"op": "add", "kind": "fact", "text": 'By "my headphones" he means his Soundcore Q30.'}])
        made.heard("connect my headphones", "Which headphones do you mean?")
        made.heard("my soundcore q 30", "Connected.")          # short, and still looked at: it answers a question
        await settle(made)
        return made, keyed, await made.recall("connect my headphones please")

    made, keyed, lines = asyncio.run(scene())
    assert made.settled == [("Which headphones do you mean?", "my soundcore q 30")]
    assert len(keyed.shown) == 1 and "Just before:" in keyed.shown[0] and "Jarvis asked: Which headphones do you mean?" in keyed.shown[0]
    assert "Settled earlier in this conversation" in lines and 'he said "my soundcore q 30"' in lines
    assert "Worth offering to remember" in lines and "Soundcore Q30" in lines
    assert asyncio.run(made.recall("headphones")).startswith("# Settled earlier")     # even a one-word ask gets it


def test_a_yes_or_a_never_mind_settles_nothing_and_an_offer_already_made_is_not_made_twice():
    async def scene():
        made, keyed = learner([])
        made.heard("open that file", "Which file do you mean?")
        made.heard("never mind", "Very good.")
        made.heard("connect my headphones", "Which headphones?")
        made.heard("the q30 ones", "Connected. Shall I take 'my headphones' to mean the Q30 from now on?")
        await settle(made)
        return made, keyed

    made, keyed = asyncio.run(scene())
    assert made.settled == [("Which headphones?", "the q30 ones")] and keyed.shown == []   # Jarvis asked himself: no second offer


def test_only_the_last_eight_are_kept_and_the_rule_names_the_test():
    made, _ = learner([])
    made.memory = None                                   # no long-term memory at all: the conversation's own still works
    for i in range(12):
        made.heard(f"thing {i}", f"Which thing {i} do you mean?")
        made.heard(f"answer {i}", "Done.")
    assert len(made.settled) == 8 and made.settled[-1] == ("Which thing 11 do you mean?", "answer 11")
    assert "would he have to ask De Wet again" in EXTRACT and "had to ASK" in EXTRACT


def test_an_offer_waits_for_a_turn_where_jarvis_really_asks():
    """13 Dec, 01:50: the Q30 answer was noticed, handed to the next turn ("Thank you, sir. That's all."), not asked
    about, and lost. Nothing had been saved to memory since 29 Nov."""
    async def scene():
        made, keyed = learner([{"op": "add", "kind": "fact", "text": 'By "my headphones" he means his Soundcore Q30.'}])
        made.heard("connect to my headphones", "Paired devices are the Q30 and the WONDERBOOM. Which one should I connect?")
        made.heard("the soundcore q30", "The Q30 is already connected.")
        await settle(made)
        first = await made.recall("thank you sir that's all")
        made.heard("thank you sir that's all", "Very good.")                  # not asked: it waits
        second = await made.recall("hey jarvis connect my speaker")
        made.heard("hey jarvis connect my speaker", "Done. Shall I remember that your headphones are the Q30?")
        third = await made.recall("yes")
        return first, second, third

    first, second, third = asyncio.run(scene())
    assert "Soundcore Q30" in first and "Soundcore Q30" in second
    assert "Worth offering" not in third                                     # asked once: never again


def test_an_offer_that_never_fits_lets_go_after_a_few_turns():
    async def scene():
        made, keyed = learner([{"op": "add", "kind": "fact", "text": "Calls GE 132 drawing and sketching."}])
        made.heard("open drawing and sketching", "Which course do you mean?")
        made.heard("ge one thirty two", "Opened.")
        await settle(made)
        seen = []
        for _ in range(5):
            seen.append("GE 132" in await made.recall("what time is it now"))
            made.heard("what time is it now", "Ten past six.")
        return seen

    assert asyncio.run(scene()) == [True, True, True, False, False]
