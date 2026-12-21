# Live log (v0.49.0)

A full screen of plain lines for a second screen: one line per hub event, in the order they arrive (the orb's state, what he said, each task step, receipts, windows, approvals). Open the hub at `#/log`, or Controls › Screens › Second screen. Kept in the page's memory only (last 400 lines), never written to disk. Nothing animates.

Scene: `log`. Tests: `tests/e2e/test_second_screen_and_wall.py`.
