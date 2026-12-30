"""Uploaded template files: stored under generated opaque names, resolved only inside
the template-files directory. POSIX only (Linux, WSL); see TemplateDirError.POSIX_ONLY.

A Template.layout_file_ref is an opaque name (32 lowercase hex + ".pptx"), never a
path. resolve_template_file is the only way to turn one into a path: anything that
is not exactly that shape, is a symlink, is not a regular file, or resolves outside
the directory gives None.

The directory itself must be safe: a real directory (not a symlink, also not through
a trailing "/"), owned by the current user, not writable by group or others. It is
opened once with O_DIRECTORY | O_NOFOLLOW and checked with fstat on that descriptor;
the file is then created and removed relative to the same descriptor (dir_fd), so
swapping the directory for a symlink after the check changes nothing.
store_template_file creates a missing directory with mode 0700 and refuses an unsafe
one; resolve and delete treat an unsafe directory as empty. An unsafe directory is
never "fixed" (chmod) either: someone else may already control it. Every failure is
a TemplateDirError with a fixed message (no path, no OS error text), and a file that
could not be written completely is removed.
"""
import os
import re
import stat
import uuid

_REF = re.compile(r"[0-9a-f]{32}\.pptx")


class TemplateDirError(OSError):
    """The template-files directory cannot be used safely, or a file could not be written."""
    MESSAGE = "The template file store is not available."
    WRITE_FAILED = "The template file could not be saved."
    POSIX_ONLY = "The template file store needs a POSIX system such as Linux or WSL."
    MESSAGES = (MESSAGE, WRITE_FAILED, POSIX_ONLY)

    def __init__(self, message: str = MESSAGE) -> None:
        super().__init__(message if message in self.MESSAGES else self.MESSAGE)


def _dir_path(dest_dir) -> str:
    """dest_dir without trailing separators ("link/" would follow the link); a "." or
    ".." component is refused, so the path names the directory itself."""
    if not isinstance(dest_dir, str) or not dest_dir or "\x00" in dest_dir:
        raise TemplateDirError()
    path = dest_dir.rstrip("/") or "/"
    if any(part in (".", "..") for part in path.split("/")):
        raise TemplateDirError()
    return path


def _open_dir(dest_dir) -> int:
    """An O_DIRECTORY | O_NOFOLLOW descriptor for a safe directory, else TemplateDirError."""
    if not hasattr(os, "getuid") or not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW"):
        raise TemplateDirError(TemplateDirError.POSIX_ONLY)
    path = _dir_path(dest_dir)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise TemplateDirError() from None
    st = os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        os.close(fd)
        raise TemplateDirError()
    return fd


def store_template_file(data: bytes, dest_dir: str) -> str:
    """Write data under a new generated name (exclusive create, mode 0600); return the name."""
    path = _dir_path(dest_dir)
    if not os.path.lexists(path):
        try:
            os.makedirs(path, mode=0o700)
            os.chmod(path, 0o700)  # the mode makedirs was given is reduced by the umask
        except OSError:
            raise TemplateDirError() from None
    dir_fd = _open_dir(path)
    try:
        ref = uuid.uuid4().hex + ".pptx"
        try:
            fd = os.open(ref, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
        except OSError:
            raise TemplateDirError(TemplateDirError.WRITE_FAILED) from None
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
        except OSError:
            os.close(fd)
            try:
                os.unlink(ref, dir_fd=dir_fd)  # no partial file is left behind
            except OSError:
                pass
            raise TemplateDirError(TemplateDirError.WRITE_FAILED) from None
        os.close(fd)
        return ref
    finally:
        os.close(dir_fd)


def _stored(dir_fd: int, ref) -> bool:
    if type(ref) is not str or not _REF.fullmatch(ref):
        return False
    try:
        st = os.lstat(ref, dir_fd=dir_fd)  # does not follow a symlink
    except (OSError, ValueError):
        return False
    return stat.S_ISREG(st.st_mode)  # a symlink, directory, fifo, ... is never a template file


def resolve_template_file(dest_dir, ref) -> str | None:
    """The real path of a stored template file, or None if ref is not a safe stored name."""
    if type(ref) is not str or not _REF.fullmatch(ref):
        return None
    try:
        dir_fd = _open_dir(dest_dir)
    except TemplateDirError:
        return None
    try:
        if not _stored(dir_fd, ref):
            return None
        real_dir = os.path.realpath(_dir_path(dest_dir))
        path = os.path.join(real_dir, ref)
        if os.path.dirname(os.path.realpath(path)) != real_dir:
            return None
        return path
    finally:
        os.close(dir_fd)


def delete_template_file(dest_dir, ref) -> bool:
    """Remove a stored template file; False (and nothing touched) if ref does not resolve."""
    try:
        dir_fd = _open_dir(dest_dir)
    except TemplateDirError:
        return False
    try:
        if not _stored(dir_fd, ref):
            return False
        os.unlink(ref, dir_fd=dir_fd)
        return True
    except OSError:
        return False
    finally:
        os.close(dir_fd)
