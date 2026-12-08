"""Disk guard (R-13b runtime contract §1): below 50 GB free on the root's drive, or above 200 GB under the root, stop
writing data but keep running, record why, and re-check every 10 minutes. A write refused by the disk quota trips it
the same way. The size under the root is walked in full at each check and counted up from the bytes written between.

Every write outside the raw writer (selection, clock, status.json, manifest, gaps.csv) goes through `attempt` (code
check K-2): an OSError skips that one write and the collector keeps running. A disk-full or quota refusal trips the
guard; any OSError is counted by what was being written, with its class name, for status.json."""
import errno, os, shutil, time

GB = 1_000_000_000
QUOTA_WINERRORS = {39, 112, 1295}          # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL, ERROR_DISK_QUOTA_EXCEEDED


def tree_bytes(root):
    total, stack = 0, [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except FileNotFoundError:
            continue
    return total


def is_space_error(e):
    return isinstance(e, OSError) and (e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
                                       or getattr(e, "winerror", None) in QUOTA_WINERRORS)


class DiskGuard:
    def __init__(self, root, min_free=50 * GB, max_root=200 * GB, recheck=600, clock=time.monotonic,
                 usage=shutil.disk_usage, walk=tree_bytes):
        self.root, self.min_free, self.max_root, self.recheck = root, min_free, max_root, recheck
        self.clock, self.usage, self.walk = clock, usage, walk
        self.tripped, self.reason, self.size, self.next_check = False, "", 0, 0.0
        self.write_errors = {}                     # what -> {"count", "last": error class name}
        self.check()

    def check(self):
        free = self.usage(self.root).free
        self.size = self.walk(self.root)
        self.next_check = self.clock() + self.recheck
        if free < self.min_free:
            self._trip(f"free space {free / GB:.1f} GB below {self.min_free / GB:.0f} GB")
        elif self.size > self.max_root:
            self._trip(f"root holds {self.size / GB:.1f} GB, above {self.max_root / GB:.0f} GB")
        else:
            self.tripped, self.reason = False, ""
        return not self.tripped

    def _trip(self, reason):
        self.tripped, self.reason = True, reason

    def allow_write(self, nbytes=0):
        """True if a write of nbytes may go ahead. Re-checks when due (every `recheck` seconds)."""
        if self.clock() >= self.next_check:
            self.check()
        if self.tripped:
            return False
        if self.size + nbytes > self.max_root:
            self._trip(f"root would exceed {self.max_root / GB:.0f} GB")
            return False
        return True

    def wrote(self, nbytes):
        self.size += nbytes

    def write_failed(self, e):
        """Call with the OSError of a failed write. Returns True if it was a disk-full or quota refusal (guard trips)."""
        if is_space_error(e):
            self._trip(f"write refused by the disk ({type(e).__name__})")
            self.next_check = self.clock() + self.recheck
            return True
        return False

    def attempt(self, what, fn):
        """Run one write (fn). On OSError: trip the guard if it is a space refusal, record it under `what`, skip the
        write and return None; the caller keeps running."""
        try:
            return fn()
        except OSError as e:
            self.write_failed(e)
            rec = self.write_errors.setdefault(what, {"count": 0, "last": ""})
            rec["count"] += 1
            rec["last"] = type(e).__name__
            return None
