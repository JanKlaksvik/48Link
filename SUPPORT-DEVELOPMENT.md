# 48L-019 · Voluntary development support

**48Link 0.2.0-dev** puts **Support Development** in the main window’s Help menu. The dialog displays the approved application icon and explains that every feature is free to use. Contributions are entirely voluntary and support development, maintenance, testing and documentation. Choosing **Close** returns to the application. **Help → About 48Link** shows the version, publisher, project license, location of the legal notices and the route to the support dialog.

## Configuration and browser handoff

The maintainer sets the `donation_url` string in `support.json` before building a release. The source ships with this value:

```json
{"donation_url": ""}
```

Reopening the support dialog reloads the file. A missing, unreadable, malformed or empty setting leaves **Open Donation Page** disabled. A configured address must be an absolute HTTPS URL with a host. Whitespace, embedded credentials and non-web schemes are rejected. Validation runs locally and checks syntax. The maintainer must separately establish that the address belongs to the intended recipient.

When a valid address is set, the dialog displays its hostname. Clicking **Open Donation Page** passes the configured URL to Qt's desktop URL service for the user's default browser. A rejected launch leaves the dialog open with a retry message. The application adds no parameters or identifiers. It receives no payment details or completion callback. There are no startup prompts, donation reminders, advertisements or analytics.

## Package and future Snap metadata

The Debian package installs the configuration beside the reader of that file, at `/usr/share/48link/support.json`. The source ZIP keeps it beside `support.py`. The following local command reads the same configuration and validator:

```sh
/usr/bin/python3 -B build.py --snap-donation
```

With a valid address, the command prints one YAML field named `donation` for a future `snapcraft.yaml`. With the shipped empty setting, it prints nothing and the field can be omitted. This command only writes to standard output. Snapcraft documents the field as a URL string or list of strings. [Snapcraft project file reference](https://ubuntu.com/docs/snapcraft/8/reference/project-file/snapcraft-yaml/#donation)

## Verification

| Check | Observation |
| --- | --- |
| Baseline | All 313 existing tests passed before the change. |
| Help and About | Opening the application in Offline Demo left the support dialog closed. The Help action opened it on request. The About dialog showed version 0.2.0-dev, free access and the Help path. |
| Screenshots | Captured the actual support dialog via the Help action with the shipped empty configuration. Checked the approved icon, explanatory text, disabled donation button and Close button in both desktop themes. |
| Offline behavior | Sent an object in Offline Demo and opened the manual with the configuration missing and Python socket connections blocked. A separate Linux network syscall trace of opening the dialog and dispatching to an in-process Qt test handler recorded zero network calls. |
| Configuration | Regression cases covered malformed JSON, unexpected types, unsupported schemes, relative paths, absent hosts, embedded credentials and whitespace. The dialog rechecked the file when reopened. |
| Browser | With a reserved `.invalid` fixture and a local Qt scheme handler, opening the dialog delivered zero requests. Clicking the enabled button delivered one exact URL. A separate test simulated a rejected browser launch and a successful retry. |
| Packaging | The package check used a disposable fixture to compare the configured URL in Debian, source ZIP and Snapcraft metadata. The delivered builds contain the empty configuration. |
| Regression suite | **324 passed, 0 failed, 0 skipped.** This includes all 313 existing tests, eight support-dialog tests and three packaging/metadata tests. |

The browser handoff was verified locally using test doubles and the real Qt dispatcher. Opening a live provider page will require an approved destination. The shipped configuration contains no donation account or recipient.

[Light theme screenshot](docs/screenshots/support-light.png) · [Dark theme screenshot](docs/screenshots/support-dark.png) · [User manual](manual/en/04-interface.html#support)

## Reproduction

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v test_support test_support_packaging
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B build.py
```

The existing emulator tests require local Unix socket access. Packaging tests use `dpkg-deb` and temporary directories. The two regression modules use reserved offline fixtures in temporary configuration files.

The 48L-019 Debian package and companion source ZIP are retained as private historical build records.

## Files

- Application and configuration: `link48.py`, `support.py`, `support.json`, `translations/48link.ts`.
- Packaging and regression tests: `build.py`, `test_support.py`, `test_support_packaging.py`.
- Documentation: `README.md`, `PLAN.md`, `CHANGELOG.md`, `manual/en/04-interface.html`, this report and its two screenshots in `docs/screenshots/`.
