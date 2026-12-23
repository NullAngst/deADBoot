"""Choosing the right stock and patched boot images."""

import struct
import zipfile
import zlib

import pytest

from deadboot import magisk, packages, recipes
from deadboot.runner import Result
from test_reboot_unlock_waits import ScriptedOps, clock  # noqa: F401


def boot_image(ramdisk: bytes, version=4, page=4096) -> bytes:
    kernel = b"K" * 5000
    if version >= 3:
        header = b"ANDROID!" + struct.pack("<II", len(kernel), len(ramdisk)) + b"\0" * 24 + struct.pack("<I", version)
    else:
        header = b"ANDROID!" + struct.pack("<IIII", len(kernel), 0, len(ramdisk), 0) + b"\0" * 12 + \
            struct.pack("<II", page, version)
    out = header.ljust(page, b"\0")
    out += kernel.ljust(-(-len(kernel) // page) * page, b"\0")
    return out + ramdisk


def gz(data: bytes) -> bytes:
    c = zlib.compressobj(wbits=31)
    return c.compress(data) + c.flush()


@pytest.mark.parametrize("version", [0, 2, 3, 4])
def test_a_patched_image_is_recognised(tmp_path, version):
    f = tmp_path / "b.img"
    f.write_bytes(boot_image(gz(b"init\0.backup/.magisk\0overlay.d"), version))
    assert magisk.looks_patched(f)
    f.write_bytes(boot_image(gz(b"init\0first_stage_ramdisk"), version))
    assert not magisk.looks_patched(f)


def test_odd_files_are_not_called_patched(tmp_path):
    f = tmp_path / "b.img"
    for data in (b"", b"ANDROID!", b"ANDROID!" + b"\0" * 56, b"\x02\x21\x4c\x18" * 40):
        f.write_bytes(data)
        assert not magisk.looks_patched(f)


def root_ctx(runner, clock, factory_zip, before, after):  # noqa: F811
    props = {"ro.build.id": "AP4A.250105.002", "ro.build.fingerprint": "f", "ro.product.device": "caiman",
             "ro.boot.slot_suffix": "_a", "ro.build.version.incremental": "1"}
    ops = ScriptedOps(runner, clock, ["bootloader"])
    ops.getprop = lambda: props
    ops.reboot = lambda *_a, **_k: Result(0, "", "")
    ops.root_available = lambda: True
    ops.has_init_boot = lambda: "yes"
    ops.package_installed = lambda _p: True
    listing = iter([before, after])
    ops.list_download_dir = lambda: next(listing)
    ops.pulled = []

    def pull(remote, local, **_k):
        ops.pulled.append(remote)
        with open(local, "wb") as fh:
            fh.write(b"ANDROID!" + b"\1" * 56)
        return Result(0, "", "")

    ops.pull = pull
    ops.read_partition_as_root = lambda *_a: pytest.fail("a rooted phone's partition holds the patched image")
    ctx = recipes.Context(recipes.Recipe(name="t"), {}, ops)

    class Yes:
        def wait(self, *_a):
            return True

        def step(self, *_a):
            pass

    ctx.callbacks = Yes()
    return ctx


def test_recipe_uses_the_package_even_on_a_rooted_phone(runner, clock, factory_zip):  # noqa: F811
    ctx = root_ctx(runner, clock, factory_zip, [], ["magisk_patched-28100_new.img"])
    ok, msg = recipes.magisk_root(ctx, str(factory_zip))
    assert ok, msg


def test_recipe_never_takes_an_older_patched_image(runner, clock, factory_zip):  # noqa: F811
    old = "magisk_patched-28100_zzzzz.img"
    ctx = root_ctx(runner, clock, factory_zip, [old], [old])
    ok, msg = recipes.magisk_root(ctx, str(factory_zip))
    assert not ok and "No new" in msg and ctx.ops.pulled == []


def test_phone_without_slots_answers_about_init_boot(runner, clock):  # noqa: F811
    ops = ScriptedOps(runner, clock, ["bootloader"])
    answers = {"product": "klte"}
    ops.getvar = answers.get
    assert ops.has_init_boot() == "no"
    answers.clear()
    assert ops.has_init_boot() is None          # no answer at all is not a no


def test_a_damaged_package_leaves_no_half_image(tmp_path):
    z = tmp_path / "rom.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("boot.img", b"A" * 4000)
    raw = bytearray(z.read_bytes())
    raw[200] ^= 0xFF
    z.write_bytes(raw)
    dest = tmp_path / "out" / "stock-boot.img"
    dest.parent.mkdir()
    with pytest.raises(zipfile.BadZipFile):
        packages.extract_member(z, "boot.img", dest)
    assert list(dest.parent.iterdir()) == []


def test_shared_ota_names_several_phones(make_zip):
    z = make_zip("ota.zip", {"payload.bin": b"CrAU", "META-INF/com/android/metadata":
                             "pre-device=flame|coral\npost-build=google/flame:13/A|google/coral:13/A\n"})
    info = packages.detect(z)
    assert not packages.match_device(info, "coral").blocked
    assert packages.match_device(info, "caiman").blocked
    assert packages.fingerprint_matches(info, "google/coral:13/A")
    assert not packages.fingerprint_matches(info, "google/coral:12/B")
