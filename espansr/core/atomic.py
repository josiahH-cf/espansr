"""Crash-safe file replacement helpers for Espansr-owned files."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# Windows refuses to replace a file another process holds open without delete
# sharing (Espanso reloading its match files, an editor, antivirus), reporting
# "Access is denied". The hold lasts moments, so the replace is retried briefly.
_REPLACE_ATTEMPTS = 20
_REPLACE_MAX_DELAY = 0.5


def atomic_write_bytes(path: Path | str, data: bytes, *, mode: int | None = None) -> None:
    """Write *data* beside *path* and atomically replace the destination.

    Readers therefore observe either the complete previous file or the complete
    replacement. The temporary file is always created on the destination
    filesystem so ``os.replace`` retains its atomic guarantee.
    """

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    inherited_mode = mode
    if inherited_mode is None:
        try:
            inherited_mode = stat.S_IMODE(destination.stat().st_mode)
        except FileNotFoundError:
            inherited_mode = 0o600

    descriptor, temporary_name = tempfile.mkstemp(
        # Repeating a long backup filename can exceed Windows MAX_PATH even
        # when the final destination fits. Keep the exclusive sibling short.
        prefix=".espansr-",
        suffix=".tmp",
        dir=destination.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, inherited_mode)
        _replace(temporary_path, destination)
        _fsync_directory(destination.parent)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise


def _replace(source: Path, destination: Path) -> None:
    """``os.replace``, retried briefly while another process holds *destination*."""

    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(min(0.05 * (attempt + 1), _REPLACE_MAX_DELAY))


def atomic_write_json(path: Path | str, value: Any) -> None:
    """Serialize JSON exactly once and atomically replace *path*."""

    atomic_write_bytes(Path(path), json.dumps(value, indent=2).encode("utf-8"))


def atomic_copy(source: Path | str, destination: Path | str) -> None:
    """Copy one complete source snapshot into *destination* atomically."""

    source_path = Path(source)
    source_bytes = source_path.read_bytes()
    source_mode = stat.S_IMODE(source_path.stat().st_mode)
    atomic_write_bytes(Path(destination), source_bytes, mode=source_mode)


def _fsync_directory(directory: Path) -> None:
    """Persist a directory entry where the platform supports directory fsync."""

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(directory, flags)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        # Windows and some filesystems reject directory fsync. Replacement is
        # still atomic; only the stronger crash-persistence hint is unavailable.
        pass
    finally:
        os.close(descriptor)


@contextmanager
def exclusive_file_lock(path: Path, *, timeout: float):
    """Hold an owner lock that the operating system releases if this process exits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            def acquire():
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

        else:
            import fcntl

            def acquire():
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(handle, fcntl.LOCK_UN)

        # Wait on a deadline, not a fixed try count: on a busy Windows host a
        # holder can outlast half a second, and that once failed CI.
        deadline = time.monotonic() + timeout
        while True:
            try:
                acquire()
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        try:
            yield
        finally:
            release()
