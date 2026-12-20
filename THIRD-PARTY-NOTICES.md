# 48Link third-party notices

48Link – Calculator Development Studio 0.2.0-beta.3 is a private project owned by Jan Olsen. The project grant and its scope appear in the [copyright schedule](COPYRIGHT.md). This notice identifies third-party material in the source and Debian packages and the software used to run them.

## Material included in the packages

**Saturnus v0.12.1.** Copyright (c) 2026 James Bergamin. The source archive includes two recorded HP48GX directory listings and upstream code context in the local private-control patch. These portions retain the upstream MIT grant, its conditions and warranty disclaimer. Saturnus also supplies a notice on AI contributions under human supervision. Both texts accompany this document verbatim in source and installed packages. The upstream tag resolves to commit `ab218530aaea10bd4b25ecb3ca60e892d0dd9544`. [MIT license](notices/saturnus/LICENSE) · [AI notice](notices/saturnus/AI_NOTICE) · [Tagged source](https://github.com/ractive/saturnus/tree/ab218530aaea10bd4b25ecb3ca60e892d0dd9544)

**48Link private-control additions.** Jan Olsen has approved MIT for the original additions he controls. Recipients can reproduce the seven-file patch against the included upstream source subset. The 48Link application remains GPL-3.0-only for the material its publisher can license. [Permission notice](notices/saturnus/48LINK-MODIFICATIONS.md)

**Bundled Saturnus GX runtime (amd64 Snap).** The reduced source retains the upstream MIT license and AI notice and includes the scoped MIT notice for the original 48Link changes. Its Rust crates, compiler-provided libraries and startup objects retain their individual terms. The Snap and source ZIP include the engine’s `notices/saturnus-gx/` directory, with per-component copyright texts and the digest inventory. The core26 base supplies the loader, libc and libgcc_s.

**X.Org locale and Compose data (amd64 Snap).** The candidate ships the `usr/share/X11/locale` files from Ubuntu’s `libx11-data` package, version `2:1.8.13-1ubuntu0.1`. Qt uses the locale tables to compose characters. The original files retain their attribution. The package’s full copyright notice, including contributor-specific grants and disclaimers, is available inside the Snap at `$SNAP/usr/share/doc/libx11-data/copyright`.

**GNU GPL text.** The license document bears the Free Software Foundation’s 2007 copyright and its permission to distribute verbatim copies. The project’s choice of version 3 only is stated in the copyright schedule and the application notices. [Full license](LICENSE)

**Application icon.** The approved reference image was generated using ChatGPT under the direction of Jan Olsen. The vector adaptation in `packaging/48link.svg` is the preferred editable form. Its PNG derivatives are 32, 48, 64, 128, 256 and 512 pixels square. The 512-pixel version is stored as `snap/gui/icon.png` in the source. No original HP logo was intentionally used. The project claims no exclusive copyright protection for AI-generated material.

The owner identifies OpenAI’s Europe Terms of Use dated 16 January 2026 for the reference image. Under the Content section, OpenAI assigns to the user whatever rights OpenAI has in the output, to the extent applicable law permits. The user remains responsible for input permissions. Similar output can be generated for others. This allocation does not convey another party’s rights. The project licence covers Jan Olsen’s rights in the artwork and adaptations. [OpenAI Europe Terms of Use](https://openai.com/policies/eu-terms-of-use/)

**HP48GX reference and examples.** The command database cites HP’s *HP 48G Series Advanced User’s Reference Manual* and *HP 48G Series User’s Guide* for source facts. Project explanations and worked examples identify the corresponding commands and stack operations. HP manuals, original calculator artwork and firmware are outside the distribution. Users supply their own lawfully obtained ROM for emulation. 48Link is not affiliated with or endorsed by HP.

## Software staged in the Snap

The amd64 Snap bundles C-Kermit from Ubuntu’s unmodified `ckermit` package version `416~beta12-3`. Its full BSD three-clause conditions and attributions accompany it in `$SNAP/usr/share/doc/ckermit/copyright`. 48Link invokes the program as a separate process. The Snap also includes CPython, PyQt5, SIP, Qt libraries and platform plugins, DejaVu fonts and desktop dependencies. Package-specific terms are under `$SNAP/usr/share/doc/` with shared texts under `$SNAP/usr/share/common-licenses/`. See the component inventory and matching source directions for the exact inputs. The core26 base is supplied separately by snapd.

## Workspace and Debian dependencies

The workspace and Debian installations rely on system packages and an optional user-supplied engine. The local Snap stages its own runtime components. Consult the license notices shipped with its staged files and its build-specific inventory. The versions below identify the assessed development environment. The operating system’s package copyright files identify downstream changes, file-specific terms and attribution.

| Component | Terms and distribution role |
| --- | --- |
| CPython 3.14.4 | PSF and historical Python terms apply, with additional component-specific notices. The interpreter and standard library are provided by the system. [Python license and notices](https://docs.python.org/3/license.html) |
| PyQt5 5.15.11 and PyQt5-sip 12.17.2 | The open-source PyQt5 bindings carry the GNU GPL version 3. The separate SIP runtime carries BSD-2-Clause terms. No commercial Riverbank license is claimed. Refer to the installed `python3-pyqt5` and `python3-pyqt5.sip` copyright files for individual stanzas. [Riverbank licensing](https://www.riverbankcomputing.com/software/pyqt/intro) |
| Qt 5.15.18 | The installed QtBase and QtSvg packages include LGPLv3 options and component-specific terms. A release carrying Qt libraries or platform plugins must identify the terms, preferred sources and replacement or relinking obligations for the exact files conveyed. [Qt 5 licensing](https://doc.qt.io/archives/qt-5.15/licensing.html) |
| C-Kermit 10.0.416 Beta.12 | The system provides this program for the workspace and Debian installations. Its BSD-3-Clause notice credits the Trustees of Columbia University and other contributors. Retain the copyright, terms and disclaimer if distributing its bytes. [C-Kermit project](https://www.kermitproject.org/ckermit.html) |
| Fonts and desktop components | The application uses system fonts. The assessed environment included Ubuntu/Ubuntu Sans (Ubuntu Font Licence), DejaVu (Bitstream Vera and applicable additional terms) and Noto (SIL Open Font License 1.1). Fonts and desktop themes are supplied by the system. |
| Saturnus emulator | The original upstream CLI and the earlier full private-control CLI remain separate from the Snap. Each executable includes compressed reference data, typing tables and linked runtime material. Permission to distribute the engine source under MIT does not by itself clear every embedded data set or satisfy the obligations of all linked runtimes. Any release that includes an engine needs a binary-specific rights and source review. |

The SBOM records the scope and versions of components examined. The corresponding-source information describes how to match sources and notices to distributed builds. [SPDX inventory](SBOM.spdx.json) · [Corresponding source](CORRESPONDING-SOURCE.md)
