#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Test helper. Does not implement Kermit; it verifies a job at the process boundary."""
from pathlib import Path
import sys

assert sys.argv[1:] == ["-Y", "-C", "take job.ksc,exit 1"]
lines = Path("job.ksc").read_text().splitlines()
assert "set line /dev/ttyUSB1" in lines and "set speed 9600" in lines
complete = lines.index("echo 48LINK_JOB_COMPLETE")
action, on_failure = lines[complete - 2:complete]
assert lines[complete + 1] == "exit 0"
assert on_failure == ("if fail goto send_failed" if action.startswith("send ") else "if fail exit 1")
payload = b"HPHP48-R" + bytes(range(256))
if action == "remote directory > index.dat":
    Path("index.dat").write_bytes(b"Z 256.5 String 1025\r\n")
elif action == "get Z result.dat":
    Path("result.dat").write_bytes(payload)
elif action == "send payload.dat TEST":
    assert Path("payload.dat").read_bytes() == payload
else:
    assert action == "finish"
print("48LINK_JOB_COMPLETE")
