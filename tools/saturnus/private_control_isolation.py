# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Inspect a disposable private Saturnus process and run a same-UID sibling probe."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys


def verify_isolation(pid, parent_socket):
    if parent_socket.getsockname() or parent_socket.getpeername():
        raise RuntimeError("Control unexpectedly has an address")
    if parent_socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
        raise RuntimeError("Control unexpectedly accepts connections")
    # In private mode the only socket held by the engine should be the
    # connected Unix peer. stdin and stdout must refer to the same PTY master.
    fds = Path(f"/proc/{pid}/fd")
    handles = {fd.name: os.readlink(fd) for fd in fds.iterdir()}
    sockets = {fd: value for fd, value in handles.items() if value.startswith("socket:[")}
    if len(sockets) != 1 or handles["0"] != handles["1"] or "ptmx" not in handles["0"]:
        raise RuntimeError(f"Unexpected emulator descriptors: {handles}")
    fd, label = next(iter(sockets.items()))
    local_label = os.readlink(f"/proc/self/fd/{parent_socket.fileno()}")
    unix = Path(f"/proc/{pid}/net/unix").read_text().splitlines()[1:]
    for name in (label, local_label):
        inode = name.removeprefix("socket:[").removesuffix("]")
        fields, = [row.split() for row in unix if row.split()[6] == inode]
        # /proc/net/unix columns: Num, RefCount, Protocol, Flags, Type, St, Inode, [Path].
        if len(fields) != 7 or int(fields[3], 16) or fields[4:6] != ["0001", "03"]:
            raise RuntimeError(f"Expected an unnamed connected Unix stream: {fields}")
    probe = """
import os, sys, json
targets = sys.argv[1:3]
labels = set(sys.argv[3:])
seen = []
for fd in os.listdir("/proc/self/fd"):
    try:
        seen.append(os.readlink("/proc/self/fd/" + fd))
    except FileNotFoundError:
        pass
if labels.intersection(seen):
    sys.exit("Unexpected inherited control descriptor")
errors = []
for target in targets:
    try:
        fd = os.open(target, os.O_RDWR)
    except OSError as exc:
        errors.append(exc.errno)
        continue
    os.close(fd)
    sys.exit("Unexpected access through procfs")
print(json.dumps(errors))
"""
    result = subprocess.run([sys.executable, "-B", "-c", probe, str(fds / fd),
                             f"/proc/{os.getpid()}/fd/{parent_socket.fileno()}", label, local_label],
                            close_fds=False, capture_output=True, text=True, check=True, timeout=5)
    return {"engine_sockets": len(sockets), "named_control_endpoints": 0,
            "same_uid_probe_inherited_control": False,
            "procfs_reopen_errno_child_parent": json.loads(result.stdout)}
