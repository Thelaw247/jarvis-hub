---
id: life_map
name: Change his life map
rung: 2
tier: read
speed: instant
voice: loaded
where: Laptop B
reads: the list of areas on his life map
writes: his life map (Jarvis's own data file; nothing is ever deleted, a dropped branch is put away)
needs: []
input:
  type: object
  properties:
    action: {type: string, enum: [show, add, note, rename, move, archive, restore]}
    name: {type: string, description: "The area, project or thing: \"Praelecta\", \"Gym\", \"Wrestling\""}
    under: {type: string, description: "For add and move: what it sits under (\"Projects\", \"Health\", \"School\"). Left out: the top."}
    summary: {type: string, description: "One line on what it is, in his words"}
    note: {type: string, description: "For note: one fact to keep on its card"}
    new_name: {type: string}
  required: [action]
---
Adds to and reshapes the map of his life in the hub: areas (School, Projects, Health), what sits under them, and a
few notes on each. School and his courses are drawn from his class files and are not changed here.

When to use: he asks to add, rename, move or drop something on his life map, to note something on a branch, or to
hear what is on it (show). His asking is the yes.
When not to use: facts about him in general (remember); a task or deadline (those come from his classes and
calendar); by your own idea, without him asking.
Cost and speed: free and instant; the hub redraws at once.
