"""A job goes to the phone that was confirmed, one flash or recipe runs per phone, and the window survives a
phone that is gone by the time its job ends."""

from pathlib import Path

from deadboot import packages
from deadboot.devicestate import DeviceState
from deadboot.runner import Result
from deadboot.ui.tabs import apps, flash
from deadboot.ui.tabs.files import QueueItem


def drops_off_while_confirming(win):
    """A confirmation during which phone A disconnects, so the list moves on to phone B."""
    def confirm(_parent, _dev, *_a, **_k):
        win.app.current = win.phone_b
        return True
    return confirm


def test_uninstall_goes_to_the_confirmed_phone(window, monkeypatch):
    monkeypatch.setattr(apps, "confirm_device", drops_off_while_confirming(window))
    page = window.tabs_by_name["Apps"].installed
    monkeypatch.setattr(page, "selected", lambda: ["com.x"])
    page.uninstall()
    assert window.spin(lambda: any("uninstall" in line for _s, line in window.ran))
    assert {s for s, line in window.ran if "uninstall" in line} == {"PHONE_A"}


def test_flash_is_refused_when_the_confirmed_phone_is_gone(window, monkeypatch):
    monkeypatch.setattr(flash, "typed_confirm", drops_off_while_confirming(window))
    tab = window.tabs_by_name["Flashing & Root"]
    window.phone_a.state = window.phone_b.state = "bootloader"
    tab.set_slot("b")
    window.spin()
    assert not any("set-active" in line for _s, line in window.ran)
    assert any("went away" in text for text in window.said)


def test_flash_that_ends_with_the_phone_gone_is_still_recorded(window):
    """After a sideload the phone is off USB for a while. The record used to be looked up through the selected
    phone, which was None by then: the window closed with the flash unrecorded."""
    tab = window.tabs_by_name["Flashing & Root"]
    tab.pkg = packages.PackageInfo(Path("/x/rom.zip"), kind=packages.OTA_PAYLOAD)

    def sideload(_ops):
        window.app.current = None
        return Result(0, "", "")

    tab.run_ops(sideload, "ok", tab.rom_recorder(), writes="rom.zip")
    assert window.spin(lambda: not window.app.busy)
    assert DeviceState("PHONE_A").data["last_flash"]["what"] == "rom.zip"


def test_one_flashing_job_per_phone(window):
    import threading
    tab = window.tabs_by_name["Flashing & Root"]
    gate, started = threading.Event(), []

    def slow(_ops):
        started.append(1)
        gate.wait(5)
        return Result(0, "", "")

    tab.run_ops(slow, "ok", what="Flashing x.zip")
    tab.run_ops(slow, "ok")
    window.spin(lambda: started)
    assert any("Flashing x.zip is still running" in text for text in window.said)
    gate.set()
    assert window.spin(lambda: not window.app.busy)
    assert started == [1]


def test_a_failed_job_frees_the_phone(window):
    tab = window.tabs_by_name["Flashing & Root"]

    def boom(_ops):
        raise RuntimeError("no script in the package")

    tab.run_ops(boom, "ok")
    assert window.spin(lambda: not window.app.busy)


def test_closing_during_a_flash_asks_first(window, monkeypatch):
    from PyQt6.QtGui import QCloseEvent
    from deadboot.ui import mainwindow
    asked = []
    monkeypatch.setattr(mainwindow, "ask", lambda _p, _t, text: asked.append(text) or False)
    window.app.busy["PHONE_A"] = "Flashing rom.zip"
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted() and "Flashing rom.zip" in asked[0]


def test_queued_files_stay_with_their_phone(window, tmp_path):
    tab = window.tabs_by_name["Files"]
    tab.queue += [QueueItem("pull", "/sdcard/a", str(tmp_path / "a"), None, "PHONE_A")]
    window.app.current = window.phone_b
    tab.run_queue()
    window.spin(lambda: tab.running is None)
    assert {s for s, line in window.ran if "pull" in line} == {"PHONE_A"}


def test_root_steps_start_over_for_another_phone(window):
    from deadboot import magisk
    tab = window.tabs_by_name["Flashing & Root"]
    tab.build = magisk.BuildInfo.from_props({"ro.build.id": "AP4A.250105.002"})
    tab.root_part = "init_boot"
    window.select(None)                     # rebooting: same phone, nothing forgotten
    window.select(window.phone_a)
    assert tab.root_part == "init_boot"
    window.select(window.phone_b)
    assert tab.build is None and tab.root_part is None


def test_heimdall_confirmation_never_names_the_selected_phone(window, monkeypatch):
    tab = window.tabs_by_name["Flashing & Root"]
    named = []
    monkeypatch.setattr(flash, "pick_file", lambda *_a: "/x/recovery.img")
    monkeypatch.setattr(flash, "typed_confirm", lambda _p, dev, *_a: named.append(dev.confirm_name) or False)
    tab.h_part.setText("RECOVERY")
    tab.heimdall_flash()
    assert named == ["SAMSUNG"]


def test_a_verification_never_carries_over_to_another_package(window, tmp_path, monkeypatch):
    from deadboot import downloads
    tab = window.tabs_by_name["Flashing & Root"]
    first, second = tmp_path / "a.zip", tmp_path / "b.zip"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    tab.pkg = packages.PackageInfo(first)
    tab.hash_edit.setText(downloads.sha256_file(first))
    tab.verify()
    tab.pkg = packages.PackageInfo(second)          # picked while the first one was still being hashed
    window.spin()
    assert tab.verification == "unverified"
