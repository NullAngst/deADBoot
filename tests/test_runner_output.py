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
