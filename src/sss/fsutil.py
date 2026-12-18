"""File access for a root process working inside a directory that an
unprivileged user owns: never follow symlinks, never block on special files."""
from __future__ import annotations

import os
import stat


class UnsafeFile(OSError):
    pass


def read_regular(path: str, limit: int = 4 * 1024 * 1024) -> bytes:
    """Read a regular file without following a symlink or blocking on a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as e:
        if e.errno in (40,):  # ELOOP: path is a symlink
            raise UnsafeFile(f"{path}: not a regular file")
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise UnsafeFile(f"{path}: not a regular file")
        chunks, total = [], 0
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            total += len(b)
            if total > limit:
                raise UnsafeFile(f"{path}: too large")
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def open_append_regular(path: str, mode: int = 0o644) -> int:
    """Open for append; replace a symlink or special file at `path` with a new file."""
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    for _ in range(2):
        try:
            fd = os.open(path, flags, mode)
        except OSError as e:
            if e.errno != 40:  # not ELOOP
                raise
            os.unlink(path)  # unlink removes the link itself, never its target
            continue
        if stat.S_ISREG(os.fstat(fd).st_mode):
            os.fchmod(fd, mode)
            return fd
        os.close(fd)
        os.unlink(path)
    raise UnsafeFile(f"{path}: could not open safely")
