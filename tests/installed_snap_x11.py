#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Smoke-test an installed 48link with a visible X11 window on a disposable desktop.

Run as the desktop user on an English, 100% scale, 1440x900 or larger desktop.
Requires xdotool on the test machine. Use --xcb only for the XWayland control.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def request_close(window):
    """Ask an XWayland client to close, as a window manager would."""
    import ctypes as c

    class ClientMessage(c.Structure):
        _fields_ = [("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int),
                    ("display", c.c_void_p), ("window", c.c_ulong), ("message_type", c.c_ulong),
                    ("format", c.c_int), ("data", c.c_long * 5)]

    class XEvent(c.Union):
        _fields_ = [("message", ClientMessage), ("pad", c.c_long * 24)]

    x11 = c.CDLL("libX11.so.6")
    x11.XOpenDisplay.argtypes = [c.c_char_p]
    x11.XOpenDisplay.restype = c.c_void_p
    x11.XInternAtom.argtypes = [c.c_void_p, c.c_char_p, c.c_int]
    x11.XInternAtom.restype = c.c_ulong
    x11.XSendEvent.argtypes = [c.c_void_p, c.c_ulong, c.c_int, c.c_long, c.POINTER(XEvent)]
    x11.XCloseDisplay.argtypes = [c.c_void_p]
    display = x11.XOpenDisplay(None)
    if not display:
        raise RuntimeError("No X display for the close request")
    try:
        protocols = x11.XInternAtom(display, b"WM_PROTOCOLS", True)
        delete = x11.XInternAtom(display, b"WM_DELETE_WINDOW", True)
        event = XEvent()
        event.message = ClientMessage(33, 0, 1, display, window, protocols, 32, (delete, 0, 0, 0, 0))
        if not protocols or not delete or not x11.XSendEvent(display, window, 0, 0, c.byref(event)):
            raise RuntimeError("Failed to request a normal window close")
    finally:
        x11.XCloseDisplay(display)


def run(revision, xcb):
    if not os.environ.get("DISPLAY") or os.geteuid() == 0:
        raise RuntimeError("Run in a disposable desktop session as a regular user")
    if os.environ.get("XDG_SESSION_TYPE") != ("wayland" if xcb else "x11"):
        raise RuntimeError("Unexpected session type")
    if any(k in os.environ for k in ("DBUS_FATAL_WARNINGS", "QT_DEBUG_PLUGINS", "QT_QPA_PLATFORM")):
        raise RuntimeError("Use an unmodified desktop environment")
    if Path("/snap/48link/current").resolve(strict=True).name != revision:
        raise RuntimeError("Wrong installed revision")
    tool = os.environ.get("XDOTOOL", "xdotool")
    def x(*args, search=False):
        p = subprocess.run([tool, *map(str, args)], capture_output=True, text=True, timeout=4)
        if p.returncode and not (search and p.returncode == 1 and not p.stderr):
            raise RuntimeError(f"xdotool {args[0]} failed: {p.stderr[:150]}")
        return p.stdout.strip()

    def matches(title):
        return x("search", "--onlyvisible", "--name", title, search=True).splitlines()

    title = "^48Link.*Calculator Development Studio"
    if matches(title):
        raise RuntimeError("Another main window is open")
    env = os.environ.copy()
    env.pop("XDOTOOL", None)
    if xcb:
        env["QT_QPA_PLATFORM"] = "xcb"
    with subprocess.Popen(["snap", "run", "48link"], env=env) as proc:
        def visible(pattern, pid=None):
            deadline = time.monotonic() + 18
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"process exited before visible {pattern}: rc={proc.returncode}")
                for win in matches(pattern):
                    if int(x("getwindowpid", win)) == (pid or proc.pid):
                        return win
                time.sleep(.2)
            raise TimeoutError("No visible " + pattern)

        try:
            main = visible(title)
            label = Path(f"/proc/{proc.pid}/attr/current").read_text()
            if not label.startswith("snap.48link.48link (enforce)"):
                raise RuntimeError("Not running under the expected enforcing profile")
            geom = dict(re.findall(r"^(WIDTH|HEIGHT)=(\d+)$", x("getwindowgeometry", "--shell", main), re.M))
            print("VISIBLE", x("getwindowname", main), geom, label.strip(), flush=True)
            x("windowactivate", "--sync", main)
            x("mousemove", "--window", main, int(geom["WIDTH"]) - 50, 55, "click", 1)
            dialog = visible("^Getting Started")
            print("RESPONSIVE", x("getwindowname", dialog), flush=True)
            x("windowactivate", "--sync", dialog, "key", "Escape")
            deadline = time.monotonic() + 5
            while dialog in matches("^Getting Started"):
                if time.monotonic() > deadline:
                    raise TimeoutError("Dialog did not close")
                time.sleep(.1)
            if xcb:
                # XTest cannot reliably synthesize a compositor shortcut under Wayland.
                request_close(int(main))
            else:
                x("windowactivate", "--sync", main, "key", "alt+F4")
            if proc.wait(10) != 0 or main in matches(title):
                raise RuntimeError(f"Unclean exit: {proc.returncode}")
            print("PASS visible main window, Help dialog and normal exit 0", flush=True)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--xcb", action="store_true")
    args = parser.parse_args()
    try:
        run(args.revision, args.xcb)
    except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as error:
        sys.exit(f"FAIL {error}")
