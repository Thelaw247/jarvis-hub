---
id: bluetooth
name: Connect his Bluetooth speaker or headphones
rung: 3
tier: read
speed: fast
voice: loaded
where: Laptop B
reads: the names of the Bluetooth audio devices paired with the laptop he is at, and whether each is connected
writes: nothing kept (it connects or disconnects a paired device)
needs: []
input:
  type: object
  properties:
    action: {type: string, enum: [connect, disconnect, list], description: "connect or disconnect one paired device, or list what is paired."}
    device: {type: string, description: "The device as he said it: 'Wonderboom', 'my speaker', 'the AirPods'. Leave out for list."}
  required: [action]
---
Connect or disconnect a Bluetooth speaker or headphones that are already paired with his laptop.

When to use: "connect to my Wonderboom", "connect the speaker", "disconnect my headphones", "which Bluetooth
devices do I have". No need to ask first: connecting a speaker he named changes nothing of his.
When not to use: pairing a device for the first time (he does that in Windows' Bluetooth settings: say so); anything
that is not audio (mouse, keyboard, phone); changing the volume or what is playing.
If the name matches nothing or several, it gives the paired names: pick the one he meant or ask.
If Windows was asked but the device still isn't connected, say so plainly and ask whether it is switched on.
After it runs, one short line ("The Wonderboom is connected, sir.").
Cost and speed: one to four seconds, the time Windows takes to connect. Say a few words first if he is waiting.
