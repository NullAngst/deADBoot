"""Unpacking .ab files: one refused or unwritable entry must not cost the rest of the backup."""

import io
import tarfile

from deadboot import abfile, hostplatform


def backup(tmp_path, names, cut=0):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for name in names:
            info = tarfile.TarInfo(name)
            if name.endswith("lib"):
                info.type, info.linkname = tarfile.SYMTYPE, "/data/data/x/lib"
                tf.addfile(info)
            else:
                info.size = 3
                tf.addfile(info, io.BytesIO(b"123"))
        end = buf.tell()
    raw = buf.getvalue()[:end - cut]
    return abfile.to_tar(abfile.make_test_ab(raw, tmp_path / "b.ab"), tmp_path / "b.tar")


def test_entries_after_a_refused_link_are_extracted(tmp_path):
    skipped = []
    out = tmp_path / "out"
    n = abfile.extract_tar(backup(tmp_path, ["apps/x/a", "apps/x/lib", "apps/x/z"]), out, skipped)
    assert n == 2 and skipped == ["apps/x/lib"] and (out / "apps/x/z").read_bytes() == b"123"


def test_a_backup_cut_short_keeps_what_was_read(tmp_path):
    skipped = []
    out = tmp_path / "out"
    n = abfile.extract_tar(backup(tmp_path, ["apps/x/a", "apps/x/b"], cut=700), out, skipped)
    assert n == 1 and (out / "apps/x/a").read_bytes() == b"123"


def test_the_count_leaves_out_files_that_were_already_there(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "mine.txt").write_text("x")
    assert abfile.extract_tar(backup(tmp_path, ["apps/x/a"]), out) == 1


def test_windows_names_are_rewritten(tmp_path, monkeypatch):
    """NTFS takes "a:b" as a hidden stream on a file called a, so the data seemed to vanish."""
    monkeypatch.setattr(hostplatform, "rename_pulled_files", lambda: True)
    out = tmp_path / "out"
    assert abfile.extract_tar(backup(tmp_path, ["apps/x/a:b"]), out) == 1
    assert (out / "apps/x/a_b").is_file() and "a:b" in (out / "renamed-files.txt").read_text()
