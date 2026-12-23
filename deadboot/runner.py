"""The one place every external tool call goes through.

Commands are argument lists, never shell strings. The runner adds the device
serial, streams output to the log pane, writes device commands to the action
log, and supports a dry-run mode that prints instead of executing.

Two ways to run:
  run_blocking(cmd)  for worker threads (QThread jobs) and tests
  start(cmd, ...)    asynchronous, for long-lived streams like logcat and scrcpy

run_blocking uses subprocess and start uses QProcess, and that split matters. A Qt object destroyed on a worker
thread waits for a lock inside Qt while holding Python's. If the window holds the Qt one and wants Python's at that
moment, the whole program freezes for good. So no Qt objects on worker threads, signals excepted.
"""

from __future__ import annotations

import codecs
import os
import queue
import shlex
import subprocess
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
# How long to wait for the last output after a program ended. The adb server that a first adb command starts can
# inherit its output pipe and keep it open for hours, so waiting for the end of the pipe is not an option.
LAST_OUTPUT_S = 0.5
KILL_WAIT_S = 3.0       # a program stuck in the USB driver may ignore being killed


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

    def environment(self, cmd: Command) -> dict[str, str]:
        """What the command's environment changes compared to deADBoot's own."""
        env = {}
        # Make vendor scripts use the same adb/fastboot deADBoot resolved.
        tool_dirs = []
        for t in ("fastboot", "adb"):
            p = self.tools.path(t)
            if p:
                d = str(Path(p).parent)
                if d not in tool_dirs:
                    tool_dirs.append(d)
        if tool_dirs:
            env["PATH"] = hostplatform.path_sep().join(tool_dirs + [os.environ.get("PATH", "")])
        if cmd.serial and cmd.tool in ("script", "fastboot", "adb"):
            env["ANDROID_SERIAL"] = cmd.serial
        env["LC_ALL"] = "C"
        env.update(cmd.env)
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

        try:
            proc = self._popen(cmd, argv)
        except (OSError, ValueError) as exc:
            msg = f"could not start {argv[0]}: {exc}"
            self.line.emit(f"! {msg}")
            self._record(cmd, shown, "failed to start")
            return Result(126, "", msg)
        chunks: queue.SimpleQueue = queue.SimpleQueue()
        for key, pipe in (("out", proc.stdout), ("err", proc.stderr)):
            threading.Thread(target=_read_pipe, args=(pipe, key, chunks), daemon=True).start()

        out_parts: list[str] = []
        err_parts: list[str] = []
        buffers = {"out": "", "err": ""}
        # A read can end in the middle of a multi-byte character, so the decoders keep the leftover bytes for
        # the next read. Decoding each read on its own garbled non-English file names.
        decoders = {k: codecs.getincrementaldecoder("utf-8")(errors="replace") for k in buffers}

        def feed(key: str, data: bytes, final: bool = False) -> None:
            chunk = decoders[key].decode(data, final)
            (out_parts if key == "out" else err_parts).append(chunk)
            pieces = (buffers[key] + chunk).replace("\r", "\n").split("\n")
            buffers[key] = "" if final else pieces.pop()
            for piece in pieces:
                if piece.strip():
                    if not quiet:
                        self.line.emit(piece)
                    if on_line:
                        on_line(piece)

        started = time.monotonic()
        timed_out = killed = False
        give_up: float | None = None        # set once the program ended or was killed
        open_pipes = 2
        while open_pipes or proc.poll() is None:
            try:
                if open_pipes:
                    key, data = chunks.get(timeout=0.2)
                    if data:
                        feed(key, data)
                    else:
                        open_pipes -= 1
                else:
                    proc.wait(0.2)
            except (queue.Empty, subprocess.TimeoutExpired):
                pass
            now = time.monotonic()
            if give_up is not None:
                if now > give_up and chunks.empty():
                    break
            elif proc.poll() is not None:
                give_up = now + LAST_OUTPUT_S
            elif cancel is not None and cancel.is_set():
                killed = True
            elif cmd.timeout_s and now - started > cmd.timeout_s:
                killed = timed_out = True
            if killed and give_up is None:
                proc.kill()
                give_up = now + KILL_WAIT_S
        for key in buffers:
            feed(key, b"", final=True)
        if timed_out:
            err_parts.append("\n[timed out]")
        code = proc.poll()
        # Ended by a signal is negative on Linux. Windows reports a crash as an NTSTATUS, 0xC0000005 for example.
        if killed or code is None or code < 0 or code >= 0x80000000:
            code = -2 if not (cancel and cancel.is_set()) else -15
        self.command_finished.emit(shown, code)
        self._record(cmd, shown, f"exit {code}")
        if not quiet and code != 0:
            self.line.emit(f"! exit code {code}")
        return Result(code, "".join(out_parts), "".join(err_parts), timed_out=timed_out)

    def _popen(self, cmd: Command, argv: list[str]) -> subprocess.Popen:
        stdin = open(cmd.stdin_file, "rb") if cmd.stdin_file else None
        try:
            return subprocess.Popen(argv, stdin=stdin or subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, cwd=cmd.cwd or None,
                                    env={**os.environ, **self.environment(cmd)},
                                    # Without this, Windows flashes a console window for every command.
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        finally:
            if stdin:
                stdin.close()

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
        env = QProcessEnvironment.systemEnvironment()
        for name, value in self.environment(cmd).items():
            env.insert(name, value)
        proc.setProcessEnvironment(env)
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


def _read_pipe(pipe, key: str, chunks: queue.SimpleQueue) -> None:
    """Pass on what a program prints as it prints it. An empty chunk means the pipe is closed."""
    with pipe:
        while data := pipe.read1(65536):
            chunks.put((key, data))
    chunks.put((key, b""))


def remote_quote(*parts: str) -> str:
    """Join arguments into one string for the *device's* shell (adb shell takes one string)."""
    return " ".join(shlex.quote(p) for p in parts)


def env_path_list() -> list[str]:
    return os.environ.get("PATH", "").split(os.pathsep)
