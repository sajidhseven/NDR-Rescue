"""Cross-platform single-worker lock for a persistent SQLite data directory."""
import os
from pathlib import Path
from contextlib import contextmanager


@contextmanager
def process_lock(path: Path):
    """Hold the first byte on Windows, or an exclusive flock on POSIX."""
    with open(path, "a+b") as lock_file:
        try:
            if os.name == "nt":
                import msvcrt

                if lock_file.seek(0, os.SEEK_END) == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(
                "Only one worker may use this data directory"
            ) from exc
        try:
            yield
        finally:
            # Release explicitly; closing the handle also releases the OS lock.
            if os.name == "nt":
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
