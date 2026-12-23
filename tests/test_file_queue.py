"""The Files tab's transfer queue."""

from deadboot.runner import Result
from deadboot.ui.tabs.files import QueueItem


def pull(name, folder, serial="PHONE_A"):
    return QueueItem("pull", f"/sdcard/{name}", str(folder / name), None, serial)


def test_a_second_transfer_works(window, tmp_path):
    """Checking on the finished first job reached a thread object Qt had deleted, which ended the program."""
    tab = window.tabs_by_name["Files"]
    for name in ("first", "second"):
        tab.queue.append(pull(name, tmp_path))
        tab.run_queue()
        assert window.spin(lambda: tab.queue[-1].status == "done")
        window.spin()


def test_one_bad_file_does_not_stop_the_rest(window, tmp_path):
    tab = window.tabs_by_name["Files"]
    (tmp_path / "file").write_text("in the way")
    tab.queue += [QueueItem("pull", "/sdcard/x", str(tmp_path / "file" / "x"), None, "PHONE_A"),
                  pull("good", tmp_path)]
    tab.run_queue()
    assert window.spin(lambda: tab.queue[1].status == "done")
    assert tab.queue[0].status == "failed"


def test_clearing_while_running_skips_nothing(window, tmp_path):
    import threading
    tab = window.tabs_by_name["Files"]
    second_running, go_on = threading.Event(), threading.Event()

    def answer(_serial, line):
        if "/sdcard/2" in line:
            second_running.set()
            go_on.wait(5)
        return Result(0, "", "")

    window.answer = answer
    items = [pull(str(n), tmp_path) for n in range(5)]
    tab.queue += items
    tab.run_queue()
    assert window.spin(second_running.is_set)
    window.spin()
    tab.clear_done()
    go_on.set()
    assert window.spin(lambda: all(q.status == "done" for q in items))


def test_files_added_while_running_are_sent_too(window, tmp_path):
    import threading
    tab = window.tabs_by_name["Files"]
    go_on = threading.Event()
    window.answer = lambda _s, line: go_on.wait(5) and None if "/sdcard/1" in line else None
    first, late = pull("1", tmp_path), pull("late", tmp_path)
    tab.queue.append(first)
    tab.run_queue()
    window.spin()
    tab.queue.append(late)
    tab.run_queue()
    go_on.set()
    assert window.spin(lambda: late.status == "done")


def test_dry_run_push_is_not_reported_as_done(window):
    tab = window.tabs_by_name["Files"]
    window.app.runner.dry_run = True
    tab.queue.append(QueueItem("push", "/sdcard/", "/x/file", None, "PHONE_A"))
    tab.run_queue()
    assert window.spin(lambda: tab.running is None)
    assert tab.queue[0].status == "dry run, not sent"
