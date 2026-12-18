"""Reboots and unlocks that keep up with the phone (reported on Windows, applies everywhere).

- A phone that is invisible for a moment after a reboot got `adb reboot` while it sat in fastboot.
- `fastboot reboot bootloader` on Windows can report AdbWriteEndpointSync / semaphore timeout as the phone
  drops off USB, which failed the step although the reboot happened.
- Rebooting into the mode the phone is already in passed the wait at once, before the phone went down.
- After `flashing unlock` the next step ran before anyone could answer the prompt on the phone.
- Background polls held the fastboot USB interface while a job needed it.
"""

import threading

import pytest

from deadboot import ops as ops_mod
from deadboot.ops import DeviceOps
from deadboot.runner import BUSY, Command, Result


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class FakeEvent(threading.Event):
    """cancel.wait() advances the fake clock instead of sleeping."""

    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    def wait(self, timeout=None):
        self.clock.now += timeout or 0
        return self.is_set()


class ScriptedOps(DeviceOps):
    """DeviceOps with the phone's mode, getvars and command results scripted."""

    def __init__(self, runner, clock, states, results=None, unlocked=None):
        super().__init__(runner, "SER1", cancel=FakeEvent(clock))
        self.states = list(states)         # successive answers from state(); the last one repeats
        self.results = dict(results or {})  # "fastboot reboot bootloader" -> [Result, ...]
        self.unlocked = list(unlocked or [])
        self.ran: list[str] = []

    def state(self):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def getvar(self, name):
        if name == "unlocked" and self.unlocked:
            return self.unlocked.pop(0) if len(self.unlocked) > 1 else self.unlocked[0]
        return None

    def _exec(self, cmd, wipes=False, on_line=None):
        key = " ".join([cmd.tool] + list(cmd.args))
        self.ran.append(key)
        queue = self.results.get(key)
        return queue.pop(0) if queue else Result(0, "", "")


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(ops_mod.time, "monotonic", c.monotonic)
    return c


def test_invisible_phone_is_waited_for_not_assumed_booted(runner, clock):
    ops = ScriptedOps(runner, clock, [None, None, "bootloader", None, "recovery"])
    r = ops.reboot("recovery")
    assert r.ok
    assert ops.ran == ["fastboot reboot recovery"]          # never adb reboot


def test_phone_that_never_shows_up_fails_clearly(runner, clock):
    ops = ScriptedOps(runner, clock, [None])
    r = ops.reboot("bootloader")
    assert not r.ok and "isn't showing up" in r.err and ops.ran == []


def test_windows_write_error_during_reboot_is_not_a_failure(runner, clock):
    dropped = Result(1, "", "Rebooting into bootloader FAILED (AdbWriteEndpointSync failed: The semaphore "
                            "timeout period has expired. (121))\nfastboot: error: Command failed")
    ops = ScriptedOps(runner, clock, ["bootloader", None, None, "bootloader"],
                      {"fastboot reboot bootloader": [dropped]})
    r = ops.reboot("bootloader")
    assert r.ok and ops.ran == ["fastboot reboot bootloader"]


def test_write_error_with_phone_still_there_retries_once(runner, clock):
    dropped = Result(1, "", "FAILED (AdbWriteEndpointSync failed)")
    ops = ScriptedOps(runner, clock, ["bootloader"] * 15 + [None, "recovery"],
                      {"fastboot reboot recovery": [dropped]})
    r = ops.reboot("recovery")
    assert r.ok and ops.ran == ["fastboot reboot recovery", "fastboot reboot recovery"]


def test_real_failure_still_fails(runner, clock):
    ops = ScriptedOps(runner, clock, ["bootloader"], {"fastboot reboot recovery": [Result(1, "", "FAILED (remote: "
                                                                                           "'unknown command')")]})
    assert not ops.reboot("recovery").ok


def test_same_mode_reboot_waits_for_the_phone_to_go_down(runner, clock):
    # bootloader -> bootloader: the old code saw "bootloader" straight away and moved on.
    ops = ScriptedOps(runner, clock, ["bootloader", "bootloader", "bootloader", None, None, "bootloader"])
    start = clock.now
    assert ops.reboot("bootloader").ok
    assert ops.states == ["bootloader"]                    # every scripted state was consumed
    assert clock.now - start >= ops_mod.SETTLE_S


def test_unlock_waits_for_the_prompt(runner, clock):
    ops = ScriptedOps(runner, clock, ["bootloader"], unlocked=["no", "no", "no", "no", "yes"])
    start = clock.now
    r = ops.unlock()
    assert r.ok and ops.ran == ["fastboot flashing unlock"]
    assert clock.now - start >= 9                           # three 3 s polls before "yes"


def test_unlock_times_out_with_instructions(runner, clock):
    ops = ScriptedOps(runner, clock, ["bootloader"], unlocked=["no"])
    r = ops.unlock()
    assert not r.ok and "Resume" in r.err and "Abandon" in r.err


def test_already_unlocked_skips_the_command(runner, clock):
    ops = ScriptedOps(runner, clock, ["bootloader"], unlocked=["yes"])
    assert ops.unlock().ok and ops.ran == []


def test_lock_waits_too(runner, clock):
    ops = ScriptedOps(runner, clock, ["bootloader"], unlocked=["yes", "yes", "no"])
    assert ops.lock().ok and ops.ran == ["fastboot flashing lock"]


def test_unlock_plan_mentions_the_wait(runner):
    p = DeviceOps(runner, "SER1", planning=True, mode_hint="bootloader")
    p.unlock()
    assert any("confirm the unlock on the phone" in i.text for i in p.plan)


def test_background_fastboot_skips_while_a_job_uses_it(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "_run", lambda cmd, *a: calls.append(cmd.args) or Result(0, "", ""))
    assert runner.run_blocking(Command("fastboot", ["devices"]), background=True).ok
    runner.run_blocking(Command("fastboot", ["flashing", "unlock"], "SER1"))
    skipped = runner.run_blocking(Command("fastboot", ["devices"]), background=True)
    assert skipped.code == BUSY
    assert runner.run_blocking(Command("adb", ["devices"]), background=True).ok     # adb is never held back
    assert calls == [["devices"], ["flashing", "unlock"], ["devices"]]


def test_poller_keeps_fastboot_phone_when_it_skipped_fastboot():
    from types import SimpleNamespace

    from PyQt6.QtCore import QCoreApplication

    from deadboot import parsers
    from deadboot.ui.devicemodel import DeviceModel

    qt = QCoreApplication.instance() or QCoreApplication([])     # kept alive until the end of the test
    app = SimpleNamespace(jobs=SimpleNamespace(run=lambda *a, **k: None))
    m = DeviceModel(app)
    m._poll_done(([parsers.DeviceEntry("SER1", "bootloader", source="fastboot")], True, {"SER1": False}))
    assert m.devices["SER1"].state == "bootloader" and m._userspace == {"SER1": False}
    m._poll_done(([], False, {}))                       # fastboot busy or a slow tick: phone stays listed
    assert "SER1" in m.devices
    m._poll_done(([], True, {"SER1": False}))           # fastboot asked and the phone is gone
    assert "SER1" not in m.devices and m._userspace == {}
    del qt
