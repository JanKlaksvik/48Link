# SPDX-License-Identifier: GPL-3.0-only
"""Identity of the GX-specific Saturnus executable reviewed for the Linux amd64 Snap."""
from hashlib import sha256
import os
from pathlib import Path


GX_ENGINE_SIZE = 3016024
GX_ENGINE_SHA256 = "db0285ecef357ab1101746cef7f2b6fea3a6a1c22ae24aed4dd20a1e51058e6e"
ENGINE_LOCATION = Path("usr/libexec/48link/saturnus")


def snap_runtime():
    return os.environ.get("LINK48_SNAP_RUNTIME") == "1"


def bundled_engine_path():
    root = os.environ.get("SNAP", "")
    return Path(root) / ENGINE_LOCATION if snap_runtime() and os.path.isabs(root) else None


def verified_gx_engine(path):
    if path is None:
        return False
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != GX_ENGINE_SIZE:
            return False
        return os.access(path, os.X_OK) and sha256(path.read_bytes()).hexdigest() == GX_ENGINE_SHA256
    except OSError:
        return False
