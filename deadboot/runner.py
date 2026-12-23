"""The one place every external tool call goes through.

Commands are argument lists, never shell strings. The runner adds the device
serial, streams output to the log pane, writes device commands to the action
log, and supports a dry-run mode that prints instead of executing.

Two ways to run:
  run_blocking(cmd)  for worker threads (QThread jobs) and tests
  start(cmd, ...)    asynchronous, for long-lived streams like logcat and scrcpy
"""

from __future__ import annotations

import codecs
import os
import shlex
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, pyqtSignal

from . import hostplatform
from .actionlog import ActionLog

SERIAL_FLAG = {"adb": ["-s"], "fastboot": ["-s"], "scrcpy": ["--serial"]}
DEVICE_TOOLS = {"adb", "fastboot", "heimdall", "scrcpy", "script"}
# Tools that open the phone's fastboot USB interface. flash-all scripts run fastboot themselves.
FASTBOOT_TOOLS = {"fastboot", "script"}
# Background polls leave fastboot alone for this long after a foreground fastboot command finished, so they
# don't land between the steps of a job. Only one process can hold the interface at a time (always on
# Windows, and while a command runs on Linux), so a poll that slips in makes the job's next command fail.
FASTBOOT_QUIET_S = 10.0
BUSY = 75     # exit code of a background fastboot command that was skipped because fastboot was in use


class ToolMissing(RuntimeError):
    def __init__(self, tool: str):
        super().__init__(f"{tool} was not found. Install it or set its path in Settings.")
        self.tool = tool


@dataclass
class Command:
    tool: str                       # adb, fastboot, heimdall, scrcpy, ssh-keygen, script, ...
    args: list[str]
    serial: str | None = None
    writes: bool = False            # changes the device: skipped in dry-run
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    stdin_file: str | None = None
    timeout_s: float | None = None
    note: str = ""

    def script_path(self) -> str:
        return self.args[0] if self.tool == "script" else ""


@dataclass
class Result:
    code: int
    out: str = ""
    err: str = ""
    dry: bool = False
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def text(self) -> str:
        return (self.out + ("\n" if self.out and self.err else "") + self.err).strip()


class Runner(QObject):
    line = pyqtSignal(str)          # one line of output or a command echo
    command_started = pyqtSignal(str)
    command_finished = pyqtSignal(str, int)

    def __init__(self, tools, log: ActionLog | None = None, parent=None):
        super().__init__(parent)
        self.tools = tools
        self.log = log or ActionLog()
        self.dry_run = False
        self._streams: set[QProcess] = set()
        self._fastboot_lock = threading.RLock()
        self._fastboot_running = 0
        self._fastboot_last = 0.0

    # ------------------------------------------------------------ building

    def argv(self, cmd: Command) -> list[str]:
        if cmd.tool == "script":
            return hostplatform.script_command(Path(cmd.args[0])) + list(cmd.args[1:])
        base = self.tools.argv(cmd.tool)
        if base is None:
            raise ToolMissing(cmd.tool)
        serial = []
        if cmd.serial and cmd.tool in SERIAL_FLAG:
            serial = SERIAL_FLAG[cmd.tool] + [cmd.serial]
        return list(base) + serial + list(cmd.args)

    def display(self, cmd: Command) -> str:
        """The command as a person would read it (tool name, not full path)."""
        if cmd.tool == "script":
            argv = hostplatform.script_command(Path(cmd.args[0])) + list(cmd.args[1:])
        else:
            serial = SERIAL_FLAG[cmd.tool] + [cmd.serial] if cmd.serial and cmd.tool in SERIAL_FLAG else []
            argv = [cmd.tool] + serial + list(cmd.args)
        text = shlex.join(argv)
        if cmd.tool == "script" and cmd.serial:
            text = f"ANDROID_SERIAL={cmd.serial} {text}"
        if cmd.stdin_file:
            text += f" < {shlex.quote(cmd.stdin_file)}"
        return text

    def environment(self, cmd: Command) -> QProcessEnvironment:
        env = QProcessEnvironment.systemEnvironment()
        # Make vendor scripts use the same adb/fastboot deADBoot resolved.
        tool_dirs = []
        for t in ("fastboot", "adb"):
            p = self.tools.path(t)
            if p:
                d = str(Path(p).parent)
                if d not in tool_dirs:
                    tool_dirs.append(d)
        if tool_dirs:
            env.insert("PATH", hostplatform.path_sep().join(tool_dirs + [env.value("PATH", "")]))
        if cmd.serial and cmd.tool in ("script", "fastboot", "adb"):
            env.insert("ANDROID_SERIAL", cmd.serial)
        env.insert("LC_ALL", "C")
        for k, v in cmd.env.items():
            env.insert(k, v)
        return env

    # ------------------------------------------------------------ running

    def _record(self, cmd: Command, shown: str, result: str) -> None:
        if cmd.tool in DEVICE_TOOLS or cmd.serial:
            self.log.write(cmd.serial or "", shown, result)

    def fastboot_in_use(self) -> bool:
        """A foreground fastboot command is running, or finished less than FASTBOOT_QUIET_S ago."""
        return self._fastboot_running > 0 or time.monotonic() - self._fastboot_last < FASTBOOT_QUIET_S

    def run_blocking(self, cmd: Command, on_line: Callable[[str], None] | None = None,
                     cancel: threading.Event | None = None, quiet: bool = False,
                     background: bool = False) -> Result:
        """Run a command and wait for it. Fastboot commands never overlap.

        background=True is for polls: if fastboot is in use the command is skipped and returns BUSY, and it
        doesn't count as use itself."""
        if cmd.tool not in FASTBOOT_TOOLS:
            return self._run(cmd, on_line, cancel, quiet)
        if background:
            if self.fastboot_in_use() or not self._fastboot_lock.acquire(blocking=False):
                return Result(BUSY, "", "fastboot is in use by another operation")
            try:
                return self._run(cmd, on_line, cancel, quiet)
            finally:
                self._fastboot_lock.release()
        with self._fastboot_lock:
            self._fastboot_running += 1
            try:
                return self._run(cmd, on_line, cancel, quiet)
            finally:
                self._fastboot_running -= 1
                self._fastboot_last = time.monotonic()

    def _run(self, cmd: Command, on_line: Callable[[str], None] | None,
             cancel: threading.Event | None, quiet: bool) -> Result:
        shown = self.display(cmd)
        if self.dry_run and cmd.writes:
            self.line.emit(f"[dry-run] $ {shown}")
            self._record(cmd, "[dry-run] " + shown, "not executed")
            return Result(0, "", "", dry=True)
        try:
            argv = self.argv(cmd)
        except ToolMissing as exc:
            self.line.emit(f"! {exc}")
            return Result(127, "", str(exc))
        if not quiet:
            self.line.emit(f"$ {shown}")
        self.command_started.emit(shown)

        proc = QProcess()
        proc.setProgram(argv[0])
        proc.setArguments(argv[1:])
        proc.setProcessEnvironment(self.environment(cmd))
        if cmd.cwd:
            proc.setWorkingDirectory(cmd.cwd)
        if cmd.stdin_file:
            proc.setStandardInputFile(cmd.stdin_file)
        proc.start()
        if not proc.waitForStarted(15000):
            msg = f"could not start {argv[0]}: {proc.errorString()}"
            self.line.emit(f"! {msg}")
            self._record(cmd, shown, "failed to start")
            return Result(126, "", msg)
        if not cmd.stdin_file:
            proc.closeWriteChannel()

        out_parts: list[str] = []
        err_parts: list[str] = []
        buffers = {"out": "", "err": ""}
        # A read can end in the middle of a multi-byte character, so the decoders keep the leftover bytes for
        # the next read. Decoding each read on its own garbled non-English file names.
        decoders = {k: codecs.getincrementaldecoder("utf-8")(errors="replace") for k in buffers}
        started = time.monotonic()
        timed_out = False

        def drain(final: bool = False) -> None:
            for key, data in (("out", proc.readAllStandardOutput()), ("err", proc.readAllStandardError())):
                chunk = decoders[key].decode(bytes(data), final)
                if not chunk and not final:
                    continue
                (out_parts if key == "out" else err_parts).append(chunk)
                buf = buffers[key] + chunk
                pieces = buf.replace("\r", "\n").split("\n")
                buffers[key] = "" if final else pieces.pop()
                for piece in pieces:
                    if piece.strip():
                        if not quiet:
                            self.line.emit(piece)
                        if on_line:
                            on_line(piece)

        while proc.state() != QProcess.ProcessState.NotRunning:
            proc.waitForReadyRead(200)
            drain()
            if cancel is not None and cancel.is_set():
                proc.kill()
                proc.waitForFinished(3000)
                break
            if cmd.timeout_s and time.monotonic() - started > cmd.timeout_s:
                proc.kill()
                proc.waitForFinished(3000)
                timed_out = True
                break
        proc.waitForFinished(1000)
        drain(final=True)
        if timed_out:
            err_parts.append("\n[timed out]")
        if proc.exitStatus() == QProcess.ExitStatus.CrashExit:
            code = -2 if not (cancel and cancel.is_set()) else -15
        else:
            code = proc.exitCode()
        self.command_finished.emit(shown, code)
        self._record(cmd, shown, f"exit {code}")
        if not quiet and code != 0:
            self.line.emit(f"! exit code {code}")
        return Result(code, "".join(out_parts), "".join(err_parts), timed_out=timed_out)

    def start(self, cmd: Command, on_line: Callable[[str], None] | None = None,
              on_finished: Callable[[int], None] | None = None, quiet: bool = False) -> QProcess | None:
        """Start a long-running process (logcat, scrcpy). Must be called from the GUI thread."""
        shown = self.display(cmd)
        if self.dry_run and cmd.writes:
            self.line.emit(f"[dry-run] $ {shown}")
            if on_finished:
                on_finished(0)
            return None
        try:
            argv = self.argv(cmd)
        except ToolMissing as exc:
            self.line.emit(f"! {exc}")
            if on_finished:
                on_finished(127)
            return None
        self.line.emit(f"$ {shown}")
        proc = QProcess(self)
        proc.setProgram(argv[0])
        proc.setArguments(argv[1:])
        proc.setProcessEnvironment(self.environment(cmd))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        buf = {"s": ""}
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

        def show(piece: str) -> None:
            piece = piece.rstrip("\r")
            if on_line:
                on_line(piece)
            elif not quiet:
                self.line.emit(piece)

        def ready() -> None:
            pieces = (buf["s"] + decoder.decode(bytes(proc.readAllStandardOutput()))).split("\n")
            buf["s"] = pieces.pop()
            for piece in pieces:
                show(piece)

        def done(code: int, _status) -> None:
            ready()
            if buf["s"]:
                show(buf["s"])          # a last line without a newline, often the error that explains the exit
                buf["s"] = ""
            self._streams.discard(proc)
            self._record(cmd, shown, f"exit {code}")
            if on_finished:
                on_finished(code)
            proc.deleteLater()

        def error(err: QProcess.ProcessError) -> None:
            # Qt emits finished for everything except a program that never started.
            if err != QProcess.ProcessError.FailedToStart:
                return
            self._streams.discard(proc)
            self.line.emit(f"! could not start {argv[0]}: {proc.errorString()}")
            self._record(cmd, shown, "failed to start")
            if on_finished:
                on_finished(126)
            proc.deleteLater()

        proc.readyReadStandardOutput.connect(ready)
        proc.finished.connect(done)
        proc.errorOccurred.connect(error)
        self._streams.add(proc)
        proc.start()
        self._record(cmd, shown, "started")
        return proc

    def stop_all(self) -> None:
        for proc in list(self._streams):
            proc.kill()
            proc.waitForFinished(2000)


def remote_quote(*parts: str) -> str:
    """Join arguments into one string for the *device's* shell (adb shell takes one string)."""
    return " ".join(shlex.quote(p) for p in parts)


def env_path_list() -> list[str]:
    return os.environ.get("PATH", "").split(os.pathsep)
