import io
import os
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    for var in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(var, str(tmp_path / var.lower()))
    yield


_qapp = None


@pytest.fixture(autouse=True)
def qt_app(request):
    """One QApplication for the whole run. When Python collects one, PyQt deletes every Qt object there is, and
    that took the Runner away from whichever test was running at that moment."""
    global _qapp
    if _qapp is None and "emulator" not in request.path.parts:      # those run without the GUI libraries
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        _qapp = QApplication.instance() or QApplication(sys.argv[:1])


def fixture_text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeTools:
    """Pretends every tool is on PATH at /usr/bin/<name>."""

    def path(self, name):
        return f"/usr/bin/{name}"

    def argv(self, name):
        return [f"/usr/bin/{name}"]

    def available(self, name):
        return True


@pytest.fixture
def runner(tmp_path):
    from deadboot.actionlog import ActionLog
    from deadboot.runner import Runner
    return Runner(FakeTools(), ActionLog(tmp_path / "logs"))


def _zip_bytes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def make_zip(tmp_path):
    def make(name: str, files: dict) -> Path:
        p = tmp_path / name
        p.write_bytes(_zip_bytes(files))
        return p
    return make


@pytest.fixture
def factory_zip(make_zip):
    inner = _zip_bytes({
        "android-info.txt": "require board=caiman\nrequire version-bootloader=ripcurrentpro-15.1-12451543\n"
                            "require version-baseband=g5400c-241205-241206-B-12701856\n",
        "boot.img": b"ANDROID!" + b"\0" * 56,
        "init_boot.img": b"ANDROID!" + b"\1" * 56,
        "vendor_boot.img": b"VNDRBOOT",
    })
    return make_zip("caiman-ap4a.250105.002-factory-1234.zip", {
        "caiman-ap4a.250105.002/flash-all.sh": "#!/bin/sh\nfastboot flash bootloader bootloader.img\n"
                                                "fastboot -w update image-caiman-ap4a.250105.002.zip\n",
        "caiman-ap4a.250105.002/flash-all.bat": "fastboot -w update image-caiman-ap4a.250105.002.zip\r\n",
        "caiman-ap4a.250105.002/bootloader-caiman.img": b"BL",
        "caiman-ap4a.250105.002/image-caiman-ap4a.250105.002.zip": inner,
    })


@pytest.fixture
def recovery_zip(make_zip):
    return make_zip("crdroid-15-caiman.zip", {
        "META-INF/com/google/android/update-binary": "#!/sbin/sh\n",
        "META-INF/com/google/android/updater-script":
            'assert(getprop("ro.product.device") == "caiman" || getprop("ro.build.product") == "caiman");\n',
        "system.new.dat.br": b"x",
    })


@pytest.fixture
def payload_zip(make_zip):
    return make_zip("lineage-22.1-20250110-nightly-komodo-signed.zip", {
        "payload.bin": b"CrAU",
        "payload_properties.txt": "FILE_HASH=abc\n",
        "META-INF/com/android/metadata": "ota-type=AB\npre-device=komodo\n"
                                          "post-build=google/komodo/komodo:15/AP4A/eng.x:user/release-keys\n"
                                          "post-timestamp=1736500000\n",
        "META-INF/com/google/android/update-binary": "#!/sbin/sh\n",
    })


@pytest.fixture
def nometa_zip(make_zip):
    return make_zip("vbmeta-images.zip", {"vbmeta.img": b"AVB0", "dtbo.img": b"DTBO"})


@pytest.fixture
def fastboot_update_zip(make_zip):
    return make_zip("image-update.zip", {
        "android-info.txt": "require product=caiman|komodo\n", "boot.img": b"ANDROID!", "system.img": b"s"})


# ---------------------------------------------------------------- the window, without a phone

def close_window(win) -> None:
    """Close a main window at the end of a test and deliver what its finished jobs still had to say.

    Left in Qt's queue, that would reach objects Python has already thrown away and crash some later test. In the
    program there is one window, and nothing is delivered after it closes."""
    from PyQt6.QtCore import QEvent
    from PyQt6.QtWidgets import QApplication
    win.close()                 # stops every job
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@pytest.fixture
def window(monkeypatch):
    """The real main window, offscreen, with two phones listed and every command answered by window.answer."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from deadboot import debloat, profiles
    from deadboot.actionlog import ActionLog
    from deadboot.runner import Result, Runner
    from deadboot.settings import Settings
    from deadboot.ui import common, installflow
    from deadboot.ui.common import App
    from deadboot.ui.devicemodel import DeviceInfo
    from deadboot.ui.jobs import Jobs
    from deadboot.ui.mainwindow import MainWindow
    from deadboot.ui.tabs import apps, backup, diagnostics, fdroid, files, flash, recipes_tab, tv

    qapp = QApplication.instance() or QApplication(sys.argv[:1])
    # An error in a signal handler ends the real program, so it fails the test.
    errors: list[str] = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, exc, _tb: errors.append(f"{kind.__name__}: {exc}"))
    said: list[str] = []
    for mod in (common, apps, backup, diagnostics, fdroid, files, flash, recipes_tab, installflow, tv):
        for name in ("info", "warn"):
            if hasattr(mod, name):
                monkeypatch.setattr(mod, name, lambda _p, title, text: said.append(f"{title}: {text}"))

    settings = Settings()
    settings.flashing_acknowledged = True

    class Tools(FakeTools):
        def status(self, _name):
            from types import SimpleNamespace
            return SimpleNamespace(found=True, version=(35, 0, 2), path="", source="")

        def refresh(self):
            pass

        def hint(self, name):
            return name

        def detect_versions(self, _runner):
            return {}

    runner = Runner(Tools(), ActionLog())
    ctx = App(settings, Tools(), runner, Jobs(), profiles.load_all()[0], debloat.load_protected())
    ran: list[tuple[str, str]] = []

    def run(cmd, on_line=None, cancel=None, quiet=False, background=False):
        line = " ".join([cmd.tool] + list(cmd.args))
        if runner.dry_run and cmd.writes:
            return Result(0, "", "", dry=True)
        ran.append((cmd.serial, line))
        return win.answer(cmd.serial, line) or Result(0, "", "")

    monkeypatch.setattr(runner, "run_blocking", run)
    win = MainWindow(ctx)
    win.answer = lambda _serial, _line: None
    win.ran, win.said, win.errors = ran, said, errors
    win.phone_a = DeviceInfo("PHONE_A", "device", model="Phone A", battery=90)
    win.phone_b = DeviceInfo("PHONE_B", "device", model="Phone B", battery=90)
    ctx.devices.devices = {"PHONE_A": win.phone_a, "PHONE_B": win.phone_b}

    def select(dev):
        ctx.current = dev
        for tab in win.tab_list:
            tab.device_changed(dev)

    def spin(until=None, seconds=5.0):
        """Run the event loop until a condition holds, or for a moment when there is none."""
        import time
        end = time.time() + (seconds if until else 0.3)
        while time.time() < end and not (until and until()):
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        return bool(until and until())

    win.select, win.spin = select, spin
    select(win.phone_a)
    yield win
    ctx.busy.clear()
    close_window(win)
    assert not errors, errors
