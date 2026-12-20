# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Manage one local Saturnus GX process and its persistent calculator profile."""
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from bundled_engine import bundled_engine_path, snap_runtime, verified_gx_engine
from core import Issue
from i18n import translate
from private_session import ControlWorker
from transport import PrivatePTY


ROM_SHA256 = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33"
MARKER = ".48link-saturnus-profile"
SNAPSHOT = "calculator.state"
READY = b"serial bridged on stdio"
PRIVATE_ENGINE = Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus"
CHECKPOINT_MODE = ".48link-calculator-mode.json"


@dataclass(frozen=True)
class EmulatorConfig:
    executable: Path
    rom: Path
    profile: Path
    private: bool = False

    def __post_init__(self):
        for name in ("executable", "rom", "profile"):
            object.__setattr__(self, name, Path(getattr(self, name)).expanduser().absolute())


def snap_common():
    common = os.environ.get("SNAP_USER_COMMON", "")
    if not Path(common).is_absolute():
        raise Issue(translate("Emulator", "The Snap user data directory is unavailable."))
    return Path(common).resolve()


def _check_profile(profile):
    if snap_runtime():
        common = snap_common()
        if common not in profile.resolve().parents:
            raise Issue(translate("Emulator", "The emulator profile must be inside the Snap user data directory."))
    if profile.is_symlink() or (profile.exists() and not profile.is_dir()):
        raise Issue(translate("Emulator", "Select a profile directory."))
    if not profile.exists():
        return
    marker = profile / MARKER
    if marker.is_symlink() or (not marker.exists() and next(profile.iterdir(), None) is not None):
        raise Issue(translate("Emulator", "Select an empty directory or an existing 48Link emulator profile."))
    if marker.exists():
        if not marker.is_file() or marker.stat().st_size > 200 or marker.read_bytes() != _marker_bytes():
            raise Issue(translate("Emulator", "The profile does not match this calculator and ROM."))
        snapshot = profile / SNAPSHOT
        if snapshot.is_symlink() or (snapshot.exists() and not snapshot.is_file()):
            raise Issue(translate("Emulator", "The saved calculator state is not a regular file."))


def _marker_bytes():
    return f"48Link Saturnus profile v1\n48gx\n{ROM_SHA256}\n".encode("ascii")


def _has_checkpoint(directory):
    candidate = directory / SNAPSHOT
    return not candidate.is_symlink() and candidate.is_file() and candidate.stat().st_size > 0


def _recovery_message(directory):
    return translate("Emulator", "An uncommitted calculator state exists in {directory}. "
                     "Preserve a copy and move this session directory out of the profile "
                     "before retrying, or select another profile.").format(directory=directory)


def engine_unavailable():
    if snap_runtime():
        engine = bundled_engine_path()
        if engine is None or not verified_gx_engine(engine):
            return translate("Emulator", "The bundled Saturnus engine provider is missing or failed its integrity check.")
        try:
            snap_common()
        except (Issue, OSError, RuntimeError) as error:
            return str(error)
    return ""


def validate_config(config):
    """Check paths and ROM contents without starting a process or modifying the profile."""
    reason = engine_unavailable()
    if reason:
        raise Issue(reason)
    try:
        if snap_runtime() and (config.executable != bundled_engine_path() or not config.private):
            raise Issue(translate("Emulator", "This Snap uses its bundled Saturnus engine with private control."))
        if not config.executable.is_file() or not os.access(config.executable, os.X_OK):
            raise Issue(translate("Emulator", "Select an executable Saturnus CLI file."))
        if not config.rom.is_file():
            raise Issue(translate("Emulator", "Select the raw HP 48GX revision R ROM file."))
        if (config.rom.stat().st_size != 524288
                or hashlib.sha256(config.rom.read_bytes()).hexdigest() != ROM_SHA256):
            raise Issue(translate("Emulator", "The ROM must match the 524,288-byte HP 48GX revision R image."))
        _check_profile(config.profile)
    except (OSError, RuntimeError) as exc:
        raise Issue(translate("Emulator", "Cannot access the emulator setup: {error}").format(error=exc)) from exc


# ALPHA legends on the GX keyboard, in physical key order (A through X).
_LETTER_KEYS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWX",
                        "a b c d e f mth prg cst var up nxt quote sto eval left down right "
                        "sin cos tan sqrt power inv".split()))


def _transfer_keys(mode):
    # These fixed GX I/O commands consume only their own operands.
    keys = ["3", "enter"]
    for word in ("TRANSIO", "CF" if mode == "ASC" else "SF", "SERVER"):
        if word in ("CF", "SF"):
            keys.extend(["3", "5", "neg", "enter"])
        keys.extend(["alpha", "alpha", *(_LETTER_KEYS[c] for c in word), "enter"])
    return keys


def _server_keys(mode, restored):
    keys = ["wait-idle 60000", "on" if restored else "f", *_transfer_keys(mode)]
    return "\n".join(keys) + "\n"


def _saved_phase(profile, snapshot):
    # The digest ties the sidecar to exactly one atomically published snapshot.
    # Interrupted updates and old stock snapshots are treated conservatively.
    meta = profile / CHECKPOINT_MODE
    try:
        if meta.is_symlink() or not meta.is_file() or meta.stat().st_size > 256:
            return "uncertain"
        value = json.loads(meta.read_text(encoding="ascii"))
        if (isinstance(value, dict) and value.get("phase") == "calculator"
                and value.get("sha256") == hashlib.sha256(snapshot.read_bytes()).hexdigest()):
            return "calculator"
    except (OSError, UnicodeError, ValueError):
        pass
    return "uncertain"


class EmulatorSession(QObject):
    """Direct PTY inheritance keeps serial bytes off Qt's text/log channels.

    Popen supplies the same master descriptor as stdin and stdout; QTimer
    drains nonblocking diagnostics and polls exits without a blocking wait.
    """
    stateChanged = pyqtSignal(str)
    errorOccurred = pyqtSignal(str)
    screenChanged = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = None
        self.mode = "ASC"
        self.endpoint = None
        self.state = "stopped"
        self.last_error = ""
        self._lock_fd = None
        self._work = None
        self._proc = None
        self._checking_version = False
        self._ready = False
        self._restart_mode = None
        self._control = None
        self._phase = ""
        self._screen_pending = False
        self._status_pending = False
        self._pressed = set()
        self._failure = ""
        self._output = b""
        self._deadline = 0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._poll)

    @property
    def active(self):
        return self._lock_fd is not None or self._proc is not None

    @property
    def interactive(self):
        return self._control is not None

    @property
    def keyboard_enabled(self):
        return (self.interactive and self._phase == "calculator"
                and self.state in ("running", "disconnected"))

    def request_screen(self):
        if (self.interactive and self._ready and not self._screen_pending
                and self.state not in ("stopping", "stopped", "error")):
            self._screen_pending = True
            self._control.submit("screen")

    def key_down(self, key):
        if (self.keyboard_enabled and key not in self._pressed
                and self._control.accepts_press()):
            self._pressed.add(key)
            self._control.submit("down", key)

    def key_up(self, key):
        if self.interactive and key in self._pressed:
            self._pressed.remove(key)
            self._control.submit("up", key)

    def release_keys(self):
        for key in tuple(self._pressed):
            self.key_up(key)

    def _state(self, state):
        if self.state != state:
            self.state = state
            self.stateChanged.emit(state)

    def _claim_profile(self):
        profile = self.config.profile
        profile.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock_fd = os.open(profile, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES):
                raise Issue(translate("Emulator", "This emulator profile is already in use.")) from exc
            raise
        _check_profile(profile)
        for previous in profile.glob(".session-*"):
            if not previous.is_symlink() and previous.is_dir() and _has_checkpoint(previous):
                raise Issue(_recovery_message(previous))
        marker = profile / MARKER
        if not marker.exists():
            with marker.open("xb") as f:
                f.write(_marker_bytes())
        self._work = Path(tempfile.mkdtemp(prefix=".session-", dir=profile))

    def start(self, config, mode="ASC"):
        if self.active:
            raise Issue(translate("Emulator", "The emulator session is already active."))
        self.config = config
        self.mode = mode
        self.last_error = self._failure = ""
        self._restart_mode = None
        try:
            self._check_mode(mode)
            validate_config(config)
            self._claim_profile()
            self._checking_version = True
            self._launch([config.executable, "--version"], subprocess.DEVNULL, subprocess.STDOUT, 5)
            self._state("starting")
        except (Issue, OSError) as exc:
            self._end(str(exc))

    @staticmethod
    def _check_mode(mode):
        if mode not in ("ASC", "BIN"):
            raise Issue(translate("Emulator", "Select ASC or BIN for emulator transfers."))

    def _launch(self, argv, input_fd, errors, timeout, extra_fds=()):
        # The emulator inherits the profile's flock so a crashed GUI cannot
        # leave a live writer concurrently accessible to a second instance.
        out = subprocess.PIPE if self._checking_version else input_fd
        self._proc = subprocess.Popen(argv, stdin=input_fd, stdout=out, stderr=errors,
                                      pass_fds=(self._lock_fd, *extra_fds), close_fds=True)
        self._pipe = self._proc.stdout if self._checking_version else self._proc.stderr
        os.set_blocking(self._pipe.fileno(), False)
        self._output = b""
        self._deadline = time.monotonic() + timeout
        self._timer.start()

    def _launch_engine(self):
        self._checking_version = False
        self._ready = False
        profile = self.config.profile
        work = self._work
        snapshot = profile / SNAPSHOT
        argv = [self.config.executable, "run", "--model", "48gx", "--rom", self.config.rom,
                "--serial", "stdio", "--save", work / SNAPSHOT]
        restored = snapshot.exists()
        if restored:
            argv += ["--load", snapshot]
        self.endpoint = PrivatePTY()
        if self.config.private:
            self._phase = _saved_phase(profile, snapshot) if restored else "calculator"
            if not restored:
                keys = work / "boot.keys"
                keys.write_text("wait-idle 60000\nf\n", encoding="ascii")
                argv += ["--keys", keys]
            self._launch_private(argv)
        else:
            keys = work / "server.keys"
            keys.write_text(_server_keys(self.mode, restored), encoding="ascii")
            self._launch([*argv, "--keys", keys], self.endpoint.master, subprocess.PIPE, 35)
        self._state("starting")

    def _launch_private(self, argv):
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._control = ControlWorker(parent)
            self._control.completed.connect(self._control_result, Qt.QueuedConnection)
            self._control.failed.connect(self._control_error, Qt.QueuedConnection)
            self._launch([*argv, "--control-fd", str(child.fileno())], self.endpoint.master,
                         subprocess.PIPE, 35, (child.fileno(),))
        except BaseException:
            if self._control is None:
                parent.close()
            raise
        finally:
            child.close()

    def _control_result(self, op, result):
        if self._control is None or self.sender() is not self._control or self.state == "stopping":
            return
        if op == "status":
            if (result.get("control") != "socketpair" or result.get("model") != "48gx"
                    or result.get("romSha256") != ROM_SHA256 or result.get("running") is not True):
                self._end(translate("Emulator", "The engine did not confirm the private HP48GX control interface."))
                return
            self._ready = True
            self._state("uncertain" if self._phase == "uncertain" else "running")
        elif op == "screen":
            self._screen_pending = False
            self.screenChanged.emit(result)
        elif op == "prepare":
            self._phase = "server"
            self._state("running")
        elif op == "return":
            self._phase = "calculator"
            self._state("disconnected")

    def _control_error(self, reason):
        if self._control is not None and self.sender() is self._control and self.state != "stopping":
            self._end(translate("Emulator", "Private calculator control failed: {reason}").format(reason=reason))

    def _drop_control(self):
        if self._control:
            self._control.stop()
        self._control = None
        self._screen_pending = self._status_pending = False
        self._pressed.clear()

    def claim_program(self):
        """Hold both calculator input and the transfer target until the run worker exits."""
        if not self.keyboard_enabled or self._pressed or not self._ready:
            raise Issue(translate("Emulator", "Return to the idle calculator stack and release all keys first."))
        self.mode = "ASC"
        self.endpoint.cancel_event.clear()
        self._phase = "uncertain"
        self._state("executing")
        return self._control, self.endpoint

    def release_program(self, endpoint, calculator_ready):
        if self.endpoint is endpoint and self.state == "executing":
            self._phase = "calculator" if calculator_ready else "uncertain"
            self._state("disconnected" if calculator_ready else "uncertain")

    def prepare_connection(self, mode):
        self._check_mode(mode)
        if self.interactive:
            if self._phase == "server" and self.state == "running" and self.mode == mode:
                return True
            if not self.keyboard_enabled:
                raise Issue(translate("Emulator", "Return to calculator operation before starting Kermit."))
            self.release_keys()
            self.mode = mode
            self._phase = "uncertain"
            self._state("preparing")
            self._control.submit("prepare", _transfer_keys(mode))
            return False
        if self.state == "running" and mode == self.mode:
            return True
        if self.state not in ("running", "disconnected"):
            raise Issue(translate("Emulator", "Start the emulator before connecting."))
        self._restart_mode = mode
        self._request_stop()
        return False

    def set_connected(self):
        if self.state == "running":
            self._state("connected")

    def set_disconnected(self):
        if self.state in ("running", "connected"):
            if self.interactive:
                self._phase = "calculator"
            self._state("disconnected")

    def connection_failed(self):
        if self.interactive:
            self.release_keys()
            self._phase = "uncertain"
            self._state("uncertain")
        else:
            self.set_disconnected()

    def return_to_calculator(self):
        if self.interactive and self.state == "uncertain":
            self._state("preparing")
            self._control.submit("return", ["on"])

    def stop(self):
        self._restart_mode = None
        if self.active:
            if self.state != "stopping":
                self._request_stop()
        else:
            self._state("stopped")

    def _request_stop(self):
        if self._ready and self._proc is not None and self._proc.poll() is not None:
            self._poll()
            return
        self._deadline = time.monotonic() + 12
        self.release_keys()
        self._state("stopping")
        if self.interactive and self._ready and not self._failure:
            self._control.stop()
        elif self._proc is not None:
            self._proc.terminate()

    def _poll(self):
        try:
            try:
                chunk = os.read(self._pipe.fileno(), 65536)
            except BlockingIOError:
                chunk = b""
            self._output = (self._output + chunk)[-8192:]
            rc = self._proc.poll()
            if rc is not None:
                self._proc = None
                self._pipe.close()
                self._on_exit(rc)
            elif (self.state == "starting" and not self._checking_version and not self._status_pending
                  and READY in self._output.splitlines()):
                if self.interactive:
                    self._status_pending = True
                    self._control.submit("status")
                else:
                    self._ready = True
                    self._state("running")
            elif self.state in ("starting", "stopping") and time.monotonic() >= self._deadline:
                self._failure = translate("Emulator", "The emulator did not respond in time.")
                self._restart_mode = None
                self._proc.kill()
                self._state("stopping")
        except (Issue, OSError) as exc:
            self._end(str(exc))

    def _on_exit(self, rc):
        self._drop_control()
        if self.endpoint is not None:
            self.endpoint.close()
            self.endpoint = None
        if self._failure:
            self._end(self._failure)
            return
        if self.state == "stopping":
            if self._ready:
                if rc:
                    self._end(translate("Emulator", "The emulator could not shut down cleanly."))
                    return
                self._commit()
            if self._restart_mode:
                self.mode = self._restart_mode
                self._restart_mode = None
                self._launch_engine()
            else:
                self._end()
        elif self._checking_version:
            if rc or self._output.strip() != b"saturnus 0.12.1":
                self._end(translate("Emulator", "This target requires the Saturnus 0.12.1 CLI."))
            else:
                self._launch_engine()
        else:
            detail = self._output.decode("utf-8", "replace").strip()[-500:]
            self._end(translate("Emulator", "Saturnus exited unexpectedly (status {code}). {details}")
                      .format(code=rc, details=detail))

    def _commit(self):
        pending = self._work / SNAPSHOT
        if not _has_checkpoint(self._work):
            raise Issue(translate("Emulator", "Saturnus did not save the calculator state."))
        with pending.open("rb") as f:
            os.fsync(f.fileno())
        if self.config.private:
            meta = self._work / CHECKPOINT_MODE
            data = {"sha256": hashlib.sha256(pending.read_bytes()).hexdigest(), "phase": self._phase}
            with meta.open("w", encoding="ascii") as f:
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(meta, self.config.profile / CHECKPOINT_MODE)
        os.replace(pending, self.config.profile / SNAPSHOT)
        os.fsync(self._lock_fd)

    def _end(self, failure=""):
        if self._proc is not None:
            self._failure = failure
            self._restart_mode = None
            self._request_stop()
            return
        self._timer.stop()
        self._drop_control()
        if self.endpoint is not None:
            self.endpoint.close()
            self.endpoint = None
        if self._work is not None:
            try:
                if failure and _has_checkpoint(self._work):
                    failure += "\n" + _recovery_message(self._work)
                else:
                    shutil.rmtree(self._work)
            except OSError as exc:
                failure = (failure + "\n" if failure else "") + str(exc)
            self._work = None
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None
        self._ready = self._checking_version = False
        self.last_error = failure
        self._state("error" if failure else "stopped")
        if failure:
            self.errorOccurred.emit(failure)
