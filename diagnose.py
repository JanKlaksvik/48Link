# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Non-destructive local test. Never opens a physical serial port."""
import shutil
import sys
from tempfile import TemporaryDirectory

from PyQt5.QtCore import QCoreApplication

import transport
from core import VERSION, Issue
from i18n import configure_language, translate


def main():
    print(translate("Diagnostic", "48Link {version} · Python {python}").format(
        version=VERSION, python=sys.version.split()[0]))
    ports = ", ".join(transport.ports()) or translate("Diagnostic", "none found")
    print(translate("Diagnostic", "Detected serial ports: {ports}").format(ports=ports))
    exe = shutil.which("kermit")
    if not exe:
        print(translate("Diagnostic", "C-Kermit is missing. Install it with sudo apt install ckermit."))
        return 1
    print(translate("Diagnostic", "C-Kermit executable: {path}").format(path=exe))
    try:
        with TemporaryDirectory(prefix="48link-probe-") as profile, transport.PrivatePTY() as endpoint:
            transport.EmulatorKermit(endpoint, profile)._execute("probe")
    except (OSError, Issue) as exc:
        print(translate("Diagnostic", "C-Kermit diagnostic failed on the virtual serial port.\n{error}").format(
            error=exc))
        return 1
    print(translate("Diagnostic", "C-Kermit accepted the settings on a virtual serial port."))
    print(translate("Diagnostic", "No physical serial port was opened. The cable, calculator, "
                    "and file transfers were not tested."))
    return 0


if __name__ == "__main__":
    app = QCoreApplication(sys.argv)
    configure_language(app)
    sys.exit(main())
