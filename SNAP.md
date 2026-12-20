# Local 48Link Snap

The local 48L-023 candidate is named `48link`, version `0.2.0-beta.4`, for the intended `latest/beta` channel. It is a strict, development-grade amd64 package for Ubuntu 24.04 and 26.04 with snapd and the core26 base. It carries no public revision or Store assertion. [Beta release notes](CHANGELOG.md)

## Build

The matching source ZIP includes the editable GX engine, the original private-control patch and its verified upstream inputs. From a clean extraction, use the pinned build instructions in `engine/saturnus-gx-build/`. On the matching Ubuntu amd64 toolchain, point the build at the verified package and registry inputs. Keep your ROM outside the build tree. No ROM is used to compile the engine.

```sh
python3 engine/saturnus-gx-build/build.py /path/to/verified-build-kit /tmp/gx-release
install -Dm755 /tmp/gx-release/saturnus engine/prebuilt/amd64/saturnus
snapcraft pack
```

The build accepts the reviewed engine only. It embeds it at `$SNAP/usr/libexec/48link/saturnus`. The two independent clean builds of the amd64 executable produced SHA-256 `db0285ecef357ab1101746cef7f2b6fea3a6a1c22ae24aed4dd20a1e51058e6e`. End users can run the packaged engine immediately after supplying the ROM.

## Test a supplied candidate

This candidate keeps strict confinement and adds the [desktop-legacy interface](https://snapcraft.io/docs/reference/interfaces/desktop-legacy-interface/). It gives Qt access to desktop accessibility and input services, including the AT-SPI bus advertised by X11. The interface also grants access to other legacy desktop methods. Check the connection in the output below. Disconnecting it can bring back the X11 startup failure.

Use an isolated Ubuntu test system. Sideloading a second local file with the same name updates that installation. Keep working installations separate. Compare the file's SHA-256 with its release record first. The local installation flag allows an unsigned file and retains the declared strict confinement.

```sh
sudo snap install --dangerous ./48link_0.2.0-beta.4_amd64.snap
snap connections 48link
snap run 48link --check
snap run 48link
```

The diagnostic uses a virtual port. The application stores preferences under revision-specific `SNAP_USER_DATA` and programs, backups and profiles in `SNAP_USER_COMMON`. The Offline Demo needs no calculator or ROM. For physical use, check the adapter's slot with `snap interface serial-port`. Follow the [physical connection guide](manual/en/05-physical-calculator.html#snap) for this instance and the [occasional Refresh warning](manual/en/05-physical-calculator.html#refresh-warning).

### Check the installed X11 window

On a disposable English desktop at 100% scaling, install the test tool `xdotool` in the guest. Close any existing 48Link window. Run the following as the desktop user from the matching source directory. On a Wayland desktop add `--xcb` to test XWayland separately. The test opens Help, dismisses it and checks for a clean process exit.

```sh
python3 tests/installed_snap_x11.py --revision "$(readlink /snap/48link/current)"
```

## Start the emulator

Select **HP48GX Emulator → Emulator Setup**, then choose your lawfully obtained 524,288-byte revision R image in a readable location, such as Documents. The home plug provides access to ordinary files in your home directory. Setup checks the image fingerprint. The engine is selected automatically. Choose a fresh profile in the Snap’s common user data directory, then **Start Emulator → Show Calculator**. Keep the profile to preserve the calculator’s memory across sessions and revisions. The editor and Test Manager use the same packaged executable. The Test Manager starts its own disposable profiles.

The PTY carries Kermit bytes. A separate inherited Unix socket pair carries LCD, keyboard and control messages. Neither requires a listener or a network plug. The GX build omits the upstream multi-model command library and generic text-typing shortcuts. 48Link sends physical key events and supplies its own offline command browser. Its GX emulation reads the user's ROM directly.

## Notices and source

The application notices are under `$SNAP/usr/share/doc/48link/` inside the mounted package. Ubuntu runtime components have their own licensing obligations. The application source ZIP supplies the editable project and packaging inputs. Before offering a binary publicly, the publisher must also make the corresponding sources and notices for the actual staged components available as their licenses require. [Corresponding-source procedure](CORRESPONDING-SOURCE.md)
