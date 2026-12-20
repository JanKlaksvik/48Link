# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise interrupted-run cleanup and a guest-side replacement in a new private profile."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
from time import monotonic

from PyQt5.QtCore import QCoreApplication
from PyQt5.QtTest import QTest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core import rpl
from emulator import EmulatorConfig, EmulatorSession, PRIVATE_ENGINE, _LETTER_KEYS
from program_runner import ProgramRunner, RunObjects, driver_source, read_receipt
from recovery import RecoveryItem, inspect_run_objects
from transport import EmulatorKermit


def different_directory(session, profile, connect, finish):
    """A same-name, same-value object in HOME must survive a guard for CHILD."""
    names = RunObjects("LRBBBBBB", "LRCCCCCC", "LRDDDDDD", "0192837465ABCDFE0198")
    target = RecoveryItem("LRAAAAAA", "{ HOME CHILD }", "program", "")
    source = rpl(r"\<< 77 \>>")
    link = connect()
    link.send(target.name, source)
    expected = link.get(target.name)
    link.send(names.program, source)
    link.send(names.driver, driver_source(names, (), target))
    finish(link)
    keys = ["alpha", "alpha", *(_LETTER_KEYS[c] for c in names.driver), "enter"]
    session._control.program_request("keys", keys, Event())
    client = EmulatorKermit(session.endpoint, profile)
    error = read_receipt(client.get(names.receipt), names.token)
    assert "Directory changed" in error, error
    client.disconnect()
    QTest.qWait(400)
    link = connect()
    assert link.get(target.name) == expected
    remaining = sorted(row.name for row in link.listing().items)
    assert remaining == ["IOPAR", target.name], remaining
    finish(link)
    return {"expected_directory": target.directory, "actual_directory": "{ HOME }",
            "firmware_refusal": error, "remaining": remaining,
            "preserved_object_sha256": sha256(expected).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", required=True, type=Path)
    parser.add_argument("--engine", type=Path, default=PRIVATE_ENGINE)
    parser.add_argument("--output-parent", required=True, type=Path)
    parser.add_argument("--directory-only", action="store_true")
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="run-recovery-", dir=args.output_parent))
    print(out, flush=True)
    app = QCoreApplication([])
    session = EmulatorSession()
    runner = ProgramRunner(session)
    prompts, errors, successes = [], [], []
    runner.confirmationRequested.connect(prompts.append)
    runner.failed.connect(errors.append)
    runner.finished.connect(lambda: successes.append(True))
    runner.progress.connect(lambda text: print(text, flush=True))
    profile = out / "profile"

    def wait(predicate):
        deadline = monotonic() + 150
        while not predicate():
            app.processEvents()
            QTest.qWait(20)
            if session.state == "error" or monotonic() > deadline:
                raise RuntimeError((session.state, session.last_error, errors))

    def rows():
        status, frame = session._control.program_request("check", None, Event())
        assert status["running"] and frame["displayOn"]
        return frame["rows"]

    def connect():
        assert session.prepare_connection("ASC") is False
        wait(lambda: session.state == "running")
        client = EmulatorKermit(session.endpoint, profile)
        client.listing()
        session.set_connected()
        return client

    def finish(client):
        client.disconnect()
        session.set_disconnected()
        QTest.qWait(400)

    def await_review():
        wait(lambda: prompts or not runner.active)
        assert prompts, errors
        prompts.clear()

    report = {}
    try:
        session.start(EmulatorConfig(args.engine, args.rom, profile, True))
        wait(lambda: session.state == "running")
        QTest.qWait(500)
        if args.directory_only:
            report = different_directory(session, profile, connect, finish)
        else:
            runner.start(rpl(r"\<< 99 'UNWANTED' STO \>>"), (), rows())
            await_review()
            runner.confirm_execution(False)
            wait(lambda: not runner.active)
            assert errors and "declined" in errors.pop() and not successes
            link = connect()
            link.send("LRXXXXXX", rpl(r"\<< 10 \>>"))
            link.send("KEEP", rpl(r"\<< 42 \>>"))
            previous = {name: link.get(name) for name in ("LRXXXXXX", "KEEP")}
            candidates = inspect_run_objects(link)
            print(candidates, flush=True)
            assert not next(i for i in candidates if i.name == "LRXXXXXX").cleanable
            program, = (i for i in candidates if i.role == "program" and i.cleanable)
            driver, = (i for i in candidates if i.role == "driver" and i.cleanable)
            # Simulate a calculator alarm changing this disposable driver after review.
            link.send("MUTATE", rpl("\\<< 123 '" + driver.name + "' STO \\>>"))
            finish(link)
            runner.start_cleanup(program, rows(), approved=True)
            await_review()
            runner.confirm_execution(True, rows())
            wait(lambda: not runner.active)
            assert successes == [True] and not errors, (successes, errors)
            link = connect()
            names = [i.name for i in link.listing().items]
            assert program.name not in names and driver.name in names and "UNWANTED" not in names
            report["removed"] = program.name
            finish(link)
            runner.start_cleanup(driver, rows(), approved=True)
            await_review()
            # Test-only out-of-band fault between transfer and dispatch. The application
            # never injects these keys and its GUI keyboard remains locked throughout.
            keys = ["alpha", "alpha", *(_LETTER_KEYS[c] for c in "MUTATE"), "enter"]
            session._control.program_request("keys", keys, Event())
            QTest.qWait(350)
            runner.confirm_execution(True, rows())
            wait(lambda: not runner.active)
            assert len(errors) == 1 and "Object changed" in errors[0] and successes == [True], (errors, successes)
            link = connect()
            names = sorted(i.name for i in link.listing().items)
            assert names == sorted(("LRXXXXXX", "KEEP", driver.name, "MUTATE", "IOPAR")), names
            assert link.get(driver.name).splitlines()[1].strip() in (b"123", b"123.")
            assert not next(i for i in inspect_run_objects(link) if i.name == driver.name).cleanable
            for name, data in previous.items():
                assert link.get(name) == data
            report.update(replaced_object=driver.name, firmware_refusal=errors[0], final_objects=names,
                          preserved={n:sha256(b).hexdigest() for n,b in previous.items()},
                          source_side_effect_absent=True)
            finish(link)
    finally:
        session.stop()
        wait(lambda: session.state in ("stopped", "error"))
    report["shutdown"] = session.state
    print(json.dumps(report, indent=2), flush=True)
    (out / "results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
