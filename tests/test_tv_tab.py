"""The Android TV tab in the real window, with adb answered by the test."""

import pytest

from deadboot import tvguide
from deadboot.runner import Result
from deadboot.settings import Settings
from deadboot.ui.devicemodel import DeviceInfo
from deadboot.ui.tabs import tv as tv_module
from test_apk_info import make_apk

BOX = "192.168.1.60:5555"


@pytest.fixture
def tab(window, monkeypatch):
    """An ONN box on the network that adb only lists once it is connected."""
    from deadboot import tvconnect
    monkeypatch.setattr(tvconnect, "POLL_S", 0.01)
    window.connected = False

    def answer(_serial, line):
        if line.startswith("adb connect"):
            window.connected = True
            return Result(0, f"connected to {BOX}")
        if line == "adb devices -l":
            box = f"{BOX} device product:onn model:onn_4K\n" if window.connected else ""
            return Result(0, "List of devices attached\nPHONE_A device model:Phone_A\nPHONE_B device\n" + box)
        if line == "adb shell pm list features":
            return Result(0, "feature:android.software.leanback\n" if _serial == BOX else "feature:android.hardware.nfc\n")
        return None
    window.answer = answer
    return window.tabs_by_name["Android TV"]


def test_a_connected_tv_becomes_the_selected_device(window, tab):
    tab.address.setText("192.168.1.60")
    tab.connect_tv()
    assert not tab.connect_btn.isEnabled() and tab.stop_btn.isEnabled()
    assert window.spin(lambda: window.app.current.serial == BOX and window.app.current.tv)
    assert tab.connect_status.text() == tvguide.CONNECTED and tab.connect_btn.isEnabled()
    assert "Type: TV" in window.dev_info.text()
    assert Settings.load().tv_address == "192.168.1.60"
    window.devices_changed(list(window.app.devices.devices.values()))
    assert window.app.current.serial == BOX             # and it stays selected on later polls


def test_the_selection_only_moves_when_the_tv_was_asked_for(window, tab):
    window.connected = True
    window.app.devices.poll()
    assert window.spin(lambda: BOX in window.app.devices.devices)
    assert window.app.current.serial == "PHONE_A"


def test_an_address_mistake_is_said_in_the_tab(window, tab):
    tab.address.setText("192.168.1")
    tab.connect_tv()
    assert window.spin(lambda: "four numbers" in tab.connect_status.text())
    assert tab.connect_btn.isEnabled() and not any("connect" in line for _s, line in window.ran)
    assert Settings.load().tv_address == ""


def test_found_devices_fill_in_the_right_row(window, tab):
    old = window.answer
    window.answer = lambda s, line: Result(0, "adb-1-a\t_adb-tls-pairing._tcp\t192.168.1.60:37811\n"
                                              "adb-1-a\t_adb-tls-connect._tcp\t192.168.1.60:41235\n") \
        if "mdns" in line else old(s, line)
    tab.find()
    assert window.spin(lambda: tab.found.count() == 2)
    tab.use_found(tab.found.item(0))
    tab.use_found(tab.found.item(1))
    assert (tab.pair_address.text(), tab.address.text()) == ("192.168.1.60:37811", "192.168.1.60:41235")


def test_nothing_found(window, tab):
    tab.find()
    assert window.spin(lambda: tab.connect_status.text() == tvguide.NONE_FOUND)
    assert tab.found.isHidden()


def test_install_warns_when_the_selected_device_is_a_phone(window, tab, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(tv_module, "confirm_device", lambda _p, dev, action: asked.append((dev.serial, action)))
    tab.drop_files([str(make_apk(tmp_path / "a.apk"))])
    window.phone_a.tv = False
    tab.install()
    assert asked[0][0] == "PHONE_A" and tvguide.NOT_A_TV in asked[0][1]
    window.phone_a.tv = True
    tab.install()
    assert tvguide.NOT_A_TV not in asked[1][1]
    assert not any("install" in line for _s, line in window.ran)        # neither was confirmed


def test_install_goes_to_the_confirmed_tv_and_can_be_opened_there(window, tab, tmp_path, monkeypatch):
    def confirm(*_a):
        window.app.current = window.phone_b         # the TV drops off the network while the question is open
        return True
    monkeypatch.setattr(tv_module, "confirm_device", confirm)
    tab.drop_files([str(make_apk(tmp_path / "a.apk")), str(make_apk(tmp_path / "a.apk"))])
    assert tab.files.count() == 1 and not tab.open_btn.isEnabled()
    tab.install()
    assert window.spin(lambda: window.said)
    assert {s for s, line in window.ran if line.startswith("adb install")} == {"PHONE_A"}
    window.select(window.phone_a)
    assert tab.open_btn.isEnabled()
    tab.open_btn.click()
    assert window.spin(lambda: tab.install_status.text() == "Opened on the TV.")
    assert any("LEANBACK_LAUNCHER" in line and "dev.deadboot.tvapp" in line for _s, line in window.ran)


def test_a_phone_app_is_opened_through_its_phone_launcher(runner, monkeypatch):
    from deadboot.ops import DeviceOps
    ran = []

    def answer(cmd, **_k):
        ran.append(cmd.args[-1])
        return Result(253, "** No activities found to run, monkey aborted.") if "LEANBACK" in cmd.args[-1] else Result(0)
    monkeypatch.setattr(runner, "run_blocking", answer)
    assert DeviceOps(runner, BOX).launch_app("dev.x", tv=True).ok and len(ran) == 2
    assert DeviceOps(runner, "PHONE").launch_app("dev.x").ok and len(ran) == 3


def test_other_files_are_not_taken(window, tab):
    tab.drop_files(["/x/a.txt", "/x/B.APK"])
    assert tab.files.count() == 1 and "a.txt" in window.said[0]


def test_network_devices_get_advice_without_a_cable(window):
    for serial in (BOX, "adb-ONN1-abc._adb-tls-connect._tcp"):
        d = DeviceInfo(serial, "offline")
        assert d.is_tcp
        window.render_info(d)
        assert "asleep" in window.guidance.text()
    window.render_info(DeviceInfo("PHONE_C", "offline"))
    assert "Replug" in window.guidance.text()


def test_every_guide_text_is_plain(window):
    """No unfilled placeholders reach the screen, and every kind of TV has its steps."""
    tab = window.tabs_by_name["Android TV"]
    for i in range(tab.kind.count()):
        tab.kind.setCurrentIndex(i)
        assert "Note the IP address" in tab.steps.text() and "{" not in tab.steps.text()
