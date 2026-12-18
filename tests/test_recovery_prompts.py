"""Recovery hides from adb, and the person gets step-by-step instructions while a step waits on the phone.

Reported: after the ROM sideload, the recipe sent adb reboot recovery while the phone was still installing,
then waited forever for adb to see recovery. Lineage Recovery keeps adb off on its main menu, and nothing
on screen said what to do.
"""

import tomllib

from test_reboot_unlock_waits import ScriptedOps, clock  # noqa: F401  (clock is a fixture)

from deadboot import hostplatform, ops as ops_mod, recipes
from deadboot.runner import Result


def _prompts(o):
    shown, closed = [], []
    o.on_prompt = shown.append
    o.on_prompt_done = lambda: closed.append(True)
    return shown, closed


def test_sideload_waits_for_the_install_to_finish(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, ["sideload"] * 6 + [None])
    shown, closed = _prompts(o)
    start = clock.now
    assert o.sideload("/f/lineage.zip").ok
    assert o.states == [None]                                   # waited until the phone left sideload
    assert clock.now - start >= 10
    assert "47%" in shown[0] and "lineage.zip" in shown[0] and closed == [True]


def test_sideload_transfer_cut_short_still_counts(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, [None], {"adb sideload /f/mtg.zip": [Result(1, "Total xfer: 1.00x", "")]})
    assert o.sideload("/f/mtg.zip", accept_unsigned=True).ok


def test_reboot_to_hidden_recovery_is_trusted_once_the_phone_went_down(runner, clock):  # noqa: F811
    # From sideload: the phone drops off and never shows up to adb again (recovery main menu, adb off).
    o = ScriptedOps(runner, clock, ["sideload", None])
    r = o.reboot("recovery")
    assert r.ok and o.ran == ["adb reboot recovery"]


def test_reboot_to_recovery_seen_in_sideload_counts(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, ["bootloader", None, "sideload"])
    assert o.reboot("recovery").ok


def test_recovery_reboot_that_never_happened_fails(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, ["recovery"])
    r = o.reboot("recovery")
    assert not r.ok and "Resume" in r.err


def test_unlock_shows_and_closes_instructions(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, ["bootloader"], unlocked=["no", "no", "yes"])
    shown, closed = _prompts(o)
    assert o.unlock().ok
    assert shown == [ops_mod.UNLOCK_PROMPT] and closed == [True]
    assert "volume" in shown[0] and "power" in shown[0]


class _Callbacks:
    def __init__(self, answer=True):
        self.answer = answer
        self.waits = []

    def wait(self, message, until):
        self.waits.append((message, until))
        return self.answer

    def step(self, index, text):
        pass


def _ctx(o, callbacks):
    text = 'name = "x"\n\n[[steps]]\naction = "reboot"\nto = "recovery"\n'
    r = recipes.validate(tomllib.loads(text), text, "x.toml")
    ctx = recipes.Context(r, {}, o)
    ctx.callbacks = callbacks
    return ctx, r.steps[0]


def test_recipe_reboot_to_recovery_asks_when_the_phone_is_hidden(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, [None])
    cb = _Callbacks()
    ctx, step = _ctx(o, cb)
    ok, _ = recipes.run_step(ctx, 0, step)
    assert ok and o.ran == []
    assert cb.waits == [(ops_mod.RECOVERY_HIDDEN_PROMPT, None)]
    assert "Advanced" in cb.waits[0][0] and "Reboot to recovery" in cb.waits[0][0]


def test_recipe_reboot_to_recovery_stop_stops(runner, clock):  # noqa: F811
    ctx, step = _ctx(ScriptedOps(runner, clock, [None]), _Callbacks(answer=False))
    ok, msg = recipes.run_step(ctx, 0, step)
    assert not ok and "stopped" in msg


def test_recipe_reboot_to_recovery_uses_adb_when_visible(runner, clock):  # noqa: F811
    o = ScriptedOps(runner, clock, ["recovery", "recovery", None, "recovery"])
    cb = _Callbacks()
    ctx, step = _ctx(o, cb)
    ok, _ = recipes.run_step(ctx, 0, step)
    assert ok and o.ran == ["adb reboot recovery"] and cb.waits == []


def test_wait_for_recovery_accepts_sideload():
    assert recipes.wait_accepts("recovery") == {"recovery", "sideload"}
    assert recipes.wait_accepts("fastboot") == {"bootloader", "fastbootd"}
    assert recipes.wait_accepts("sideload") == {"sideload"}
    assert "Apply from ADB" in recipes.WAIT_HINTS["sideload"]


def test_step_summary_keeps_lists_on_one_line():
    s = recipes.step_summary({"action": "wait", "message": "Line one.\n\n1. Tap this.\n" + "x" * 200,
                              "until": "sideload"})
    assert "\n" not in s and s.startswith("wait  message=Line one. 1. Tap this.") and s.endswith("until=sideload")
    assert len(s) < 140


def test_shipped_recipes_spell_out_the_taps():
    d = hostplatform.data_resource("recipes")
    mtg = recipes.load(d / "lineageos-mindthegapps.toml")
    waits = [s["message"] for s in mtg.steps if s["action"] == "wait"]
    assert len(waits) == 2 and all("1." in w and "Apply from ADB" in w for w in waits)
    assert "Signature verification failed" in waits[1]
    gos = recipes.load(d / "grapheneos-pixel.toml")
    actions = [s["action"] for s in gos.steps]
    # unlock and lock wait for the phone themselves now; no extra wait step straight after them
    for a in ("unlock", "lock"):
        assert actions[actions.index(a) + 1] != "wait"
