"""A/B devices with no recovery partition: LineageOS ships boot.img or vendor_boot.img as the recovery.

Pixel 6 Pro (raven) and Pixel 9 Pro (caiman) take vendor_boot.img flashed to vendor_boot. Pixel 4a 5G-era
devices such as sunfish take boot.img flashed to boot. Devices with a recovery partition keep the old
behavior: the image is booted once and nothing is written.
"""

import tomllib

from deadboot import hostplatform, packages, recipes
from deadboot.ops import DeviceOps
from deadboot.runner import Result


class FakeFastbootOps(DeviceOps):
    """Real DeviceOps logic, with the phone's answers scripted and every command recorded."""

    def __init__(self, runner, getvars: dict[str, str]):
        super().__init__(runner, "SER1")
        self.getvars = getvars
        self.ran: list[list[str]] = []

    def getvar(self, name):
        return self.getvars.get(name)

    def state(self):
        return "bootloader"

    def _exec(self, cmd, wipes=False, on_line=None):
        self.ran.append([cmd.tool] + list(cmd.args))
        return Result(0, "", "")


NO_RECOVERY = {"current-slot": "a", "has-slot:boot": "yes", "has-slot:vendor_boot": "yes",
               "has-slot:recovery": "no", "is-logical:boot": "no", "is-logical:vendor_boot": "no"}
WITH_RECOVERY = {"current-slot": "", "partition-size:recovery": "0x4000000", "is-logical:recovery": "no"}


def _img(tmp_path, name, magic):
    p = tmp_path / name
    p.write_bytes(magic + b"\0" * 56)
    return str(p)


def test_header_kind(tmp_path):
    assert packages.image_header_kind(_img(tmp_path, "boot.img", b"ANDROID!")) == "boot"
    assert packages.image_header_kind(_img(tmp_path, "vendor_boot.img", b"VNDRBOOT")) == "vendor_boot"
    assert packages.image_header_kind(_img(tmp_path, "junk.img", b"PK\3\4abcd")) == ""
    assert packages.image_header_kind(tmp_path / "missing.img") == ""


def test_vendor_boot_recovery_is_flashed_not_booted(runner, tmp_path):
    img = _img(tmp_path, "vendor_boot.img", b"VNDRBOOT")
    ops = FakeFastbootOps(runner, NO_RECOVERY)
    r, part = ops.install_recovery(img)
    assert r.ok and part == "vendor_boot"
    assert ["fastboot", "flash", "vendor_boot_a", img] in ops.ran
    assert ["fastboot", "reboot", "recovery"] == ops.ran[-1]
    assert not any(c[:2] == ["fastboot", "boot"] for c in ops.ran)


def test_boot_img_recovery_goes_to_boot_without_recovery_partition(runner, tmp_path):
    img = _img(tmp_path, "boot.img", b"ANDROID!")
    ops = FakeFastbootOps(runner, NO_RECOVERY)
    r, part = ops.install_recovery(img)
    assert r.ok and part == "boot"
    assert ops.ran == [["fastboot", "flash", "boot_a", img], ["fastboot", "reboot", "recovery"]]


def test_recovery_partition_still_boots_once(runner, tmp_path):
    img = _img(tmp_path, "recovery.img", b"ANDROID!")
    ops = FakeFastbootOps(runner, WITH_RECOVERY)
    r, part = ops.install_recovery(img)
    assert r.ok and part == ""
    assert ops.ran == [["fastboot", "boot", img]]


def test_ab_recovery_partition_counts(runner, tmp_path):
    ops = FakeFastbootOps(runner, {"has-slot:recovery": "yes"})
    assert ops.has_recovery_partition() is True
    assert FakeFastbootOps(runner, NO_RECOVERY).has_recovery_partition() is False


def test_not_a_boot_image_writes_nothing(runner, tmp_path):
    img = _img(tmp_path, "lineage.zip.img", b"PK\3\4abcd")
    ops = FakeFastbootOps(runner, NO_RECOVERY)
    r, part = ops.install_recovery(img)
    assert not r.ok and part == "" and ops.ran == []


def _shipped(name):
    return recipes.load(hostplatform.data_resource("recipes") / f"{name}.toml")


def _cmds(items):
    return [i.text for i in items if i.kind == "cmd"]


def test_lineage_plan_with_extra_images(runner):
    """caiman-style: boot, dtbo and vendor_kernel_boot as extras, vendor_boot.img as the recovery."""
    r = _shipped("lineageos-mindthegapps")
    items = recipes.plan(r, {"recovery": "/f/vendor_boot.img", "rom": "/f/lineage.zip", "gapps": "/f/mtg.zip",
                             "extra_boot": "/f/boot.img", "extra_dtbo": "/f/dtbo.img",
                             "extra_vendor_kernel_boot": "/f/vendor_kernel_boot.img"}, runner, "SER1")
    cmds = _cmds(items)
    assert cmds[:5] == [
        "adb -s SER1 reboot bootloader",
        "fastboot -s SER1 flash 'boot_<active slot>' /f/boot.img",
        "fastboot -s SER1 flash 'dtbo_<active slot>' /f/dtbo.img",
        "fastboot -s SER1 flash 'vendor_kernel_boot_<active slot>' /f/vendor_kernel_boot.img",
        "fastboot -s SER1 reboot bootloader",
    ]
    assert sum("Skipped" in i.text for i in items) == 2          # vendor_boot and vbmeta extras left empty


def test_skipped_optional_step_needs_nothing(runner, tmp_path):
    text = ('name = "x"\n\n[[inputs]]\nid = "dtbo"\nkind = "file"\noptional = true\n\n'
            '[[steps]]\naction = "flash"\npartition = "dtbo"\nimage = "{dtbo}"\n')
    r = recipes.validate(tomllib.loads(text), text, "x.toml")
    ops = FakeFastbootOps(runner, NO_RECOVERY)
    ctx = recipes.Context(r, {"dtbo": ""}, ops)
    ok, _ = recipes.run_step(ctx, 0, r.steps[0])
    assert ok and ops.ran == []


def test_precheck_refuses_non_image_recovery(runner, payload_zip, tmp_path):
    r = _shipped("lineageos-microg")
    bad = tmp_path / "recovery.img"
    bad.write_bytes(b"not an image")
    ops = DeviceOps(runner, "SER1", planning=True)
    pc = recipes.precheck(r, {"recovery": str(bad), "rom": str(payload_zip)}, {}, ops, None, "komodo",
                          80, 30, "unlocked")
    assert not pc.ok and any("not an Android boot" in p for p in pc.problems)


def test_unedited_old_recipe_copy_is_updated(monkeypatch):
    import hashlib
    recipes.install_examples()
    target = hostplatform.recipes_dir() / "lineageos-mindthegapps.toml"
    old = b"an older shipped version"
    monkeypatch.setitem(recipes.SHIPPED_BEFORE, "lineageos-mindthegapps.toml", {hashlib.sha256(old).hexdigest()})
    target.write_bytes(old)
    assert recipes.install_examples() == 1
    assert "install_recovery" in target.read_text()
    target.write_text("# my own edits\n")                     # edited copies are never touched
    assert recipes.install_examples() == 0
    assert target.read_text() == "# my own edits\n"


def test_editor_keeps_optional_and_hash():
    """The recipe editor used to drop optional (and hash) on save, so extras became required."""
    r = _shipped("lineageos-mindthegapps")
    shown = [recipes.format_input_line(i) for i in r.inputs]
    assert "extra_dtbo | Extra image: dtbo.img, only if the install page lists it | file | optional" in shown
    assert not any(line.startswith("recovery |") and line.endswith("optional") for line in shown)
    previous = [dict(i) for i in r.inputs]
    previous[0]["hash"] = "ab" * 32
    back = recipes.parse_input_lines("\n".join(shown), previous)
    assert back == previous


def test_editor_optional_column_parsing():
    back = recipes.parse_input_lines("a | A | file | optional\nb | B | file\nc\n\n | no id\nd | D | apk | yes\n")
    assert back == [{"id": "a", "label": "A", "kind": "file", "optional": True},
                    {"id": "b", "label": "B", "kind": "file"},
                    {"id": "c"},
                    {"id": "d", "label": "D", "kind": "apk", "optional": True}]
