"""Connects to an Android TV over the network: pair with a code, connect by IP, wait for Allow on the TV.

TVs differ in how they take adb. Older ones listen on port 5555 as soon as USB debugging is on. Newer ones want
Wireless debugging and a pairing code, and pick a new port whenever Wireless debugging is switched on. So connecting
by IP alone tries the port the TV announces on the network first, then 5555.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Callable

from . import parsers, tvguide
from .ops import POLL_TIMEOUT_S
from .runner import Command

DEFAULT_PORT = 5555
PROMPT_WAIT_S = 90          # finding the remote takes a while
PAIRED_WAIT_S = 8           # adb connects to a TV it just paired with by itself, if it can hear it announce itself
POLL_S = 1.5


@dataclass
class TvResult:
    ok: bool
    text: str               # what to tell the person
    serial: str = ""        # how adb lists the TV once it is connected


def parse_address(text: str) -> tuple[str, int | None]:
    """'192.168.1.60' or '192.168.1.60:37811'. Raises ValueError with a sentence for the person."""
    host, colon, port = text.strip().partition(":")
    if not host:
        raise ValueError("Type the TV's IP address first, like 192.168.1.60.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host):
        raise ValueError(f"{text.strip()} is not an address. It looks like 192.168.1.60 or 192.168.1.60:37811.")
    if re.fullmatch(r"[\d.]+", host) and not (host.count(".") == 3 and
                                              all(p.isdigit() and int(p) < 256 for p in host.split("."))):
        raise ValueError(f"{host} is not a complete IP address. It has four numbers, like 192.168.1.60.")
    if not colon:
        return host, None
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"{port or 'nothing'} is not a port. It is the number after the colon, like 37811.")
    return host, int(port)


class TvConnector:
    def __init__(self, runner, cancel: threading.Event, status: Callable[[str], None] = lambda _t: None):
        self.runner = runner
        self.cancel = cancel
        self.status = status

    def _adb(self, *args: str, timeout: float = 30, quiet: bool = False) -> str:
        return self.runner.run_blocking(Command("adb", list(args), timeout_s=timeout), quiet=quiet,
                                        cancel=self.cancel).text

    def discover(self) -> list[parsers.MdnsService]:
        """What announces adb on this network. Phones with Wireless debugging on show up too."""
        return parsers.parse_mdns_services(self._adb("mdns", "services", timeout=15, quiet=True))

    def _states(self) -> dict[str, str]:
        text = self._adb("devices", "-l", timeout=POLL_TIMEOUT_S, quiet=True)
        return {d.serial: d.state for d in parsers.parse_adb_devices(text)}

    # ------------------------------------------------------------ connect

    def connect(self, address: str) -> TvResult:
        try:
            host, port = parse_address(address)
        except ValueError as exc:
            return TvResult(False, str(exc))
        if port:
            return self._connect_to(f"{host}:{port}")
        announced = [s for s in self.discover() if s.address.rpartition(":")[0] == host and "pairing" not in s.kind]
        states = self._states()
        for s in announced:                 # adb connects to paired TVs by itself, under this name
            if states.get(s.serial) == "device":
                return TvResult(True, tvguide.CONNECTED, s.serial)
        result = TvResult(False, "")
        for target in dict.fromkeys([s.address for s in announced] + [f"{host}:{DEFAULT_PORT}"]):
            result = self._connect_to(target)
            if result.ok or self.cancel.is_set() or result.serial:
                break
        return result

    def _connect_to(self, target: str) -> TvResult:
        """A failed result with a serial set means the TV was reached but nobody pressed Allow."""
        said = self._adb("connect", target)
        if self.cancel.is_set():
            return TvResult(False, tvguide.STOPPED)
        low = said.lower()
        if "connected to" not in low and "failed to authenticate" not in low:
            return TvResult(False, self._why_not(said, target))
        return self._wait_allowed(target)

    def _wait_allowed(self, target: str) -> TvResult:
        waited, lost, asked = 0.0, 0, False
        while waited < PROMPT_WAIT_S:
            state = self._states().get(target)
            if state == "device":
                return TvResult(True, tvguide.CONNECTED, target)
            if state in ("unauthorized", "authorizing"):
                lost = 0
                if not asked:
                    asked = True
                    self.status(tvguide.ALLOW)
            else:
                lost += 1
                if lost % 4 == 0:           # some TVs hang up once Allow was pressed and want a new connection
                    self._adb("disconnect", target, quiet=True)
                    self._adb("connect", target, quiet=True)
            if self.cancel.wait(POLL_S):
                return TvResult(False, tvguide.STOPPED, target)
            waited += POLL_S
        return TvResult(False, tvguide.NOT_ALLOWED if asked else tvguide.DROPPED, target)

    @staticmethod
    def _why_not(said: str, target: str) -> str:
        low = said.lower()
        if "refused" in low:
            return tvguide.REFUSED.format(target=target)
        if "resolve" in low or "not known" in low:
            return tvguide.NO_SUCH_NAME.format(host=target.rpartition(":")[0])
        if any(w in low for w in ("timed out", "no route", "unreachable", "host is down")):
            return tvguide.NO_ANSWER.format(host=target.rpartition(":")[0])
        return tvguide.NOT_PAIRED.format(target=target, said=said.strip() or "nothing")

    # ------------------------------------------------------------ pair

    def pair(self, address: str, code: str) -> TvResult:
        """Pair with the address and code from the TV's Pair device with pairing code screen, then connect."""
        code = re.sub(r"\s", "", code)
        try:
            host, port = parse_address(address)
        except ValueError as exc:
            return TvResult(False, str(exc))
        if not port:
            return TvResult(False, tvguide.PAIR_NEEDS_PORT)
        if not re.fullmatch(r"\d{6}", code):
            return TvResult(False, tvguide.PAIR_NEEDS_CODE)
        said = self._adb("pair", f"{host}:{port}", code)
        if self.cancel.is_set():
            return TvResult(False, tvguide.STOPPED)
        if "successfully paired" not in said.lower():
            if "unknown command" in said.lower():
                return TvResult(False, tvguide.ADB_TOO_OLD)
            return TvResult(False, tvguide.PAIR_FAILED.format(said=said.strip() or "nothing"))
        self.status(tvguide.PAIRED)
        m = re.search(r"guid=([^\]\s]+)", said)
        waited = 0.0
        while m and waited < PAIRED_WAIT_S:
            for serial, state in self._states().items():
                if serial.startswith(m.group(1)) and state == "device":
                    return TvResult(True, tvguide.CONNECTED, serial)
            if self.cancel.wait(POLL_S):
                return TvResult(False, tvguide.STOPPED)
            waited += POLL_S
        result = self.connect(host)
        if result.ok or result.serial or self.cancel.is_set():
            return result
        return TvResult(False, tvguide.PAIRED_NOT_CONNECTED)
