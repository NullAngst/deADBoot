"""The Root section's steps with the phone in the mode the step before leaves it in.

Reported from a Pixel 6 Pro on Windows: step 5 pulled a good patched image, and step 6 stayed greyed out. It only
lit up in the bootloader, step 5 needs the phone booted, and nothing said to reboot in between."""

import pytest

from deadboot import magisk
from deadboot import ops as ops_mod
from deadboot.devicestate import DeviceState
from deadboot.runner import Result
from deadboot.ui.common import why_grey
from deadboot.ui.tabs import flash

BUILD = "CP2A.260605.016"


class Phone:
    """PHONE_A as adb and fastboot would show it, with its mode following the commands it gets."""

    def __init__(self, mode="device", driver=True):
        self.mode = mode
        self.driver = driver            # False: fastboot can't see the phone, as on Windows without the driver

    def answer(self, _serial, line):
        if line == "adb devices -l":
            return Result(0, "List of devices attached\n" +
                          ("PHONE_A device product:raven model:Phone_A device:raven\n" if self.mode == "device" else ""),
                          "")
        if line == "fastboot devices":
            return Result(0, "PHONE_A\tfastboot\n" if self.mode == "bootloader" and self.driver else "", "")
        if line == "adb shell dumpsys battery":
            return Result(0, "  level: 90\n", "")
        if line == "adb reboot bootloader":
            self.mode = "bootloader"
        elif line.startswith("fastboot boot "):
            self.mode = "device"
        elif line.startswith("fastboot getvar"):
            name = line.split()[-1]
            value = {"is-userspace": "no", "has-slot:boot": "yes", "has-slot:init_boot": "yes",
                     "current-slot": "b"}.get(name)
            return Result(0, "", f"{name}: {value}\n" if value else "")
        return None


@pytest.fixture
def root(window, monkeypatch):
    """The Flashing tab as it is right after step 5, with the phone still booted."""
    monkeypatch.setattr(ops_mod, "SETTLE_S", 0)
    monkeypatch.setattr(flash, "ask", lambda _p, title, _text: pytest.fail(f"unexpected question: {title}"))
    tab = window.tabs_by_name["Flashing & Root"]
    tab.build = magisk.BuildInfo.from_props({"ro.build.id": BUILD, "ro.boot.slot_suffix": "_b"})
    tab.root_part = "boot"
    window.phone = Phone()
    window.answer = window.phone.answer
    window.confirmed = []
    monkeypatch.setattr(flash, "typed_confirm",
                        lambda _p, _d, action, details="", *_a, **_k: window.confirmed.append(details) or True)

    def images(part="boot"):
        stock = magisk.stock_path("PHONE_A", BUILD, part)
        stock.parent.mkdir(parents=True, exist_ok=True)
        stock.write_bytes(b"ANDROID!" + b"\0" * 56)
        patched = magisk.patched_path("PHONE_A", BUILD, part)
        patched.write_bytes(b"ANDROID!" + b"\1" * 56)
        return stock, patched

    tab.images = images
    images()
    return tab


def sent(window):
    """Commands that did something to the phone, in order."""
    return [line for _s, line in window.ran
            if line.startswith(("adb reboot", "fastboot boot", "fastboot flash", "fastboot reboot"))]


def finish(window):
    assert window.spin(lambda: not window.app.busy)


@pytest.mark.parametrize("state", ["device", "bootloader", "fastbootd"])
def test_the_last_steps_are_lit_wherever_the_phone_can_be(window, root, state):
    window.phone_a.state = state
    window.select(window.phone_a)
    assert root.r6.isEnabled() and root.r7.isEnabled() and root.restore_btn.isEnabled()


def test_test_boot_from_the_booted_phone(window, root):
    _stock, patched = root.images()
    root.r6.click()
    finish(window)
    assert sent(window) == ["adb reboot bootloader", f"fastboot boot {patched}"]
    assert "reboot bootloader" in window.confirmed[0] and "fastboot" in window.confirmed[0]


def test_flash_right_after_a_test_boot(window, root):
    """A test boot ends with the phone booted, which used to grey out step 7 as well."""
    _stock, patched = root.images()
    root.r6.click()
    finish(window)
    window.select(None)                     # off USB while it starts
    window.select(window.phone_a)
    window.ran.clear()
    assert root.r7.isEnabled()
    root.r7.click()
    finish(window)
    assert sent(window) == ["adb reboot bootloader", f"fastboot flash boot_b {patched}"]
    assert DeviceState("PHONE_A").data["magisk_since_last_flash"]


def test_no_reboot_when_the_phone_is_in_the_bootloader(window, root):
    _stock, patched = root.images()
    window.phone.mode = window.phone_a.state = "bootloader"
    root.r7.click()
    finish(window)
    assert sent(window) == [f"fastboot flash boot_b {patched}"]


def test_restore_from_the_booted_phone(window, root):
    stock, _patched = root.images()
    root.restore_btn.click()
    finish(window)
    assert sent(window) == ["adb reboot bootloader", f"fastboot flash boot_b {stock}"]


def test_nothing_is_flashed_when_fastboot_cannot_see_the_phone(window, root, monkeypatch):
    """Windows without the fastboot driver: adb works, and the phone is gone once it is in the bootloader."""
    window.phone.driver = False
    monkeypatch.setattr(ops_mod.DeviceOps, "wait_for", lambda *_a, **_k: False)
    root.r7.click()
    finish(window)
    assert sent(window) == ["adb reboot bootloader"]
    assert any("USB help" in text for text in window.said)
    assert not DeviceState("PHONE_A").data.get("magisk_since_last_flash")


def test_confirming_and_cancelling_records_nothing(window, root, monkeypatch):
    """The commands in the confirmation come from the same function that flashes."""
    monkeypatch.setattr(flash, "typed_confirm", lambda *_a, **_k: False)
    root.r7.click()
    window.spin()
    assert sent(window) == [] and not DeviceState("PHONE_A").data.get("magisk_since_last_flash")


def test_dry_run_sends_and_records_nothing(window, root):
    window.app.runner.dry_run = True
    root.r6.click()
    finish(window)
    root.r7.click()
    finish(window)
    assert sent(window) == [] and not DeviceState("PHONE_A").data.get("magisk_since_last_flash")


def test_init_boot_phones_are_sent_to_the_flash(window, root):
    root.images("init_boot")
    root.root_part = "init_boot"
    root.r6.click()
    window.spin()
    assert sent(window) == [] and any("No test boot" in text for text in window.said)


def test_a_phone_on_wifi_is_not_sent_to_the_bootloader(window, root):
    window.phone_a.serial = "192.0.2.5:5555"
    for part in ("stock", "patched"):
        path = getattr(magisk, f"{part}_path")
        new, old = path("192.0.2.5:5555", BUILD, "boot"), path("PHONE_A", BUILD, "boot")
        new.parent.mkdir(parents=True, exist_ok=True)
        new.write_bytes(old.read_bytes())
    for button in (root.r6, root.r7, root.restore_btn):
        button.click()
    window.spin()
    assert sent(window) == [] and sum("only talks over USB" in text for text in window.said) == 3


def test_step_5_says_what_is_next(window, root):
    window.answer = lambda s, line: Result(0, "magisk_patched-31100_cAReT.img\n", "") if "ls" in line.split() or \
        "/sdcard/Download" in line and "shell" in line else window.phone.answer(s, line)
    root.r5.click()
    assert window.spin(lambda: root.root_status.text())
    assert "step 6" in root.root_status.text() and "bootloader by itself" in root.root_status.text()


def test_a_new_stock_image_drops_the_old_patched_one(window, root, make_zip, monkeypatch):
    """Two nightlies with one build ID share a folder, and the sizes match, so the old one would pass the check."""
    _stock, patched = root.images()
    image = b"ANDROID!" + b"\2" * 56
    zip_ = make_zip("rom.zip", {"payload.bin": b"CrAU", "META-INF/com/android/metadata": "pre-device=raven\n"})
    root.src_payload.setChecked(True)
    root.root_pkg.setText(str(zip_))

    def answer(serial, line):
        if line.startswith("payload-dumper"):
            out = patched.parent / "payload"
            out.mkdir()
            (out / "boot.img").write_bytes(image)
            return None
        return window.phone.answer(serial, line)

    window.answer = answer
    root.r3.click()
    assert window.spin(lambda: "Extracted" in root.root_status.text())
    assert not patched.exists()
    assert magisk.stock_path("PHONE_A", BUILD, "boot").read_bytes() == image


def test_a_grey_button_says_why(window):
    tab = window.tabs_by_name["Flashing & Root"]
    window.select(window.phone_a)
    assert tab.bootimg_btn.toolTip() == "Needs the phone in the bootloader. It is booted now."
    window.select(None)
    assert tab.r2.toolTip() == "Connect a phone first."
    window.phone_a.state = "bootloader"
    window.select(window.phone_a)
    assert tab.r2.toolTip() == "Needs the phone booted. It is in the bootloader now."
    assert tab.bootimg_btn.toolTip() == ""
    window.phone_a.state = "device"
    window.select(window.phone_a)
    assert tab.r2.toolTip().startswith("Reads the partition list")


def test_why_grey_names_every_mode(window):
    window.phone_b.state = "unauthorized"
    assert why_grey({"device", "recovery", "sideload"}, window.phone_b) == \
        "Needs the phone booted, in recovery or in sideload mode."
