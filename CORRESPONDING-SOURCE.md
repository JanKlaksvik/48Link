# Source for 48Link 0.2.0-beta.4

The local amd64 Snap candidate `48link_0.2.0-beta.4_amd64.snap` pairs with `48Link-0.2.0-beta.4-source.zip`. Check their SHA-256 values together in the release directory. The ZIP contains editable application and reduced GX sources, build and installation scripts, the Snap recipe, upstream patch inputs, the Cargo lockfile, dependency digests, tests, Qt translation sources, manual, artwork, examples, notices and the component inventory. The ROM and saved calculator state stay outside the distribution. Ubuntu package sources and third-party build inputs are inventoried separately. There is no public source endpoint in this local build.

## Rebuild and modify

Extract the ZIP, then work in its `48Link` directory. Use `/usr/bin/python3 -B build.py --source-dir ../out` to create the application source ZIP. Run the application suite with `QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest` on a development system with the test dependencies and local socket access.

For the Snap, follow the [GX toolchain recipe](engine/saturnus-gx-build/README.md) and [local Snap instructions](SNAP.md). The release build uses the native Snapcraft lifecycle on a disposable Ubuntu 26.04 amd64 build tree with `SNAPCRAFT_BUILD_INFO=1 snapcraft pack --destructive-mode`. Use a clean matching build environment. Inspect `snap/manifest.yaml` inside the resulting image for actual Ubuntu package versions. Keep the exact Ubuntu source descriptions, source archives and downstream packaging alongside the release record.

To test a modified application or a compatible replacement Qt library, use a separate copy of the unpacked image. Build the library from its matching Ubuntu source with your changes, replace the corresponding shared library while preserving the SONAME and links, and repack with `snap pack`. Install your local copy on an isolated test system. The application loads Qt dynamically from the package. A modified GX executable also requires updating the verification digests in the editable source as described in the engine instructions.

## Providing source with a future download

For an online binary offer the publisher will use GPLv3 section 6(d). Put clear directions to the exact matching source next to the binary offer and provide equivalent download access at no further charge. Maintain that access for as long as needed for the offer. Keep the revision and architecture, artifact and source hashes, editable sources and build scripts together. Voluntary donations have no bearing on access. [GPLv3 sections 1, 4–6 and 10](https://opensource.org/license/gpl-3.0)

The Snap includes a GX-specific Saturnus engine. Its source and patch inputs, build instructions, selected crate coordinates and hashes, compiler input records, attribution and MIT notices travel with the application source. The separately installed core26 base provides the loader, libc and libgcc_s. For program-specific and staged runtime inputs, see [third-party notices](THIRD-PARTY-NOTICES.md) and the [SPDX inventory](SBOM.spdx.json). Before a public offer, check the exact source delivery, library replacement procedure, accompanying terms and permissions for all supplied inputs.
