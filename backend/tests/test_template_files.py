"""Template files: opaque generated names, resolved only inside the directory."""
import os
import re
import stat
import uuid

import pytest

from backend.ingest.template_files import (TemplateDirError, delete_template_file, resolve_template_file,
                                           store_template_file)

DATA = b"PK\x03\x04 pretend pptx"
REF = re.compile(r"[0-9a-f]{32}\.pptx")


@pytest.fixture
def dest(tmp_path):
    d = tmp_path / "template_files"
    d.mkdir(mode=0o700)
    return str(d)


def test_store_returns_an_opaque_name_and_writes_the_bytes(dest):
    ref = store_template_file(DATA, dest)
    assert REF.fullmatch(ref) and os.sep not in ref
    path = os.path.join(dest, ref)
    with open(path, "rb") as f:
        assert f.read() == DATA
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert os.listdir(dest) == [ref]


def test_store_creates_the_directory_and_never_reuses_a_name(tmp_path):
    dest = str(tmp_path / "new" / "dir")
    refs = {store_template_file(DATA, dest) for _ in range(20)}
    assert len(refs) == 20 and set(os.listdir(dest)) == refs


def test_store_never_overwrites_an_existing_file(dest, monkeypatch):
    taken = uuid.UUID(int=7)
    with open(os.path.join(dest, taken.hex + ".pptx"), "wb") as f:
        f.write(b"original")
    monkeypatch.setattr(uuid, "uuid4", lambda: taken)
    # Changed after review 2: no raw OSError (it carries the path); the safe error instead.
    with pytest.raises(TemplateDirError) as e:
        store_template_file(DATA, dest)
    assert str(e.value) == TemplateDirError.WRITE_FAILED and dest not in str(e.value)
    with open(os.path.join(dest, taken.hex + ".pptx"), "rb") as f:
        assert f.read() == b"original"


def test_resolve_gives_the_real_path_of_a_stored_file(dest):
    ref = store_template_file(DATA, dest)
    path = resolve_template_file(dest, ref)
    assert path == os.path.join(os.path.realpath(dest), ref)
    with open(path, "rb") as f:
        assert f.read() == DATA


# --- the directory itself must be safe (changed after review 1) -------------------------

@pytest.mark.parametrize("umask", [0, 0o022, 0o277], ids=oct)
def test_store_creates_a_missing_directory_with_mode_0700(tmp_path, umask):
    # 0: nothing masked (still private); 0o277: the umask would even take the owner's write bit.
    old = os.umask(umask)
    try:
        dest = str(tmp_path / "fresh")
        ref = store_template_file(DATA, dest)
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.lstat(dest).st_mode) == 0o700
    assert resolve_template_file(dest, ref) is not None


@pytest.fixture
def unsafe_dirs(tmp_path, dest):
    out = {}
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    out["symlinked dir"] = str(alias)
    for name, mode in (("world-writable", 0o777), ("group-writable", 0o720), ("other-writable", 0o702)):
        d = tmp_path / name
        d.mkdir()
        os.chmod(d, mode)
        out[name] = str(d)
    f = tmp_path / "a-file"
    f.write_bytes(b"x")
    out["a file"] = str(f)
    return out


def test_store_refuses_an_unsafe_directory_with_a_safe_error(unsafe_dirs):
    for label, d in unsafe_dirs.items():
        with pytest.raises(TemplateDirError) as e:
            store_template_file(DATA, d)
        assert str(e.value) == TemplateDirError.MESSAGE and d not in str(e.value), label
        if os.path.isdir(d):
            assert os.listdir(d) == [], label
    assert stat.S_IMODE(os.stat(unsafe_dirs["world-writable"]).st_mode) == 0o777  # left alone, not "fixed"


def test_resolve_and_delete_refuse_an_unsafe_directory(unsafe_dirs, dest):
    ref = store_template_file(DATA, dest)
    for label, d in unsafe_dirs.items():
        if os.path.isdir(d) and not os.path.islink(d):
            with open(os.path.join(d, ref), "wb") as f:
                f.write(DATA)
        assert resolve_template_file(d, ref) is None, label
        assert delete_template_file(d, ref) is False, label
    alias = unsafe_dirs["symlinked dir"]
    with open(os.path.join(alias, ref), "wb") as f:  # a real file reached through the link
        f.write(DATA)
    assert resolve_template_file(alias, ref) is None


def test_directory_owned_by_someone_else_is_refused(dest, monkeypatch):
    ref = store_template_file(DATA, dest)
    me = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: me + 1)
    with pytest.raises(TemplateDirError):
        store_template_file(DATA, dest)
    assert resolve_template_file(dest, ref) is None
    assert delete_template_file(dest, ref) is False


def test_template_dir_error_is_an_os_error():
    assert issubclass(TemplateDirError, OSError)


def _hex():
    return uuid.uuid4().hex


@pytest.fixture
def hostile(dest, tmp_path):
    """name -> a ref that must not resolve, each backed by something real on disk."""
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / (_hex() + ".pptx")
    secret.write_bytes(b"secret")
    (tmp_path / (_hex() + ".pptx")).write_bytes(b"one level up")
    up = [p.name for p in tmp_path.iterdir() if REF.fullmatch(p.name)][0]
    stored = store_template_file(DATA, dest)

    link_out = _hex() + ".pptx"
    os.symlink(secret, os.path.join(dest, link_out))
    link_in = _hex() + ".pptx"
    os.symlink(os.path.join(dest, stored), os.path.join(dest, link_in))
    link_dir = _hex() + ".pptx"
    os.symlink(outside, os.path.join(dest, link_dir), target_is_directory=True)
    a_dir = _hex() + ".pptx"
    os.mkdir(os.path.join(dest, a_dir))
    for wrong in (stored[:-5] + ".ppt", stored[:-5] + ".potx", stored + ".bak"):
        with open(os.path.join(dest, wrong), "wb") as f:
            f.write(DATA)
    upper = stored[:-5].upper() + ".pptx"
    dashed = str(uuid.UUID(hex=stored[:32])) + ".pptx"
    short = stored[:31] + ".pptx"
    for real in (dashed, short):  # a real regular file, so only the name rule can refuse it
        with open(os.path.join(dest, real), "wb") as f:
            f.write(DATA)
    return {
        "absolute path": os.path.join(dest, stored),
        "absolute outside": str(secret),
        "dot-dot": "../x",
        "dot-dot to a ref-shaped file": "../" + up,
        "symlink outside": link_out,
        "symlink inside": link_in,
        "symlinked dir": link_dir,
        "directory named like a ref": a_dir,
        "wrong ext ppt": stored[:-5] + ".ppt",
        "wrong ext potx": stored[:-5] + ".potx",
        "extra ext": stored + ".bak",
        "uppercase hex": upper,
        "uuid with dashes": dashed,
        "NUL byte": stored[:10] + "\x00" + stored[11:],
        "NUL suffix": stored + "\x00",
        "trailing newline": stored + "\n",
        "missing": _hex() + ".pptx",
        "empty": "",
        "short hex": short,
        "None": None,
        "bytes": stored.encode(),
        "int": 1,
    }


def test_every_hostile_ref_resolves_to_none(dest, hostile):
    got = {name: resolve_template_file(dest, ref) for name, ref in hostile.items()}
    assert got == {name: None for name in hostile}


def test_uppercase_hex_does_not_resolve_even_on_a_case_insensitive_file_system(dest):
    ref = store_template_file(DATA, dest)
    upper = ref[:-5].upper() + ".pptx"
    with open(os.path.join(dest, upper), "wb") as f:
        f.write(DATA)
    assert resolve_template_file(dest, upper) is None
    assert resolve_template_file(dest, ref) is not None


def test_resolve_with_a_missing_or_bad_directory_is_none(tmp_path):
    ref = _hex() + ".pptx"
    assert resolve_template_file(str(tmp_path / "nope"), ref) is None
    assert resolve_template_file(None, ref) is None
    assert resolve_template_file("", ref) is None


def test_delete_removes_a_stored_file(dest):
    ref = store_template_file(DATA, dest)
    keep = store_template_file(DATA, dest)
    assert delete_template_file(dest, ref) is True
    assert os.listdir(dest) == [keep]
    assert delete_template_file(dest, ref) is False  # already gone: no error


def test_delete_never_follows_a_hostile_ref(dest, hostile, tmp_path):
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    for ref in hostile.values():
        assert delete_template_file(dest, ref) is False
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before


# --- after review 2: trailing separators, the check-then-open race, write failures, POSIX ---

@pytest.mark.parametrize("suffix", ["/", "//", "/."])
def test_a_trailing_separator_does_not_get_past_the_symlink_check(tmp_path, suffix):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    with pytest.raises(TemplateDirError):
        store_template_file(DATA, str(alias) + suffix)
    assert os.listdir(real) == []
    ref = store_template_file(DATA, str(real))
    assert resolve_template_file(str(alias) + suffix, ref) is None
    assert delete_template_file(str(alias) + suffix, ref) is False
    assert os.listdir(real) == [ref]


def test_a_trailing_separator_on_a_safe_directory_still_works(dest):
    ref = store_template_file(DATA, dest + "/")
    assert resolve_template_file(dest + "/", ref) == os.path.join(os.path.realpath(dest), ref)
    assert delete_template_file(dest + "//", ref) is True


def test_directory_swapped_for_a_symlink_after_the_check_still_receives_the_write(tmp_path, monkeypatch):
    dest = tmp_path / "files"
    dest.mkdir(mode=0o700)
    moved = tmp_path / "files.checked"
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    real_uuid4 = uuid.uuid4

    def swap_then_uuid():  # runs after the directory was opened and checked, before the file is created
        os.rename(dest, moved)
        os.symlink(outside, dest, target_is_directory=True)
        return real_uuid4()

    monkeypatch.setattr(uuid, "uuid4", swap_then_uuid)
    ref = store_template_file(DATA, str(dest))
    assert os.listdir(outside) == []
    assert os.listdir(moved) == [ref]


def test_a_directory_we_cannot_write_gives_the_safe_error_and_no_path(tmp_path):
    d = tmp_path / "ro"
    d.mkdir(mode=0o700)
    os.chmod(d, 0o500)
    try:
        with pytest.raises(TemplateDirError) as e:
            store_template_file(DATA, str(d))
        assert str(e.value) in TemplateDirError.MESSAGES and str(d) not in str(e.value)
        assert e.value.__cause__ is None and e.value.__suppress_context__
        assert os.listdir(d) == []
    finally:
        os.chmod(d, 0o700)


@pytest.mark.parametrize("errno_", [__import__("errno").ENOSPC, __import__("errno").EROFS, __import__("errno").EIO])
def test_a_failed_write_leaves_no_partial_file_and_no_path(dest, monkeypatch, errno_):
    calls = []
    real_write = os.write

    def failing_write(fd, data):
        calls.append(len(data))
        if len(calls) > 1:
            raise OSError(errno_, os.strerror(errno_), "/secret/path")
        return real_write(fd, data[:10])  # a short first write: part of the file is on disk

    monkeypatch.setattr(os, "write", failing_write)
    with pytest.raises(TemplateDirError) as e:
        store_template_file(b"x" * 100_000, dest)
    assert "/secret" not in str(e.value) and dest not in str(e.value)
    assert os.listdir(dest) == []
    assert len(calls) >= 2


def test_store_writes_all_bytes_through_short_writes(dest, monkeypatch):
    real_write = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: real_write(fd, data[:1000]))
    payload = os.urandom(50_000)
    ref = store_template_file(payload, dest)
    with open(os.path.join(dest, ref), "rb") as f:
        assert f.read() == payload


def test_platforms_without_posix_ownership_are_refused_with_a_clear_safe_message(dest, monkeypatch):
    ref = store_template_file(DATA, dest)
    monkeypatch.delattr(os, "getuid")
    with pytest.raises(TemplateDirError) as e:
        store_template_file(DATA, dest)
    assert str(e.value) == TemplateDirError.POSIX_ONLY and "POSIX" in str(e.value)
    assert resolve_template_file(dest, ref) is None
    assert delete_template_file(dest, ref) is False
