"""Connecting to a TV. The adb texts are what adb 34 and 37 print; adb connect exits with 0 even when it failed."""

import threading

import pytest

from deadboot import parsers, tvconnect, tvguide
from deadboot.runner import Result
from deadboot.tvconnect import TvConnector, parse_address

IP = "192.168.1.60"


class FakeAdb:
    """Answers adb by its first arguments. A list gives one answer per call and then repeats the last one."""

    def __init__(self, **answers):
        self.answers, self.ran = answers, []

    def run_blocking(self, cmd, quiet=False, cancel=None):
        line = " ".join(cmd.args)
        self.ran.append(line)
        said = self.answers.get(cmd.args[0], "")
        if callable(said):
            said = said(line)
        if isinstance(said, list):
            said = said.pop(0) if len(said) > 1 else said[0]
        return Result(0, said)


def devices(*rows):
    return "List of devices attached\n" + "".join(f"{serial}\t{state}\n" for serial, state in rows)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(tvconnect, "POLL_S", 0.01)
    monkeypatch.setattr(tvconnect, "PROMPT_WAIT_S", 0.2)
    monkeypatch.setattr(tvconnect, "PAIRED_WAIT_S", 0.05)


def connector(adb, said=None, cancel=None):
    return TvConnector(adb, cancel or threading.Event(), (said if said is not None else []).append)


def test_addresses():
    assert parse_address(f" {IP} ") == (IP, None)
    assert parse_address(f"{IP}:37811") == (IP, 37811)
    assert parse_address("onn-box.lan") == ("onn-box.lan", None)
    for bad in ("", "192.168.1", "192.168.1.600", "-s evil", f"{IP}:", f"{IP}:99999", f"{IP}:x", "a b"):
        with pytest.raises(ValueError):
            parse_address(bad)


def test_an_older_tv_connects_on_5555():
    adb = FakeAdb(connect=f"connected to {IP}:5555", devices=devices((f"{IP}:5555", "device")))
    res = connector(adb).connect(IP)
    assert res.ok and res.serial == f"{IP}:5555"


def test_waits_for_allow_on_the_tv():
    said = []
    adb = FakeAdb(connect=f"failed to authenticate to {IP}:5555",
                  devices=[devices(), devices((f"{IP}:5555", "unauthorized")), devices((f"{IP}:5555", "unauthorized")),
                           devices((f"{IP}:5555", "device"))])
    res = connector(adb, said).connect(IP)
    assert res.ok and said == [tvguide.ALLOW]
    assert sum(line.startswith("connect") for line in adb.ran) == 1       # reconnecting would ask again


def test_nobody_presses_allow():
    adb = FakeAdb(connect=f"failed to authenticate to {IP}:5555", devices=devices((f"{IP}:5555", "unauthorized")))
    res = connector(adb).connect(IP)
    assert not res.ok and res.text == tvguide.NOT_ALLOWED


def test_connects_again_when_the_tv_hangs_up_after_allow():
    def listed(_line):
        return devices((f"{IP}:5555", "device")) if sum(x.startswith("connect") for x in adb.ran) > 1 else devices()
    adb = FakeAdb(connect=f"connected to {IP}:5555", devices=listed)
    assert connector(adb).connect(IP).ok


def test_the_announced_port_comes_before_5555():
    """Newer boxes pick a new port whenever Wireless debugging is switched on."""
    services = (f"List of discovered mdns services\nadb-ONN1-abc\t_adb-tls-pairing._tcp\t{IP}:37811\n"
                f"adb-ONN1-abc\t_adb-tls-connect._tcp\t{IP}:41235\nadb-PIXEL-x\t_adb-tls-connect._tcp\t192.168.1.7:40000\n")
    adb = FakeAdb(mdns=services, connect=f"connected to {IP}:41235", devices=devices((f"{IP}:41235", "device")))
    assert connector(adb).connect(IP).serial == f"{IP}:41235"
    assert [x for x in adb.ran if x.startswith("connect")] == [f"connect {IP}:41235"]


def test_a_paired_tv_adb_already_reached_is_not_connected_twice():
    """adb connects to paired devices by itself. Connecting by address as well would list the TV twice."""
    services = f"adb-ONN1-abc\t_adb-tls-connect._tcp.\t{IP}:41235\n"
    adb = FakeAdb(mdns=services, devices=devices(("adb-ONN1-abc._adb-tls-connect._tcp", "device")))
    res = connector(adb).connect(IP)
    assert res.ok and res.serial == "adb-ONN1-abc._adb-tls-connect._tcp"
    assert not any(x.startswith("connect") for x in adb.ran)


@pytest.mark.parametrize("said, expect", [
    (f"failed to connect to '{IP}:5555': Connection refused", "refused the connection"),
    (f"failed to connect to '{IP}:5555': Connection timed out", "Nothing answered"),
    (f"failed to connect to '{IP}:5555': No route to host", "Nothing answered"),
    ("[timed out]", "Nothing answered"),
    (f"failed to connect to {IP}:5555", "pair below"),
    ("failed to resolve host: 'x': Name or service not known", "Use the IP address"),
])
def test_what_went_wrong_is_explained(said, expect):
    res = connector(FakeAdb(connect=said)).connect(f"{IP}:5555")
    assert not res.ok and expect in res.text


def test_pairing_then_adb_connects_by_itself():
    said = []
    adb = FakeAdb(pair=f"Successfully paired to {IP}:37811 [guid=adb-ONN1-abc]",
                  devices=[devices(), devices(("adb-ONN1-abc._adb-tls-connect._tcp", "device"))])
    res = connector(adb, said).pair(f"{IP}:37811", " 123 456 ")
    assert res.ok and res.serial.startswith("adb-ONN1-abc") and adb.ran[0] == f"pair {IP}:37811 123456"
    assert said == [tvguide.PAIRED]


def test_pairing_then_port_5555_without_announcements():
    adb = FakeAdb(pair=f"Successfully paired to {IP}:37811 [guid=adb-ONN1-abc]", connect=f"connected to {IP}:5555",
                  devices=lambda _l: devices((f"{IP}:5555", "device")) if any(x.startswith("connect") for x in adb.ran)
                  else devices())
    assert connector(adb).pair(f"{IP}:37811", "123456").serial == f"{IP}:5555"


def test_paired_but_the_port_is_unknown():
    adb = FakeAdb(pair=f"Successfully paired to {IP}:37811 [guid=adb-ONN1-abc]", devices=devices(),
                  connect=f"failed to connect to '{IP}:5555': Connection refused")
    res = connector(adb).pair(f"{IP}:37811", "123456")
    assert not res.ok and res.text == tvguide.PAIRED_NOT_CONNECTED


@pytest.mark.parametrize("address, code, answer, expect", [
    (IP, "123456", "", "needs its port"),
    (f"{IP}:37811", "12345", "", "6 digits"),
    (f"{IP}:37811", "123456", "Failed: Wrong password or connection was dropped.", "change every time"),
    (f"{IP}:37811", "123456", "adb: unknown command pair", "too old"),
])
def test_pairing_problems(address, code, answer, expect):
    adb = FakeAdb(pair=answer)
    res = connector(adb).pair(address, code)
    assert not res.ok and expect in res.text and bool(adb.ran) == bool(answer)


def test_stop_ends_the_wait():
    cancel = threading.Event()
    adb = FakeAdb(connect=f"failed to authenticate to {IP}:5555", devices=devices((f"{IP}:5555", "unauthorized")))
    res = TvConnector(adb, cancel, lambda _t: cancel.set()).connect(f"{IP}:5555")
    assert not res.ok and res.text == tvguide.STOPPED


def test_tv_features():
    assert parsers.is_tv("feature:android.hardware.wifi\r\nfeature:android.software.leanback\r\n")
    assert parsers.is_tv("feature:amazon.hardware.fire_tv")
    assert not parsers.is_tv("feature:android.hardware.telephony\nfeature:android.software.leanback.something")
    assert not parsers.is_tv("")
