"""Installing picked files: which belong together, what is refused before sending, and the offers afterwards."""

import zipfile

import pytest

from deadboot import apkinstall
from deadboot.apkinfo import ApkInfo
from deadboot.runner import Result
from deadboot.ui import installflow
from test_apk_info import make_apk

ONN = "armeabi-v7a,armeabi\n"
TV, PHONE = "manifest_tv_aapt2.bin", "manifest_phone_aapt.bin"


def test_files_are_grouped_by_app(tmp_path):
    base, split = make_apk(tmp_path / "base.apk"), make_apk(tmp_path / "split_config.en.apk")
    other = make_apk(tmp_path / "other.apk", PHONE)
    bundle = tmp_path / "game.xapk"
    bundle.write_bytes(b"")
    assert apkinstall.split_by_app([base, other, split, bundle]) == [[base, split], [other], [bundle]]


def test_arm64_only_is_refused_on_a_32_bit_box():
    box = ["armeabi-v7a", "armeabi"]
    text = apkinstall.cpu_problem(ApkInfo(abis={"arm64-v8a"}), box)
    assert "arm64-v8a" in text and "Get the armeabi-v7a build" in text
    assert not apkinstall.cpu_problem(ApkInfo(abis={"arm64-v8a", "armeabi-v7a"}), box)
    assert not apkinstall.cpu_problem(ApkInfo(), box)                       # no native code runs anywhere
    assert not apkinstall.cpu_problem(ApkInfo(abis={"arm64-v8a"}), [])      # the device didn't say
    phone = apkinstall.cpu_problem(ApkInfo(abis={"x86"}), ["arm64-v8a", "armeabi-v7a"])
    assert phone and "32-bit system" not in phone


@pytest.fixture
def tv(window):
    """The window with an ONN box selected. window.install_says answers adb install, one text per call."""
    window.phone_a.tv = True
    window.install_says = []

    def answer(_serial, line):
        if "abilist" in line:
            return Result(0, ONN)
        if line.startswith("adb install"):
            text = window.install_says.pop(0) if window.install_says else "Success"
            return Result(0 if text == "Success" else 1, text)
        return None
    window.answer = answer
    return window


def installs(win):
    return [line for _s, line in win.ran if line.startswith("adb install")]


def run(win, paths, **opts):
    flow = win.tabs_by_name["Android TV"].flow
    flow.install(win.phone_a, paths, {"reinstall": True, **opts})
    assert win.spin(lambda: not flow.running)
    return flow


def test_two_apps_are_two_installs_and_one_summary(tv, tmp_path):
    run(tv, [make_apk(tmp_path / "a.apk"), make_apk(tmp_path / "b.apk", PHONE)])
    assert [line.split("/")[-1] for line in installs(tv)] == ["a.apk", "b.apk"]
    assert not any("install-multiple" in line for line in installs(tv))
    summary, = tv.said
    assert "a.apk: installed. It's in the TV's app list." in summary
    assert "b.apk: installed. It was made for phones" in summary


def test_wrong_cpu_sends_nothing_and_the_next_app_still_installs(tv, tmp_path):
    run(tv, [make_apk(tmp_path / "wrong.apk", libs=("arm64-v8a",)), make_apk(tmp_path / "fine.apk", PHONE)])
    assert len(installs(tv)) == 1 and installs(tv)[0].endswith("fine.apk")
    assert any("Wrong download" in s and "wrong.apk" in s for s in tv.said)


def test_downgrade_is_offered_and_retried_for_that_app_only(tv, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(installflow, "ask", lambda _p, title, _t: asked.append(title) or True)
    tv.install_says = ["Failure [INSTALL_FAILED_VERSION_DOWNGRADE]", "Success", "Success"]
    run(tv, [make_apk(tmp_path / "a.apk"), make_apk(tmp_path / "b.apk", PHONE)])
    lines = installs(tv)
    assert asked == ["Older version"] and [" -d " in ln for ln in lines] == [False, True, False]
    assert len(tv.said) == 1 and "a.apk: installed" in tv.said[0] and "b.apk: installed" in tv.said[0]


def test_play_protect_refusal_is_explained(tv, tmp_path):
    tv.install_says = ["Failure [INSTALL_FAILED_VERIFICATION_FAILURE]"]
    run(tv, [make_apk(tmp_path / "a.apk")])
    assert any("Scan apps with Play Protect" in s for s in tv.said) and not any("Installed" in s for s in tv.said)


def test_an_install_that_hangs_says_where_to_look_and_can_be_stopped(tv, tmp_path, monkeypatch):
    """Play Protect can hold an install up on the TV's screen without adb ever answering."""
    monkeypatch.setattr(installflow, "HINT_AFTER_MS", 50)
    tab = tv.tabs_by_name["Android TV"]
    real = tv.app.runner.run_blocking

    def hang(cmd, on_line=None, cancel=None, **kw):
        if "install" in cmd.args:
            tv.ran.append((cmd.serial, "adb install"))
            cancel.wait(20)
            return Result(-15, "", "cancelled")
        return real(cmd, on_line, cancel, **kw)
    monkeypatch.setattr(tv.app.runner, "run_blocking", hang)
    tab.flow.install(tv.phone_a, [make_apk(tmp_path / "a.apk"), make_apk(tmp_path / "b.apk", PHONE)], {})
    assert tv.spin(lambda: "Play Protect" in tab.install_status.text())
    assert tab.stop_install_btn.isEnabled() and not tab.install_btn.isEnabled()
    tab.stop_install_btn.click()
    assert tv.spin(lambda: not tab.flow.running)
    assert len(installs(tv)) == 1                   # the second app was not started
    assert tab.install_status.text().startswith("Stopped") and not tv.said
    assert tab.install_btn.isEnabled()


def test_dry_run_prints_every_app_and_installs_none(tv, tmp_path):
    tv.app.runner.dry_run = True
    run(tv, [make_apk(tmp_path / "a.apk"), make_apk(tmp_path / "b.apk", PHONE)])
    assert not installs(tv) and len(tv.said) == 1 and "Dry run" in tv.said[0]


def test_a_broken_bundle_does_not_block_the_next_install(tv, tmp_path):
    bad = tmp_path / "bad.xapk"
    bad.write_bytes(b"not a zip")
    flow = run(tv, [bad])
    assert tv.said and not flow.running
    run(tv, [make_apk(tmp_path / "a.apk")])
    assert len(installs(tv)) == 1


def test_a_bundle_with_game_data(tv, tmp_path):
    inner = make_apk(tmp_path / "inner.apk")
    bundle = tmp_path / "game.xapk"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.write(inner, "base.apk")
        zf.write(inner, "config.en.apk")
        zf.writestr("Android/obb/dev.game/main.1.dev.game.obb", b"data")
    run(tv, [bundle])
    assert "install-multiple" in installs(tv)[0]
    assert any("/sdcard/Android/obb/dev.game/main.1.dev.game.obb" in line for _s, line in tv.ran)
    assert "OBB data pushed" in tv.said[0]


def test_the_apps_tab_installs_the_same_way(tv, tmp_path, monkeypatch):
    from deadboot.ui.tabs import apps
    monkeypatch.setattr(apps, "confirm_device", lambda *_a: True)
    page = tv.tabs_by_name["Apps"].install
    page.add_paths([str(make_apk(tmp_path / "a.apk"))])
    page.g.setChecked(True)
    page.install_btn.click()
    assert tv.spin(lambda: tv.said)
    assert installs(tv)[0].startswith("adb install -r -g ") and "a.apk: installed" in tv.said[0]
