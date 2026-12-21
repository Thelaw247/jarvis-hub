---
id: look
name: Look inside his folders
rung: 1
tier: read
speed: fast
voice: loaded
where: Laptop B
reads: the names, sizes and dates of what is in Class Content, Desktop, Documents and Downloads (and the names inside a zip); never a file's contents
writes: nothing
needs: []
input:
  type: object
  properties:
    where: {type: string, description: "The folder, in his words: a course and what in it (\"cmpt 142 assignment 4\", \"ge 132 lectures\"), or one of his places (\"downloads\", \"documents/resumes\")"}
    find: {type: string, description: "Optional: only show things whose name has these words, searched all the way down (\"rubric\", \"submission\", \"solution\")"}
  required: [where]
---
Shows what is really in a folder of his: every file and subfolder up to three levels down, with kind, size and when
it last changed, plus the names inside any zip. Read-only and quick.

When to use: BEFORE anything that depends on what he has. He says "check", "look in", "what's in", "open the
folder for", "make the files for", "set up", "organise"; or you are about to create, move or rename something; or
you are about to tell him something isn't there. Look first, then read the instructions that live there (an
assignment PDF, a rubric, a README) with read_document, and only then decide. It is how you avoid making a file or
an organiser that already exists, and how you answer from his folder instead of sending him to Canvas.
When not to use: to open something for him to see (work_on, open_app); to read a file's contents (read_document);
for what is on Canvas and not in his folders (canvas_find, and only after looking here).
Cost and speed: free, well under a second. Use it as often as you need; two looks are better than one wrong guess.
