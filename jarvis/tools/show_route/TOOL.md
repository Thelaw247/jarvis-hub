---
id: show_route
name: Show the way between two places
rung: 1
tier: read
speed: fast
voice: loaded
task: true
where: Laptop B
reads: where two named places are and the way between them (OpenStreetMap's public search and routing)
writes: nothing (opens a window on his screen)
input:
  type: object
  properties:
    from: {type: string, description: "Where he starts: a place name or address with its town, e.g. 'University of Saskatchewan, Saskatoon'"}
    to: {type: string, description: "Where he is going: a place name or address with its town"}
    mode: {type: string, enum: [drive, bike, walk], description: "How he travels. Default drive."}
  required: [from, to]
---
Put the way between two places on his screen: the line of the route, the distance and the time, with a link that
opens the full map in his own browser.

When to use: he asks how far, how long, how to get somewhere, or you are planning an outing and the trip matters.
When not to use: for a place with no trip (show_page a map link instead), for transit times (this knows car, bike
and foot only: say so), or when you don't know where he starts and he hasn't said: ask him in four words.
Privacy: the two place names go to OpenStreetMap's public search and routing servers. Nothing else of his does.
Cost and speed: free; about a second. Say one line with the distance and the time; don't read out the route.
