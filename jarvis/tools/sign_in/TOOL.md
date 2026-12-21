---
id: sign_in
name: Ask him to sign in to a site
rung: 1
tier: read
speed: fast
voice: loaded
where: Laptop B
reads: nothing
writes: nothing (opens the Jarvis browser's sign-in page in a window he can see)
needs: [browser]
input:
  type: object
  properties:
    site: {type: string, description: "The site's sign-in link, or a known name: canvas, paws, google, crowdmark, github"}
  required: [site]
---
Open a site's sign-in page in a window of its own on Laptop B (the Jarvis browser, nothing but the page), so De Wet
can sign in himself: password, saved passwords and MFA are his, and Jarvis isn't attached to that window. When he
closes it, Jarvis is told and carries on with what he asked.

When to use: he said yes to opening a sign-in window after a tool reported the site needs one, or he says
"log into Canvas for me" / "connect my Google".
When not to use: by yourself when a tool says a sign-in is needed: ask him first, a window opening unasked is an
interruption (his rule, 29 Nov). Never to sign in on his behalf (never type passwords); not when a tool already works.
Cost and speed: instant. Say one line, like "Canvas's sign-in is open; close the window when you're done."
