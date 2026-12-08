"""Single instance (R-13b runtime contract §1): an exclusive lock on <root>\\health\\collector.lock. A second copy
gets AlreadyRunning at once and exits."""
import os


class AlreadyRunning(Exception):
    pass


class Lock:
    def __init__(self, path):
        self.path = path
        self.f = open(path, "a+b")
        try:
            self.f.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            raise AlreadyRunning("another collector holds the lock") from None

    def release(self):
        if self.f.closed:
            return
        try:
            self.f.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
        finally:
            self.f.close()
