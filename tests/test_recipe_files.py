"""Hand-written recipe and profile files, the editor, and the window a recipe waits in."""

import threading

import pytest

from deadboot import hostplatform, profiles, recipes
from deadboot.ops import DeviceOps
from test_reboot_unlock_waits import ScriptedOps, clock  # noqa: F401


@pytest.mark.parametrize("text, line", [
    ('name = "x"\n[steps]\naction = "note"\nmessage = "hi"\n', "2"),
    ('name = "x"\n[inputs]\nid = "rom"\n[[steps]]\naction = "note"\nmessage = "hi"\n', "2"),
    ('name = "x"\ndevices = "caiman"\n[[steps]]\naction = "note"\nmessage = "hi"\n', "2"),
    ('name = "x"\n[[steps]]\naction = "flash"\npartition = 3\nimage = "x"\n', "4"),
])
def test_a_mistake_in_a_recipe_is_reported_not_fatal(text, line):
    """These ended the program at startup, since the Recipes tab loads every file as it is built."""
    folder = hostplatform.recipes_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "broken.toml").write_text(text, encoding="utf-8")
    good, errors = recipes.load_all()
    assert len(errors) == 1 and "broken.toml" in errors[0] and line in errors[0]


def test_a_recipe_that_is_not_utf8(tmp_path):
    f = tmp_path / "latin1.toml"
    f.write_bytes('name = "M\u00fcsik"'.encode("latin-1"))
    with pytest.raises(recipes.RecipeError):
        recipes.load(f)


@pytest.mark.parametrize("line", ["min_fastboot = 35.0", 'relock_supported = "no"', 'package_types = "recovery_zip"'])
def test_a_mistake_in_a_profile_is_reported_not_fatal(line):
    """relock_supported = "no" was worse than a crash: any text counts as true."""
    folder = hostplatform.data_dir() / "roms"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mine.toml").write_text(f'id = "mine"\nname = "Mine"\n{line}\n', encoding="utf-8")
    loaded, errors = profiles.load_all()
    assert "mine" not in loaded and len(errors) == 1 and "mine.toml" in errors[0]
    assert "grapheneos" in loaded


def precheck(recipe, ops, codename="caiman"):
    return recipes.precheck(recipe, {}, {}, ops, None, codename, 90, 30, "unlocked", fastboot_version=(35, 0, 2))


def test_a_file_written_into_the_recipe_is_checked(runner, clock, recovery_zip, payload_zip):  # noqa: F811
    ops = ScriptedOps(runner, clock, ["bootloader"])
    path = recovery_zip.parent / "r.toml"

    def check(file):
        return precheck(recipes.Recipe(name="t", path=path, steps=[{"action": "sideload", "file": file}]), ops)

    assert check(str(recovery_zip)).ok
    assert check(recovery_zip.name).ok                                  # relative to the recipe
    assert any("komodo" in p for p in check(str(payload_zip)).problems)  # built for another phone
    assert any("does not exist" in p for p in check("gone.zip").problems)


def test_a_new_recipe_never_replaces_another():
    steps = [{"action": "note", "message": "hi"}]
    first = recipes.save(recipes.Recipe(name="New recipe", steps=steps))
    second = recipes.save(recipes.Recipe(name="New recipe", steps=steps))
    assert first != second and first.is_file() and second.is_file()


def test_editor_can_turn_reinstall_off(window):
    from PyQt6.QtWidgets import QCheckBox
    from deadboot.ui.tabs.recipes_tab import StepEditor
    step = {"action": "install_apk", "source": "droidify"}
    ed = StepEditor(window.tabs_by_name["Recipes"], recipes.Recipe(name="t", steps=[step]))
    row = next(i for i in range(ed.fields.rowCount())
               if ed.fields.itemAt(i, ed.fields.ItemRole.LabelRole) and
               getattr(ed.fields.itemAt(i, ed.fields.ItemRole.LabelRole).widget(), "text", str)() == "reinstall")
    box = ed.fields.itemAt(row, ed.fields.ItemRole.FieldRole).widget()
    assert isinstance(box, QCheckBox) and box.isChecked()       # on is what a recipe without the key does
    box.setChecked(False)
    assert ed.steps[0]["reinstall"] is False
    box.setChecked(True)
    assert "reinstall" not in ed.steps[0]


class Waiting:
    """A recipe step waiting in its own thread, as it does in the program."""

    def __init__(self, window, runner, until=None):
        self.bridge = window.tabs_by_name["Recipes"].bridge
        self.ops = DeviceOps(runner, "PHONE_A")
        self.answers: list[bool] = []
        self.box = None
        self.bridge.ask_sig.connect(self._asked)
        self.thread = threading.Thread(
            target=lambda: self.answers.append(self.bridge.wait("Do it", until, self.ops)), daemon=True)
        self.thread.start()
        assert window.spin(lambda: self.box is not None)

    def _asked(self, req):
        self.box = req.box


def test_closing_the_wait_window_stops_the_recipe(window):
    """The X used to hide the window and leave the recipe waiting for good, out of reach of Stop."""
    w = Waiting(window, window.app.runner)
    w.box.close()
    assert window.spin(lambda: w.answers) and w.answers == [False]


def test_stop_ends_a_wait(window):
    w = Waiting(window, window.app.runner)
    w.ops.cancel.set()
    assert window.spin(lambda: w.answers) and w.answers == [False]


def test_continue_in_the_wait_window(window):
    w = Waiting(window, window.app.runner)
    w.box.buttons()[0].click()
    assert window.spin(lambda: w.answers) and w.answers == [True]


def test_an_unexpected_error_pauses_the_recipe(window, monkeypatch):
    tab = window.tabs_by_name["Recipes"]
    r = recipes.Recipe(name="t", steps=[{"action": "note", "message": "a"}, {"action": "note", "message": "b"}])

    def step(_ctx, i, _step):
        if i:
            raise KeyError("init_boot.img")
        return True, ""

    monkeypatch.setattr(recipes, "run_step", step)
    tab.execute(r, {}, 0, "PHONE_A", None, {"rom"}, "Phone A")
    assert window.spin(lambda: tab.paused)
    assert tab.paused["index"] == 1 and tab.paused["verified"] == {"rom"}
    assert tab.resume_btn.isEnabled() and not window.app.busy
