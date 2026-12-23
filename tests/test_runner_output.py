"""Reading a real child process: characters split across reads, timeouts in seconds, programs that don't start."""

import sys

import pytest

from deadboot.runner import Command


@pytest.fixture
def python_runner(runner, monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    monkeypatch.setattr(runner.tools, "argv", lambda _n: [sys.executable], raising=False)
    runner.qapp = app
    return runner


def spin_until(app, condition, seconds=5.0):
    import time
    end = time.time() + seconds
    while time.time() < end and not condition():
        app.processEvents()
        time.sleep(0.005)
    return condition()


BYTE_BY_BYTE = ("import sys, time\n"
                "for b in '/sdcard/M\\u00fcsik/\\u65e5\\u672c.mp3'.encode():\n"
                "    sys.stdout.buffer.write(bytes([b])); sys.stdout.buffer.flush(); time.sleep(0.003)\n")


def test_file_names_split_between_two_reads(python_runner):
    r = python_runner.run_blocking(Command("py", ["-c", BYTE_BY_BYTE]), quiet=True)
    assert r.out.strip() == "/sdcard/M\u00fcsik/\u65e5\u672c.mp3"


def test_a_chatty_command_gets_its_whole_timeout(python_runner):
    """Every read used to count as 0.2 s, so 25 lines of output used up a 5 second timeout."""
    code = "import time\nfor i in range(60): print(i, flush=True); time.sleep(0.02)"
    r = python_runner.run_blocking(Command("py", ["-c", code], timeout_s=20), quiet=True)
    assert r.ok and not r.timed_out and r.out.split()[-1] == "59"


def test_a_real_timeout_says_so(python_runner):
    r = python_runner.run_blocking(Command("py", ["-c", "import time; time.sleep(30)"], timeout_s=0.5), quiet=True)
    assert r.timed_out and not r.ok and "[timed out]" in r.err


def test_a_program_that_cannot_start_is_reported(python_runner, monkeypatch):
    monkeypatch.setattr(python_runner.tools, "argv", lambda _n: ["/nonexistent/scrcpy"])
    codes = []
    python_runner.start(Command("scrcpy", []), on_finished=codes.append)
    assert spin_until(python_runner.qapp, lambda: codes)
    assert codes == [126] and not python_runner._streams


def test_the_last_line_without_a_newline_is_shown(python_runner):
    lines, codes = [], []
    python_runner.start(Command("py", ["-c", "import sys; sys.stderr.write('ERROR: no device')"]),
                        on_line=lines.append, on_finished=codes.append)
    assert spin_until(python_runner.qapp, lambda: codes)
    assert lines == ["ERROR: no device"]


# ---------------------------------------------------------------- commands on worker threads

def test_no_qt_object_is_made_for_a_background_command(python_runner, monkeypatch):
    """Destroying a QProcess on a worker thread could freeze the whole window for good (see runner.py)."""
    from deadboot import runner as module

    def refuse(*_a):
        raise AssertionError("run_blocking runs on worker threads and must not use Qt objects")
    monkeypatch.setattr(module, "QProcess", refuse)
    monkeypatch.setattr(module, "QProcessEnvironment", refuse)
    assert python_runner.run_blocking(Command("py", ["-c", "print('hi')"]), quiet=True).out.strip() == "hi"


def test_a_child_left_running_does_not_hold_up_the_command(python_runner):
    """The first adb command starts a server that can inherit the output pipe and keep it open."""
    import time
    code = ("import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'])\n"
            "print('server started')")
    started = time.monotonic()
    r = python_runner.run_blocking(Command("py", ["-c", code]), quiet=True)
    assert r.ok and r.out.strip() == "server started"
    assert time.monotonic() - started < 6


def test_stop_ends_the_command(python_runner):
    import threading
    import time
    cancel = threading.Event()
    lines = []

    def on_line(line):
        lines.append(line)
        cancel.set()
    started = time.monotonic()
    r = python_runner.run_blocking(Command("py", ["-c", "import time; print('go', flush=True); time.sleep(30)"]),
                                   on_line=on_line, cancel=cancel, quiet=True)
    assert r.code == -15 and not r.timed_out and lines == ["go"]
    assert time.monotonic() - started < 10


def test_exit_code_both_outputs_input_file_and_folder(python_runner, tmp_path):
    (tmp_path / "in.bin").write_bytes(b"from a file")
    code = ("import os, sys; print(sys.stdin.read(), os.path.basename(os.getcwd()), os.environ['ANDROID_SERIAL'],"
            " os.environ['LC_ALL']); print('problem', file=sys.stderr); sys.exit(3)")
    folder = tmp_path / "a folder (1)"
    folder.mkdir()
    r = python_runner.run_blocking(Command("py", ["-c", code], stdin_file=str(tmp_path / "in.bin"), cwd=str(folder),
                                           env={"ANDROID_SERIAL": "SER1"}), quiet=True)
    assert r.code == 3 and r.out.strip() == "from a file a folder (1) SER1 C" and r.err.strip() == "problem"


def test_a_command_without_input_does_not_wait_for_any(python_runner):
    r = python_runner.run_blocking(Command("py", ["-c", "import sys; print(repr(sys.stdin.read()))"], timeout_s=20),
                                   quiet=True)
    assert r.ok and r.out.strip() == "''"


def test_a_background_command_that_cannot_start(python_runner, monkeypatch):
    monkeypatch.setattr(python_runner.tools, "argv", lambda _n: ["/nonexistent/adb"])
    r = python_runner.run_blocking(Command("adb", ["devices"]), quiet=True)
    assert r.code == 126 and "/nonexistent/adb" in r.err


def test_a_tool_path_with_forward_slashes(python_runner, monkeypatch):
    """What the file dialog in Settings returns on Windows."""
    monkeypatch.setattr(python_runner.tools, "argv", lambda _n: [sys.executable.replace("\\", "/")])
    assert python_runner.run_blocking(Command("py", ["-c", "print(1)"]), quiet=True).out.strip() == "1"


def test_a_lot_of_output_arrives_whole(python_runner):
    code = "import sys\nfor i in range(200000): sys.stdout.write(f'{i}\\n')"
    r = python_runner.run_blocking(Command("py", ["-c", code]), quiet=True)
    assert r.ok and r.out.split() == [str(i) for i in range(200000)]
