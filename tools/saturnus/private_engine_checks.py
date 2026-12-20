# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Run the private Saturnus CLI's descriptor, option and no-listening checks on Linux."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import socket
import subprocess
import tempfile
import tty

from private_control import PrivateControl


ROM_SHA256 = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33"


class EngineChecks:
    def __init__(self, engine, rom, directory):
        self.command = [str(engine), "run", "--rom", str(rom), "--model", "48gx"]
        self.directory = directory
        self.results = {}

    def trace(self, name):
        # Even a regression that attempts to create a server cannot actually bind or listen.
        return ["strace", "-f", "-qq", "--kill-on-exit", "-e", "trace=bind,listen",
                "-e", "inject=bind:error=EACCES", "-e", "inject=listen:error=EACCES",
                "-o", str(self.directory / (name + ".trace"))]

    def require_no_listener(self, name):
        trace = (self.directory / (name + ".trace")).read_text()
        if re.search(r"\b(?:bind|listen)\(", trace):
            raise RuntimeError(f"{name}: attempted bind/listen; see {name}.trace")

    def reject(self, name, number, handles=(), options=()):
        command = self.trace(name) + self.command + ["--control-fd", str(number), *options]
        response = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                  pass_fds=handles, timeout=10, cwd=self.directory)
        message = response.stderr.decode("utf-8", errors="replace").strip()
        self.require_no_listener(name)
        if response.returncode <= 0 or not re.search(r"control|(?:inherited|connected) Unix socket", message, re.I):
            raise RuntimeError(f"{name}: expected an explicit rejection, exit {response.returncode}: {message}")
        self.results[name] = {"exit_code": response.returncode, "error": message}

    def invalid_descriptors(self):
        with ExitStack() as files:
            regular = files.enter_context(tempfile.TemporaryFile())
            pipe, write_end = os.pipe()
            files.callback(os.close, pipe)
            files.callback(os.close, write_end)
            stream = files.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            ipv4 = files.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
            files.enter_context(left)
            files.enter_context(right)
            for name, fd in (("regular-file", regular.fileno()), ("pipe", pipe),
                             ("unconnected-stream", stream.fileno()), ("inet-fd", ipv4.fileno()),
                             ("connected-datagram", right.fileno())):
                self.reject(name, fd, (fd,))
            self.reject("stdio-fd", 0)
            self.reject("closed-fd", 1000000)

    def conflicting_options(self):
        with ExitStack() as files:
            host, child = socket.socketpair()
            files.enter_context(host)
            files.enter_context(child)
            for name, args in (("serve", ["--serve"]), ("control-port", ["--control", "4840"]),
                               ("tcp-serial", ["--serial", "tcp:4841"]), ("no-control", ["--no-control"]),
                               ("no-serial", ["--no-serial"]), ("token", ["--token-file", "test-token"]),
                               ("serial-remote", ["--serial-remote"])):
                self.reject(name, child.fileno(), (child.fileno(),), args)

    def working_pair(self, close_while_held=False):
        name = "control-loss-held-key" if close_while_held else "private-pair-with-pty"
        saved = self.directory / (name + ".state")
        # strace follows all emulator threads, from exec through orderly shutdown.
        with ExitStack() as resources:
            master, slave = pty.openpty()
            resources.callback(os.close, master)
            resources.callback(os.close, slave)
            os.fchmod(slave, 0o600)
            tty.setraw(slave)
            left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            resources.enter_context(right)
            resources.enter_context(left)
            command = self.trace(name) + self.command + [
                "--serial", "stdio", "--control-fd", str(right.fileno()), "--save", str(saved)]
            log = resources.enter_context((self.directory / (name + ".log")).open("wb"))
            tracer = subprocess.Popen(command, stdin=master, stdout=master, stderr=log,
                                      pass_fds=(right.fileno(),), cwd=self.directory)
            try:
                right.close()
                with PrivateControl(left, timeout=10) as client:
                    status = client.status()
                    screen = client.screen()
                    if close_while_held:
                        client.key_down("1")
                        # Exit the socket context without keyUp or a shutdown request.
                    else:
                        client.shutdown()
                code = tracer.wait(timeout=15)
            finally:
                if tracer.poll() is None:
                    tracer.kill()
                    tracer.wait()
        self.require_no_listener(name)
        if code or not saved.is_file() or saved.stat().st_size == 0:
            raise RuntimeError(f"Private pair failed to save normally; exit {code}")
        if close_while_held:
            data = saved.read_bytes()
            # Tagged core/src/state.rs: GX v2 saves 9 keyboard-row bytes and ON,
            # then OUT (2), two absent card flags (2), and the machine state (35).
            if data[:11] != b"SATURNUS\x02\x00\x01" or data[-37:-35] != bytes(2):
                raise RuntimeError("Unexpected GX v2 checkpoint layout")
            if data[-49:-39] != bytes(10):
                raise RuntimeError("A key remained held in the saved calculator")
        self.results[name] = {"exit_code": code, "screen": [len(screen[0]), len(screen)],
                              "status": status, "checkpoint_bytes": saved.stat().st_size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--evidence-parent", type=Path, required=True)
    args = parser.parse_args()
    if args.rom.stat().st_size != 524288 or hashlib.sha256(args.rom.read_bytes()).hexdigest() != ROM_SHA256:
        parser.error("Expected a user-supplied packed HP48GX revision R ROM")
    directory = Path(tempfile.mkdtemp(prefix="private-engine-", dir=args.evidence_parent.resolve()))
    print("Evidence:", directory, flush=True)
    checks = EngineChecks(args.engine.resolve(), args.rom.resolve(), directory)
    checks.invalid_descriptors()
    checks.conflicting_options()
    checks.working_pair()
    checks.working_pair(close_while_held=True)
    (directory / "results.json").write_text(json.dumps(checks.results, indent=2) + "\n")
    print(f"Passed {len(checks.results)} subprocess checks; zero bind/listen attempts.")


if __name__ == "__main__":
    main()
