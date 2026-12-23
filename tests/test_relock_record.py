"""What the per-phone record says about relocking. Wrong in the safe direction is fine, the other way bricks."""

import threading
from pathlib import Path

import pytest

from deadboot import profiles, recipes
from deadboot.devicestate import DeviceState
from deadboot.runner import Result
from test_reboot_unlock_waits import ScriptedOps, clock  # noqa: F401


def relockable(serial="SER1"):
    st = DeviceState(serial)
    st.record_flash("grapheneos", "avb_custom_key", True, "caiman-install.zip")
    assert st.relock_allowed()[0]
    return st


@pytest.fixture
def graphene():
    return profiles.load_all()[0]["grapheneos"]


def run(ops, step, inputs, profile, state):
    ctx = recipes.Context(recipes.Recipe(name="t", steps=[step]), inputs, ops, profile, set(), state)
    ctx.verified = set(inputs)
    return recipes.run_step(ctx, 0, step)


def test_a_rom_flash_that_stops_halfway(runner, clock, factory_zip, graphene):  # noqa: F811
    st = relockable()
    ops = ScriptedOps(runner, clock, ["bootloader"])
    ops.flash_all = lambda _d, _k: Result(1, "", "FAILED (remote: write error)")
    ok, _ = run(ops, {"action": "flash_all", "package": "{p}"}, {"p": str(factory_zip)}, graphene, st)
    assert not ok and not DeviceState("SER1").relock_allowed()[0]


def test_a_finished_verified_rom_flash(runner, clock, factory_zip, graphene):  # noqa: F811
    from deadboot import hostplatform
    ops = ScriptedOps(runner, clock, ["bootloader"])
    ops.flash_all = lambda _d, _k: Result(0, "", "")
    ok, _ = run(ops, {"action": "flash_all", "package": "{p}"}, {"p": str(factory_zip)}, graphene,
                DeviceState("SER1"))
    assert ok and DeviceState("SER1").relock_allowed()[0]
    assert not list((hostplatform.cache_dir() / "extracted").glob("*"))      # several GB on a real one


@pytest.mark.parametrize("step", [
    {"action": "sideload", "file": "{p}", "accept_unsigned": True},
    {"action": "set_active_slot", "slot": "b"},
    {"action": "flash", "partition": "vbmeta", "image": "{p}"},
])
def test_a_change_on_top_of_the_rom(runner, clock, factory_zip, graphene, step):  # noqa: F811
    st = relockable()
    ops = ScriptedOps(runner, clock, ["bootloader"])
    ops.sideload = lambda *_a: Result(0, "", "")
    assert run(ops, step, {"p": str(factory_zip)}, graphene, st)[0]
    assert not DeviceState("SER1").relock_allowed()[0]


def test_an_add_on_keeps_the_rom_it_sits_on():
    st = relockable()
    st.record_change("MindTheGapps.zip")
    assert st.installed_profile == "grapheneos"
    assert "MindTheGapps.zip" in st.relock_allowed()[1]


def test_lock_step_without_a_record_is_refused(runner, clock):  # noqa: F811
    ops = ScriptedOps(runner, clock, ["bootloader"])
    ok, why = run(ops, {"action": "lock"}, {}, None, None)
    assert not ok and "refused" in why and ops.ran == []


def test_two_jobs_do_not_undo_each_others_record():
    """Each used to save the copy it had read at the start, so the last one to save won."""
    a, b = DeviceState("SER1"), DeviceState("SER1")
    a.record_debloat("com.a", "remove")
    b.record_magisk_flash()
    a.record_debloat("com.b", "disable")
    seen = DeviceState("SER1")
    assert set(seen.debloat_record()) == {"com.a", "com.b"} and seen.data["magisk_since_last_flash"]
    assert not a.relock_allowed()[0]


def test_records_from_many_threads():
    states = [DeviceState("SER1") for _ in range(8)]
    threads = [threading.Thread(target=lambda s=s, i=i: [s.record_debloat(f"p{i}.{n}", "remove") for n in range(10)])
               for i, s in enumerate(states)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(DeviceState("SER1").debloat_record()) == 80


def test_flash_tab_marks_a_rom_unfinished_before_it_starts(window):
    st = relockable("PHONE_A")
    tab = window.tabs_by_name["Flashing & Root"]
    seen = []

    def fails(_ops):
        seen.append(DeviceState("PHONE_A").relock_allowed()[0])
        return Result(1, "", "write error")

    tab.run_ops(fails, "ok", lambda s: s.record_flash("stock", "stock", True, "x"), writes="x.zip")
    assert window.spin(lambda: not window.app.busy)
    assert seen == [False] and not st.relock_allowed()[0]


def test_flash_tab_records_a_recovery_that_was_written_before_the_reboot_failed(window, monkeypatch, tmp_path):
    from deadboot.ops import DeviceOps
    from deadboot.ui.tabs import flash
    st = relockable("PHONE_A")
    img = Path(tmp_path / "vendor_boot.img")
    img.write_bytes(b"VNDRBOOT" + b"\0" * 64)
    monkeypatch.setattr(flash, "pick_file", lambda *_a: str(img))
    monkeypatch.setattr(flash, "typed_confirm", lambda *_a, **_k: True)
    monkeypatch.setattr(DeviceOps, "install_recovery", lambda self, _i: (Result(1, "", "no reboot"), "vendor_boot"))
    window.tabs_by_name["Flashing & Root"].boot_recovery()
    assert window.spin(lambda: not window.app.busy)
    assert not st.relock_allowed()[0]
