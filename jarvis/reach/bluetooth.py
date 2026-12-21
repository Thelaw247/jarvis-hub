"""His Bluetooth speakers and headphones (v0.28.0, his ask: "connect to my Wonderboom speaker").

Only devices that are already paired with the laptop he is at, and only their audio connection: list them, connect
one, disconnect one. Pairing a new device stays his to do in Windows. The work is done by bt_audio.ps1 in its own
process (Core Audio through a little C#), so a mistake there cannot take Jarvis down. T2: Windows takes a second or
three to connect.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).with_name("bt_audio.ps1")
SETTLE_S, TRIES = 1.0, 4   # after asking, look again a few times: Windows connects in its own time


def ask_windows(action: str, name: str = "", *, run: Callable[..., Any] = subprocess.run) -> dict:
    """One call of the helper. → {"ok": True, "devices": [...]} or {"ok": False, "why": ...}."""
    try:
        # -ExecutionPolicy Bypass applies to this one process only (it lets Windows run our own unsigned script file)
        out = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)],
                  capture_output=True, text=True, timeout=25, env={**os.environ, "JARVIS_BT_ACTION": action, "JARVIS_BT_NAME": name},
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        line = next((ln for ln in reversed((out.stdout or "").splitlines()) if ln.strip().startswith("{")), "")
        return json.loads(line) if line else {"ok": False, "why": ((out.stderr or "no answer").strip().splitlines() or ["no answer"])[-1][:300]}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"ok": False, "why": type(exc).__name__}


def devices(answer: dict) -> dict[str, bool]:
    """device name → connected (a speaker with a microphone shows up as several endpoints: any connected counts)."""
    out: dict[str, bool] = {}
    for d in answer.get("devices") or []:
        name = str(d.get("device") or d.get("name") or "").strip()
        if name:
            out[name] = out.get(name, False) or bool(d.get("connected"))
    return out


def clean(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return [w for w in words if w not in ("my", "the", "to", "a", "speaker", "speakers", "headphones", "headset", "earbuds", "bluetooth", "connect", "disconnect")]


def pick(ask: str, names: list[str]) -> list[str]:
    """Which paired device he means. All of the asked words must be in the name; no words (just "my speaker") and one
    device paired means that one."""
    want = clean(ask)
    if not want:
        return names if len(names) == 1 else []
    return [n for n in names if all(w in re.sub(r"[^a-z0-9]", "", n.lower()) or w in n.lower() for w in want)]


def run(action: str, device: str = "", *, ask: Callable[..., dict] = ask_windows, sleep: Callable[[float], None] = time.sleep) -> dict:
    """→ {"ok", "did"|"why", "devices": {name: connected}}. action: list | connect | disconnect."""
    seen = ask("list")
    if not seen.get("ok"):
        return {"ok": False, "why": f"Windows wouldn't list the Bluetooth devices ({seen.get('why', 'no reason given')}).", "devices": {}}
    known = devices(seen)
    if action == "list":
        return {"ok": True, "did": "listed", "devices": known}
    if action not in ("connect", "disconnect"):
        return {"ok": False, "why": "Use list, connect or disconnect.", "devices": known}
    if not known:
        return {"ok": False, "why": "No Bluetooth speaker or headphones are paired with this laptop. Pairing a new one is done in Windows' Bluetooth settings.", "devices": {}}
    match = pick(device, list(known))
    if len(match) != 1:
        return {"ok": False, "why": ("More than one matches" if match else f"Nothing paired is called \"{device}\"") + ". Paired: " + ", ".join(known) + ".", "devices": known}
    name, want = match[0], action == "connect"
    if known[name] == want:
        return {"ok": True, "did": f"{name} was already {'connected' if want else 'disconnected'}", "devices": known}
    asked = ask(action, name)
    if not asked.get("ok"):
        return {"ok": False, "why": f"Windows refused ({asked.get('why', 'no reason given')}).", "devices": known}
    for _ in range(TRIES):
        sleep(SETTLE_S)
        known = devices(ask("list")) or known
        if known.get(name) == want:
            return {"ok": True, "did": f"{name} is {'connected' if want else 'disconnected'}", "devices": known}
    codes = sorted({int(d.get("hr") or 0) for d in asked.get("devices") or [] if d.get("asked")})
    return {"ok": False, "why": f"I asked Windows to {action} {name}, but it still shows as {'not connected' if want else 'connected'}"
            + (". Is it switched on and in range?" if want else ".") + (f" (codes {codes})" if any(codes) else ""), "devices": known}


def main(argv: list[str]) -> int:
    """`python -m jarvis.reach.bluetooth check`: what this laptop can see, written where Claude can read it."""
    seen = ask_windows("list")
    lines = [f"Bluetooth check · {time.strftime('%A %d %B %Y, %I:%M %p')} · {os.environ.get('COMPUTERNAME', '')}",
             f"helper answered: {'yes' if seen.get('ok') else 'NO: ' + str(seen.get('why'))}"]
    for d in seen.get("devices") or []:
        lines.append(f"  {d.get('device') or '?'} · {d.get('name') or '?'} · {'connected' if d.get('connected') else 'paired, not connected'}")
    if seen.get("ok") and not seen.get("devices"):
        lines.append("  no paired Bluetooth audio devices found")
    hub = Path(os.environ.get("OneDrive") or Path.home() / "OneDrive") / "Documents" / "JarvisHub"
    folder = (hub if hub.is_dir() else Path.cwd()) / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bluetooth-check.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
