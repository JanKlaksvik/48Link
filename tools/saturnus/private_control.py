# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Blocking client for one inherited Saturnus control socket. Use from a worker."""
import json
import math
import re
import socket
import threading
import time


class ControlError(Exception):
    """Saturnus rejected a command, or the private control session ended."""


# Native 131 x 64 rows, envelope and status fit comfortably within this bound.
MAX_REPLY = 32 * 1024
LCD_ROW = re.compile(r"[.#]{131}")


class PrivateControl:
    """Own the parent end of a connected, unnamed Unix socket pair."""

    def __init__(self, sock, timeout=5.0):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be positive and finite.")
        if (sock.family != socket.AF_UNIX
                or sock.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_STREAM
                or sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
                or sock.getsockname() or sock.getpeername()):
            raise ValueError("Control requires a connected, unnamed Unix stream socket.")
        sock.set_inheritable(False)
        self._socket = sock
        self._timeout = timeout
        self._lock = threading.Lock()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._socket.close()

    def _request(self, op, **fields):
        request = json.dumps({"op": op, **fields}, separators=(",", ":")).encode("ascii") + b"\n"
        with self._lock:
            try:
                deadline = time.monotonic() + self._timeout
                self._socket.settimeout(self._timeout)
                self._socket.sendall(request)
                frame = bytearray()
                while not frame.endswith(b"\n"):
                    if len(frame) >= MAX_REPLY:
                        raise ValueError("Oversized reply")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Reply deadline exceeded")
                    self._socket.settimeout(remaining)
                    chunk = self._socket.recv(min(4096, MAX_REPLY - len(frame)))
                    if not chunk:
                        raise EOFError("Control channel closed by emulator")
                    frame.extend(chunk)
                    if b"\n" in frame[:-1]:
                        raise ValueError("Unexpected extra reply")
                reply = json.loads(frame.decode("utf-8"))
                if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
                    raise ValueError("Invalid reply envelope")
                if not reply["ok"]:
                    if not isinstance(reply.get("error"), str):
                        raise ValueError("Invalid error reply")
                    raise ControlError(reply["error"])
                return reply["result"]
            except (OSError, EOFError, ValueError, KeyError, RecursionError) as exc:
                # A timed-out key may already have taken effect. Replaying it is unsafe.
                self.close()
                raise ControlError(f"Private control session ended: {exc}") from exc

    def status(self):
        value = self._request("status")
        if not isinstance(value, dict):
            self.close()
            raise ControlError("Invalid emulator status.")
        return value

    def screen_state(self):
        result = self._request("screen")
        rows = result.get("rows") if isinstance(result, dict) else None
        if (not isinstance(rows, list) or len(rows) != 64
                or not all(isinstance(row, str) and LCD_ROW.fullmatch(row) for row in rows)):
            self.close()
            raise ControlError("Invalid 131 x 64 GX display.")
        return result

    def screen(self):
        return self.screen_state()["rows"]

    def _key(self, op, key):
        if not isinstance(key, str) or not key.isascii() or not 1 <= len(key) <= 32:
            raise ValueError("Invalid physical key name.")
        self._request(op, key=key)

    def key_down(self, key):
        self._key("keyDown", key)

    def key_up(self, key):
        self._key("keyUp", key)

    def shutdown(self):
        """Acknowledge the shutdown request. Wait for child exit to verify its save."""
        try:
            self._request("shutdown")
        finally:
            self.close()
