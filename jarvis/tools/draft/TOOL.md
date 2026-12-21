---
id: draft
name: Draft a file for him
rung: 3
tier: read
speed: fast
voice: "off"
where: Laptop B
reads: the folder the file is meant for, to check nothing by that name is there
writes: only Jarvis's own jobs folder; nothing in his folders until he says yes
needs: []
input:
  type: object
  properties:
    place: {type: string, enum: [class_content, desktop, documents, downloads]}
    path: {type: string, description: "Where it will go inside that place, relative: 'CMPT 142 - Intro to Computer Science for Engineers/Assignments & Labs/Assignment 4/a4q1.py'"}
    content: {type: string, description: "The whole file"}
  required: [place, path, content]
---
Inside a task only. Prepares a new text file and holds it aside. It is checked against his folder straight away: if
a file by that name, or a twin with another ending, is already there, you are told and nothing is drafted. When the
job ends he is told what is ready, and on his one yes every draft goes into place together.

When to use: the job calls for new files (a hand-in, notes, a script, an organiser). Look in the folder first and
read the instructions that live there; draft only what is missing.
When not to use: to change or replace a file that exists (not possible: say what should change instead).
Cost and speed: free, well under a second per file.
