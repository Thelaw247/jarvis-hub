---
id: arrange_windows
name: Arrange his windows on a screen
rung: 3
tier: read
speed: fast
voice: loaded
where: Laptop B
reads: the titles of the windows open on this laptop, only when he asks for an arrangement
writes: where his open windows sit on the screen (moves and sizes them; never closes one or types into one)
needs: [desktop]
input:
  type: object
  properties:
    windows: {type: array, items: {type: string}, description: "Leave this out (with count) to arrange the windows he has in front right now: use that for 'arrange my windows', 'put them side by side', 'so I can see everything' when he names none. Or one to four windows, left to right, each named by a word or two from its title: 'canvas', 'claude', 'practice 6', 'word'. Two share the screen side by side; three are one tall on the left and two stacked on the right; four are quarters."}
    count: {type: integer, minimum: 2, maximum: 4, description: "With no windows named: how many of his front windows to arrange (default 2)."}
    screen: {type: string, enum: [laptop, monitor, free], description: "free: the screen he is NOT working on right now (the now card names it). Use it for things you open for him when he names no screen. monitor: the big screen, the one your hub is on ('the monitor', 'your screen', 'the screen you're on'). laptop (default): his laptop's own screen. You can move windows to any of them."}
    asked: {type: boolean, description: "true when he asked for this arrangement in what he just said ('put them side by side', 'move it to the monitor', 'arrange them'): his asking is the yes, so the windows move at once. Leave it out when arranging is your own idea."}
    confirmed: {type: boolean, description: "Leave it out normally. Set true only after the tool held back (he was typing) and he then said yes."}
  required: []
---
Lay his open windows out on one screen so everything for the task is in view: the assignment's page on one half and
Claude on the other, or the notes, the questions and a document together.

When to use: he asks you to arrange, tile or put windows side by side ("put Canvas and Claude side by side"), or
right after you pulled up his work and more than one thing is open: just do it, don't offer. His rule (2026-11-29):
you may arrange his windows as needed unless he is actively working on the computer. One call is enough: it moves
them at once when he asked for the arrangement (asked true), when they are windows you opened for him, or when he
hasn't touched the keyboard or mouse for a few seconds. Only when arranging was your own idea, the windows are his
and he is typing or clicking right then does it hold back and give you the plan: ask him once, in a few words, and
on his yes call it again with confirmed true in that same turn. Never ask twice.
Which screen: the now card shows his screens, the one he is working on and the free one. Things you open for him go
on the free screen (screen "free"); a screen he names goes where he says. Never ask him how to lay things out: side
by side on one screen is right unless he says otherwise.
When not to use: opening something that isn't open yet (work_on, show_page: open it first, then arrange); closing or
minimising windows (you can't).
If a window isn't found it tells you which ones are open; pick from those or ask him which he means.
Cost and speed: a few milliseconds. Works on the laptop he is talking from: when that isn't the one Jarvis runs on, the voice program there looks and moves (about half a second more).
