"""Who is running on this laptop: the hub, and the background listener (v0.38.0; reworked v0.41.2).

Each holds a small listening socket on 127.0.0.1 for as long as it lives. Nothing is ever said on it; being able
to connect is the whole message, and the system closes it the moment the program ends, however it ends (so there
is no stale lock file). The other program asks by connecting. Standard library only, so the hub can use it without
the voice packages.

v0.41.2: until now the mark was "the port is taken", and asking was "can I take it myself?". That could not tell
"another Jarvis holds it" from "Windows will not give this port to anyone" (it reserves blocks of ports afresh at
every start-up when its virtual machine features are on). On 7 Dec the listener did not come back after a restart
and left no line in its log; a port it was refused would look exactly like that. Now a mark is only "held" when
something answers on it, and each mark has two spare ports for when the first is refused.
"""
from __future__ import annotations

import contextlib
import os
import socket
import threading
from collections.abc import Callable


def _ports(base: int, env: str) -> tuple[int, ...]:
    given = os.environ.get(env)
    return (int(given),) if given else (base, base + 10_000, base + 30_000)


HUB = _ports(8771, "JARVIS_HUB_MARK_PORT")             # a hub with a window and its own voice is open
LISTENER = _ports(8772, "JARVIS_LISTENER_MARK_PORT")   # the background listener is running


WORDS = frozenset({"show", "quit-if-hidden"})   # what a caller may ask a held mark (v0.63.0); anything else is ignored


class Mark:
    """A held mark. Keep it for as long as the mark should stand; close() (or the program ending) lets it go.

    v0.63.0 (21 Dec): a caller may also say one word (WORDS) before hanging up, and `on_word` is called with it:
    "show" brings a hub that is running hidden (warm) to the screen, for the background listener and for the
    desktop shortcut, which no longer starts a second hub. A caller that says nothing is only asking "are you there?"
    as before."""

    def __init__(self, sock: socket.socket, port: int, on_word: Callable[[str], None] | None = None) -> None:
        self.sock, self.port, self.on_word = sock, port, on_word
        threading.Thread(target=self._answer, name=f"jarvis-mark-{port}", daemon=True).start()

    def _answer(self) -> None:
        while True:                      # take each caller and hang up: that someone answered is the message
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return                   # closed
            word = ""
            with contextlib.suppress(OSError, UnicodeDecodeError):
                conn.settimeout(0.3)
                word = conn.recv(32).decode("ascii").strip()
            with contextlib.suppress(OSError):
                conn.close()
            if word in WORDS and self.on_word is not None:
                with contextlib.suppress(Exception):
                    self.on_word(word)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)   # wakes the thread waiting in accept(), so nothing answers after this
        with contextlib.suppress(OSError):
            self.sock.close()


def answers(port: int, timeout: float = 0.3) -> bool:
    """Does something answer on this port right now?"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def ask(ports: int | tuple[int, ...], word: str, timeout: float = 0.3) -> bool:
    """Say one word to whoever holds the mark ("show"). → whether someone took it."""
    for port in _each(ports):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
                s.sendall(word.encode("ascii") + b"\n")
                return True
        except OSError:
            continue
    return False


def _each(ports: int | tuple[int, ...]) -> tuple[int, ...]:
    return (ports,) if isinstance(ports, int) else tuple(ports)


def hold(ports: int | tuple[int, ...], on_word: Callable[[str], None] | None = None) -> Mark | None:
    """Take the mark. None only when another program already holds it. A port the system refuses is passed over
    for the next one; if every port is refused the mark is not taken and nobody is said to hold it."""
    for port in _each(ports):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):   # Windows: nobody else may share it
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("127.0.0.1", port))
            s.listen(8)
        except OSError:
            s.close()
            if answers(port):
                return None              # someone is there: it is held
            continue                     # refused by the system: try the next
        return Mark(s, port, on_word)
    return _NOBODY


def held(ports: int | tuple[int, ...]) -> bool:
    """Is the mark held right now?"""
    return any(answers(port) for port in _each(ports))


class _Nobody(Mark):
    """Every port was refused: the program runs without a mark (better than not running at all)."""

    def __init__(self) -> None:          # noqa: D107 - no socket, no thread
        self.sock, self.port = None, 0   # type: ignore[assignment]

    def close(self) -> None:
        return


_NOBODY = _Nobody()
