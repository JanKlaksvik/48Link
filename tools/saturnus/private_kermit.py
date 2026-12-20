# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Standalone trial diagnostics for the application’s managed PTY transport."""
from transport import EmulatorKermit, PrivatePTY


class PrivateKermit(EmulatorKermit):
    """Record production jobs and enable the trial-only packet and disk probes."""

    def __init__(self, endpoint, jobs_dir, stock_packets=False):
        super().__init__(endpoint, jobs_dir.parent)
        self.jobs_dir = jobs_dir
        self.jobs_dir.mkdir()
        self.stock_packets = stock_packets
        self.observe_partial = False
        self.job_count = 0

    def _run(self, exe, action, script, data, *, pass_fds=()):
        if action == "send" and self.stock_packets:
            script = script.replace("set send packet-length 80\n", "")
        if action == "get" and self.observe_partial:
            # Make the partial file observable during fault injection, even
            # when the default disk buffer would hold the entire object.
            script = "set file output unbuffered 512\n" + script
        self.job_count += 1
        job_file = self.jobs_dir / f"{self.job_count:03d}-{action}.ksc"
        job_file.write_text(script, encoding="ascii")
        received = super()._run(exe, action, script, data, pass_fds=pass_fds)
        if action == "list":
            job_file.with_suffix(".txt").write_bytes(received)
        return received
