"""Reconstruct selected registry metadata in a user's private build kit."""
import json
from pathlib import Path
from urllib.request import urlopen


REGISTRY = "index.crates.io-1949cf8c6b5b557f"


def prefix(name):
    if len(name) < 3:
        return str(len(name))
    if len(name) == 3:
        return "3/" + name[0]
    return name[:2] + "/" + name[2:4]


def read_index(lock, origin=None):
    """Use a local Cargo sparse cache, or the official public index on explicit fetch."""
    wanted = {}
    for package in lock["package"]:
        if "checksum" in package:
            wanted.setdefault(package["name"], {})[package["version"]] = package["checksum"]
    selected = {}
    for name, checks in wanted.items():
        relative = f"{prefix(name)}/{name}"
        if origin is None:
            with urlopen(f"https://index.crates.io/{relative}", timeout=45) as response:
                lines = response.read().splitlines()
        else:
            fields = (Path(origin) / ".cache" / relative).read_bytes()[5:].split(b"\0")
            lines = fields[2:-1:2]
        facts = {}
        for data in lines:
            item = json.loads(data)
            version = item["vers"]
            if version not in checks:
                continue
            if item["name"] != name or item["cksum"] != checks[version]:
                raise ValueError(f"Unexpected registry checksum for {name} {version}")
            keys = ("name", "vers", "deps", "cksum", "features", "features2",
                    "yanked", "rust_version", "v", "links")
            facts[version] = {key: item[key] for key in keys if key in item}
        if set(facts) != set(checks):
            raise ValueError(f"Missing pinned registry record for {name}")
        selected[name] = [facts[version] for version in checks]
    return selected
