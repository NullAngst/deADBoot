"""A dry run prints the commands that change the phone. It waits for nothing and leaves no trace in the phone's
record: it used to mark the ROM as installed, and with a verified one the real relock was then allowed."""

import pytest

from deadboot import hostplatform, profiles, recipes
from deadboot.devicestate import DeviceState
from deadboot.ops import DeviceOps
from deadboot.runner import Command, Result
from test_reboot_unlock_waits import Clock, FakeEvent


@pytest.fixture
def dry_ops(runner, monkeypatch):
    """Real DeviceOps on a booted phone, in dry-run mode, on a clock that only moves when something waits."""
    from deadboot import ops as ops_mod
    clock = Clock()
    monkeypatch.setattr(ops_mod.time, "monotonic", clock.monotonic)
    runner.dry_run = True
    real = runner.run_blocking
    asked = []

    def run(cmd: Command, *a, **k):
        if cmd.writes:
            return real(cmd, *a, **k)
        asked.append(" ".join([cmd.tool] + list(cmd.args)))
        if cmd.args[:1] == ["devices"]:
            return Result(0, "List of devices attached\nSER1\tdevice\n" if cmd.tool == "adb" else "")
        return Result(1, "", "")

    monkeypatch.setattr(runner, "run_blocking", run)
    lines: list[str] = []
    runner.line.connect(lines.append)
    ops = DeviceOps(runner, "SER1", cancel=FakeEvent(clock))
    ops.lines, ops.clock, ops.asked = lines, clock, asked
    return ops


def commands(ops):
    return [ln.split("$ ", 1)[1] for ln in ops.lines if ln.startswith("[dry-run] $ ")]


def test_nothing_waits_for_a_reboot_that_never_happens(dry_ops):
    start = dry_ops.clock.now
    for step in (lambda: dry_ops.reboot("bootloader"), dry_ops.unlock, lambda: dry_ops.flash("boot", "/x/boot.img"),
                 lambda: dry_ops.reboot("recovery"), lambda: dry_ops.sideload("/x/rom.zip"),
                 lambda: dry_ops.reboot("system")):
        r = step()
        assert r.ok and r.dry
    assert dry_ops.clock.now == start
    assert len(commands(dry_ops)) == 6
    assert dry_ops.state() == "device"


def test_the_phone_is_not_asked_about_a_mode_it_is_not_in(dry_ops):
    """A fastboot getvar to a booted phone waits for a device that never comes."""
    dry_ops.reboot("bootloader")
    dry_ops.asked.clear()
    dry_ops.flash("system", "/x/system.img")
    dry_ops.install_recovery("/x/missing.img")
    assert not any(line.startswith("fastboot getvar") for line in dry_ops.asked)


@pytest.mark.parametrize("name", ["grapheneos-pixel.toml", "lineageos-mindthegapps.toml"])
def test_shipped_flashing_recipes_dry_run_to_the_end(dry_ops, factory_zip, tmp_path, name):
    r = recipes.load(hostplatform.data_resource("recipes") / name)
    image = tmp_path / "vendor_boot.img"
    image.write_bytes(b"VNDRBOOT" + b"\0" * 64)
    inputs = {i["id"]: str(factory_zip if i.get("kind") == "package" else image) for i in r.inputs}
    state = DeviceState("SER1")
    ctx = recipes.Context(r, inputs, dry_ops, profiles.load_all()[0].get(r.rom_profile), set(), state)
    ctx.verified = set(inputs)
    start = dry_ops.clock.now
    for i, step in enumerate(r.steps):
        ok, msg = recipes.run_step(ctx, i, step)
        assert ok, f"step {i + 1} ({step['action']}): {msg}"
    assert dry_ops.clock.now == start
    assert not state.file.exists()
    assert not DeviceState("SER1").relock_allowed()[0]


def test_debloat_dry_run_records_nothing(dry_ops, monkeypatch):
    monkeypatch.setattr(dry_ops, "installed_package_names", lambda: {"com.x"})
    monkeypatch.setattr(dry_ops, "dynamic_protected", set)
    state = DeviceState("SER1")
    assert dry_ops.debloat(["com.x"], "remove", set(), state).done == ["com.x"]
    assert state.debloat_record() == {}


def test_root_and_shizuku_steps_print_their_plan(dry_ops):
    r = recipes.Recipe(name="t", steps=[{"action": "shizuku_setup"}, {"action": "magisk_root"}])
    shown: list[str] = []
    ctx = recipes.Context(r, {}, dry_ops, None, set(), DeviceState("SER1"), log=shown.append)
    for i, step in enumerate(r.steps):
        assert recipes.run_step(ctx, i, step)[0]
    assert any("flash" in line for line in shown)
    assert not DeviceState("SER1").data.get("magisk_since_last_flash")
