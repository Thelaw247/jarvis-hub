---
id: where_is
name: Where a file is
rung: 1
tier: read
speed: fast
voice: loaded
where: Laptop B
reads: the index of names in Class Content, Desktop, Documents and Downloads (names, kinds, sizes, dates), and with inside, the words in his notes, Word documents and slides
writes: nothing
needs: []
input:
  type: object
  properties:
    what: {type: string, description: "The name or part of it, in his words: \"pps 8\", \"resume\", \"lab 3 report\", \"rubric assignment 4\""}
    inside: {type: string, description: "Words to find INSIDE his files instead of in their names: \"snowboard boots size\", \"bridge budget cost\", \"investors want\". Searches his notes, Word documents, slides and text files."}
    place: {type: string, enum: [class_content, desktop, documents, downloads], description: "Optional: only this place"}
    open: {type: boolean, description: "Open it on his laptop when there is one clear match (a document, a picture or a folder)"}
  required: []
---
Finds a file or folder by name across everything he has given you: Class Content, Desktop, Documents and Downloads.
It asks an index that is kept current as files change, so the answer is instant and you never have to hunt.

When to use: whenever you need to know where something is or whether he has it, before saying it can't be found and
before Canvas. After work_on found nothing, ask this with the same name: his copy is often in Downloads. With
open: true it opens the one clear match; with several matches it lists them, newest first, and you ask which.

With inside, it reads his files instead of their names: use it whenever the answer to his question could be
something he wrote down (a size, a cost, a number, what someone said, what was decided) and memory doesn't have it,
before you say you don't know and instead of offering to look. Quote what the file says.

When not to use: a piece of course work by its usual name (work_on finds it, opens it and gives the deadline in one
call). What is inside a folder (look). What a document says (read_document).

Cost and speed: no disk and no network; a few milliseconds. Opening adds the app's start, about a second.
