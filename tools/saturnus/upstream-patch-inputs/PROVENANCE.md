# Inputs for verifying the private-control patch

The five source files in this directory are the original files touched by the 48Link private-control patch against Saturnus v0.12.1. The patch also creates two files. The unchanged upstream copyright and permission text names James Bergamin (2026) and refers to the accompanying AI notice. All seven upstream files were exported byte for byte from the pinned Git object database. `SHA256SUMS` records their original digests. [Pinned upstream source](https://github.com/ractive/saturnus/tree/ab218530aaea10bd4b25ecb3ca60e892d0dd9544) · [LICENSE](LICENSE) · [AI_NOTICE](AI_NOTICE)

The pinned commit is `ab218530aaea10bd4b25ecb3ca60e892d0dd9544` and its tree is `688850e89d510caf46fe8654087fdc7db2e7d9f1`. The two Rust sources implement upstream CLI and control routing. The lockfile and CLI manifest contain dependency metadata. The upstream README describes its own commands and test results; external images, firmware files, ROM-derived databases and manuals referenced there are outside this source subset. Examples in the README describe upstream behavior. The 48Link application requires its own approved engine and a user-supplied ROM.

Run these commands from the 48Link source root. They apply the separate patch to a temporary copy and verify all seven resulting files without invoking Cargo or starting an emulator.

```sh
patch_file="$PWD/tools/saturnus/saturnus-v0.12.1-private-control.patch"
printf '%s  %s\n' 77ef60415b0dd6ade8c6833699b5200a5904f29dc6961fdea4be52ef940194a6 "$patch_file" | sha256sum --check
verify_dir=$(mktemp -d)
cp -a tools/saturnus/upstream-patch-inputs/. "$verify_dir/"
(
    cd "$verify_dir" || exit 1
    sha256sum --check SHA256SUMS &&
        patch --batch --forward --fuzz=0 -p1 < "$patch_file" &&
        sha256sum --check PATCHED.sha256
)
```

The rest of the Rust workspace and its dependencies are required to compile an engine. The full upstream checkout is identified above. The licensing scope of 48Link's changes is recorded in the [project copyright schedule](../../../COPYRIGHT.md); the upstream notices continue to apply to the original material.
