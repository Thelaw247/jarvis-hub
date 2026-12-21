---
id: apply_job
name: Put a job's files in place
rung: 3
tier: read
speed: fast
voice: loaded
task: false
where: Laptop B
reads: the drafts a finished job is holding
writes: new text files in Class Content, Desktop, Documents and Downloads (never deletes, never overwrites; undo with files)
needs: []
input:
  type: object
  properties:
    confirmed: {type: boolean, description: "True only after he said yes to putting these files in."}
    job: {type: string, description: "Optional: the task's id. Left out, it is the newest job with files waiting."}
---
A job you thought through has files ready and is holding them aside. This puts them all in his folder at once.

When to use: a finished task said files are ready, and he says yes ("yes", "go ahead", "put them in"): call it with
confirmed true in that same turn. To hear again what is waiting, call it without confirmed.
When not to use: without his yes. One yes covers the whole job; never ask per file.
Cost and speed: free and instant. One call for the whole job.
