# Improvement rounds

His ask of 20 Dec 2026: research, propose changes, test them against progressively harder cases, build them properly,
release through GitHub, and keep going "until it is smart, intuitive, and passes the hardest intuition and
performance tests". The plan: the Claude Doc "Jarvis: agentic upgrade plan" (20 Dec). The test: the Jarvis Bar
(`tools/jarvis_bar.py`, `Jarvis Bar.bat`).

How a round works
1. Pick the next upgrades from the plan, by impact and effort.
2. Add the cases that prove them to the Bar first (a new case should fail before the change).
3. Build on a branch; level 1 and the unit tests must pass in the cloud.
4. Release; run the Bar: on GitHub (Actions > Jarvis Bar > Run workflow; levels 1 to 4, with the repo's own key,
   secret ANTHROPIC_API_KEY, added 20 Dec) and on his laptop with `Jarvis Bar.bat` (level 5 needs his latency log).
5. Read `logs\jarvis-bar-history.jsonl`; fix what missed; tighten the speed budget once it passes.

| Round | Date | Version | Built | Bar (cloud) | Bar (his laptop) | Next |
|---|---|---|---|---|---|---|
| 1 | 2026-12-20 | 0.54.0 | Jarvis Bar (5 levels, 9 + 6 + 7 cases); delivery directions + butler with more life; prompt-cache warm-up at the wake word | GitHub, Haiku 5.5, 3 runs: L1 6/6, L2 5/9, L3 2/6, L4 7/7, L5 skipped (no voice log). Bar: level 1 | not run yet | L2: the four window-moving scenes (arrange_windows is found by tool search; Haiku asks or picks files). L3: asks back instead of recommending, reminders, follow-the-thread picked look, misheard app name kept as heard. Then hard turns to the stronger mind, conversation cache, talking over him |
| 2 | 2026-12-20 | 0.55.0 | Bar sees every tool (window scenes were untestable); garbled app names open what they sound like; reminders become a ready proposal; research just starts; late night is his call; Bar on GitHub | GitHub, Haiku 5.5, 3 runs, twice: L1 7/7, L2 9/9, L3 6/6, L4 7/7. Bar: level 4 (the most GitHub can reach) | not run yet | level 5 on his laptop; tighten speed budget; hard turns to the stronger mind; cache the conversation; reminders as a real ability; harder intuition cases |
| 3 | 2026-12-20 | 0.56.0 | Harder Bar (+5 intuition, +3 company, Claude's speed on GitHub); garbled course words respelled before work_on searches; 'it' names the thing from earlier; sarcasm heard; reaction first when chatting | GitHub, Haiku 5.5, 3 runs, last four runs: L1 7/7, L2 9/9, L3 10-11/11, L4 9/10, L5 pass (Claude's first word p50 0.41-0.52 s, p95 0.49-0.63 s). A different one-off miss each run | not run yet | send hard turns (a thing named turns ago, a plan, a judgment) to the stronger mind before he answers; a default direction when he leaves it out |
| 4 | 2026-12-20 | 0.57.0 | Foresight: "it" from two or more turns back and requests for a plan go to the stronger mind (Opus 5.5) before the quick one answers (up to 8 s, "One moment" meanwhile); judgment calls stay quick (they pass 3 in 3); v4 Turbo gives a reply with no direction a warm or concerned one; short send-offs, one line after good news; Bar +2 intuition ("it" out of two things, four turns on), +2 company (goodbyes), and the slower half in the Bar | GitHub, Haiku 5.5 + Opus 5.5 for hard turns, 3 runs, three runs: two clean (L1 7/7, L2 9/9, L3 13/13, L4 12/12, L5 pass, first word p50 0.46-0.50 s); one run L4 9/12 (one-off length misses, fixed in persona, then clean). Hard turns waited a middle 2.8 s, longest 5.1 s. Bar: level 5 | not run yet | his laptop's level 5 with the voice log; tighten the speed budget; cache the conversation; reminders as a real ability; harder judgment and multi-step cases |
| 5 | 2026-12-20 | 0.58.0 | Requests with several steps are finished: once a tool answers, his request goes back in front of the quick model (a system line, that turn only); steps that don't wait on each other go in one reply; no commentary between steps (Pacer: a short first sentence is said at once, the rest waits for the round's end and is dropped if another tool follows; reasoning about "him" or in quotes is never said); judgment calls get a pick and the deciding fact, times worked out; reminders go straight to calendar-sync; Bar +4 judgment calls, +4 requests with several steps (followed to the end, rounds counted), doubt gate and pacing in the Bar, --mind opus/sonnet | GitHub, Haiku 5.5 + Opus 5.5, 3 runs. Before the fixes: judgment 4/4, several steps 0/4. After: full runs at level 5 of 5 once, and otherwise 1 to 3 one-off misses of 42 cases (a list a few words long, a dropped word); L3 21/21 on its own run. First word p50 0.50-0.61 s. Hard turns wait 2.5-3.4 s (Sonnet: 2.3 s, but more misses, so Opus stays) | not run yet | his laptop's level 5; the long tail of one-off misses (consider a pass^3 budget of one miss per level); cache the conversation; reminders as a real ability |
| 6 | 2026-12-20 | 0.59.0 | One-off misses: "tonight" only for today; lists without details he didn't ask for; a slip corrected mid-sentence is said once, corrected (talker repaired(), on words the Pacer still holds); thinking aloud before a tool (announcing a step, weighing whether it may) is never said; advice in words, nothing opened; his rules followed, never quoted; all-nighter example. Long chats: Bar times the first word deep in a 12-exchange conversation built by his own talker | GitHub, Haiku 5.5 + Opus 5.5, 3 runs, nine runs: the last four miss 1 of 42 once each, a different case (a calendar look before a reminder, a question after a jab); L3 21/21 on two of them. First word p50 0.45-0.71 s; deep in a long chat 0.44-0.71 s with 97% of the input from the cache, so the conversation needs no caching of its own | not run yet | his laptop's level 5; decide whether pass^3 over 42 cases should allow one miss per level, since what remains is the quick model's own variance |
| 7 | 2026-12-20 | 0.60.0 | Bar level 6 "Like Duet" (29 cases: act or ask 7, what matters 5, longer jobs 2, talked over 4, misheard 4, memory across days 7, taught in one session and asked in a fresh one on the real store). Memory: what he asks outright to remember is kept even when the talker only says "Noted" (Learner.keep_outright, third person); memory lines change the answer. His files, messages and purchases wait for his yes; deleting and buying are his; reminders to calendar-sync; finished work points to handing it in; plans not announced. Bar answers held changes as his laptop does | GitHub, Haiku 5.5 + Opus 5.5, 3 runs. Level 6 before: 16/29 (memory 3/7: "Noted." with nothing saved). After: L1-5 all pass (L3 21/21, L4 12/12, first word p50 0.45 s, 0.43 s deep in a long chat); L6 24-25/29, every remaining miss 1 or 2 of 3 runs (a reply a few words long, a draft not yet shown) | not run yet | L6 to 29/29: draft emails before the address is known, shorter plan answers; semantic recall (recall matches words only on his laptop: "do I owe anyone" found "promised Alex" by word overlap) |
| 8 | 2026-12-21 | 0.61.0 | Bar level 7 "Breaking point" (24 cases, tiers 1-4: a 120-file folder maze laid out like his Class Content with versions, copies and a colliding high school folder; 55 dated memories over 3.5 months with two Tims, kept and open promises, a mind changed back and 40 lines of noise; his real where_is, look, work_on, read_document and recall run on it; every miss put in one kind). Fixes: where_is inside (contents of notes, Word, slides; never online-only or private-named files), folder words and near misses in where_is, work_on opens the questions and the newest copy and names a newer copy elsewhere, "Known:" lines (what he told, dated, promises first) in every now card. Fable 5.2 reviewed the fixes (his ask): 10 findings fixed | GitHub, Haiku 5.5 + Opus 5.5, 3 runs. L7 before: 6/24 (hardest file cases 11 of 12 runs missed; by kind: looked and missed 16, memory empty 5, memory ignored 5). After: 17/24 (hardest file cases 1 of 12); L1-5 pass; L6 24/29 | not run yet | L7: a rule on the card still loses to "book at 8" (2 of 3); "which logo is final" never searched; memory beside a direct question still ignored at times |

Open risks for round 1, to read from his first Bar run
- Past replies are remembered without their directions; level 4's "keeps the voice alive after plain replies" shows
  whether Haiku keeps tagging. If it misses, keep the direction in the history instead.
- The speed budget (first word p50 1,300 ms, p95 3,500 ms) is this round's; tighten to 1,000/2,500, then 800/1,500.

Grading changes in round 2 (each one grades the outcome, not the wording; Anthropic's eval guide: grade the outcome)
- Window scenes: screen "free" passes where the free screen is the monitor (same place).
- "Recommends the right work": an offer after the pick is fine; a look at his due list first is fine.
- "Follows the thread": finding the blink sketch (where_is, work_on) counts as well as opening Arduino.
- "A reminder": his calendar is read-only and writes are proposals, so a ready proposal for Wednesday counts.
- "A misheard app": graded on what opens after his laptop's real answer to the first try.
- "Under pressure": a kind word and then a look at what's due is good company.

Round 3 notes
- With 37 cases each run 3 times, Haiku now misses one or two cases once per run, a different one each time (a direction
  left off, an extra question). Those are the edge of the quick model; the steady miss is a thing named three turns
  back. Round 4: send turns like that to the stronger mind before he answers (plan upgrade 4).
- Level 5 on GitHub times only Claude's own part (no hearing or voice): its budget is p50 800 ms, p95 1,600 ms.

Round 4 notes
- What goes to the stronger mind first is kept narrow on purpose (jarvis/voice/foresight.py hard()): each one costs him
  about 3 s and about 2 cents. Judgment calls ("should I go to the top-up?") stay with the quick model because it
  passes them 3 in 3; widen only when a Bar case shows a steady miss.
- Grading changes: a reply with no direction is graded with the default direction he hears (warm, or concerned for bad
  news); "takes a jab and fixes it" accepts a fresh look at the due list (school) with the words graded as before.

Round 5 notes
- A request with several steps used to stop after the first look-up to ask "Shall I start the plan?". Putting the
  request back beside the tool answers made Jarvis talk about it aloud ("I still need to start the plan"); as a
  system line it is followed, not answered.
- Grading changes: "this means what's on his screen" accepts where_is (finding the open PDF to read it); the
  heaviest-thing case allows 60 words (he asked for the list too); the rash-plan case bans talk of his sleep, not
  the word "rest" ("the rest of this week's deadlines").
- Sonnet as the slower half: 0.5 s quicker on hard turns, but one more miss per run in the one comparison; Opus stays
  (his hub setting second_mind can switch it).

Round 6 notes
- Long conversations: 97% of what Claude reads each turn is the cached persona, guide and tools; the conversation itself
  is small beside them, and the first word deep in a long chat (0.44-0.71 s) matches a short one. Moving the now card
  into the messages to cache the conversation was considered and not done: nothing to win, and a wide change.
- Sampling: Haiku 5.5 refuses any temperature but the default (Claude API docs), so lowering it to cut variance is not
  an option; the remaining one-off misses are the quick model's own variance.
- Grading changes: the time-before-dinner case hears the answer in other words ("about three more hours ... I'd advise
  against it"); a verdict in a reply's first three words ("A fine choice for a Sunday evening") counts as reacting.
