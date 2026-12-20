# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Serialize a session's physical key and LCD requests outside Qt's event loop."""
from queue import Queue
import threading
import time
from concurrent.futures import Future, TimeoutError

from PyQt5.QtCore import QObject, pyqtSignal

from tools.saturnus.private_control import ControlError, PrivateControl


class ControlWorker(QObject):
    completed = pyqtSignal(str, object)
    failed = pyqtSignal(str)

    def __init__(self, sock):
        super().__init__()
        self.client = PrivateControl(sock)
        self._queue = Queue()
        self._stopping = threading.Event()
        self._held_since = {}
        self._last_release = 0.0
        self._thread = threading.Thread(target=self._run, name="48Link calculator control", daemon=True)
        self._thread.start()

    def submit(self, operation, value=None):
        self._queue.put((operation, value))

    def accepts_press(self):
        # Releases and shutdown always have room, even after a burst of input.
        return self._queue.qsize() < 64 and not self._stopping.is_set()

    def stop(self):
        self._stopping.set()
        self.submit("shutdown")

    def program_request(self, op, value, cancelled):
        """Queue a request from the editor-run thread behind all physical key releases."""
        future = Future()
        self.submit("program", (op, value, cancelled, future))
        while self._thread.is_alive() and not self._stopping.is_set():
            try:
                return future.result(timeout=0.1)
            except TimeoutError:
                continue
        raise ControlError("The private calculator control session ended.")

    def _press(self, key):
        if key not in self._held_since:
            # The real GX firmware must see distinct edges, even for a mouse
            # click whose press and release arrive in the same Qt event cycle.
            time.sleep(max(0, self._last_release + 0.07 - time.monotonic()))
            self.client.key_down(key)
            self._held_since[key] = time.monotonic()

    def _release(self, key):
        pressed = self._held_since.pop(key, None)
        if pressed is not None:
            time.sleep(max(0, pressed + 0.075 - time.monotonic()))
            self.client.key_up(key)
            self._last_release = time.monotonic()

    def _tap_sequence(self, keys, cancelled=None):
        for key in keys:
            if self._stopping.is_set() or (cancelled and cancelled.is_set()):
                return
            self._press(key)
            self._release(key)
        self._stopping.wait(0.3)

    def _run(self):
        try:
            while True:
                op, value = self._queue.get()
                result = None
                if op == "shutdown":
                    self.client.shutdown()
                    return
                if op == "program":
                    action, payload, cancelled, future = value
                    try:
                        if action == "check":
                            result = self.client.status(), self.client.screen_state()
                        elif action == "keys":
                            self._tap_sequence(payload, cancelled)
                        else:
                            raise ValueError("Unknown program control request.")
                    except (ControlError, ValueError, OSError) as exc:
                        future.set_exception(exc)
                        raise
                    future.set_result(result)
                    continue
                if op == "status":
                    result = self.client.status()
                elif op == "screen":
                    result = self.client.screen()
                elif op == "down":
                    self._press(value)
                elif op == "up":
                    self._release(value)
                elif op in ("prepare", "return"):
                    self._tap_sequence(value)
                self.completed.emit(op, result)
        except (ControlError, OSError, ValueError) as exc:
            self.failed.emit(str(exc))
        finally:
            self.client.close()
