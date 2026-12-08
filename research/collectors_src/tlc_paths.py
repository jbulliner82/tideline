"""Write paths (R-13b runtime contract §4): everything the collector writes is under --root, in one of its folders, and
every path is checked to resolve inside the root. The root and its folders must not be junctions or symbolic links,
and the root may not sit inside the production folder."""
import os, stat

FOLDERS = ("raw", "manifests", "health", "selection", "firstseen")   # §4's four, plus C3's first-seen log (§7c)
FORBIDDEN = (r"E:\tideline",)                                          # production: never written (R-13b boundaries)


class PathError(Exception):
    pass


def is_link(path):
    """True for a symbolic link, a junction or any other reparse point."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    if getattr(os.path, "isjunction", None) and os.path.isjunction(path):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def inside(child, parent):
    c, p = _norm(child), _norm(parent)
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:                                                 # different drives
        return False


class Root:
    def __init__(self, root, forbidden=FORBIDDEN):
        if not root or not os.path.isabs(root):
            raise PathError("--root must be an absolute path")
        self.root = os.path.abspath(root)
        for f in forbidden:
            if inside(self.root, f) or inside(f, self.root):
                raise PathError("the root may not be inside (or contain) the production folder")
        os.makedirs(self.root, exist_ok=True)
        if is_link(self.root):
            raise PathError("the root is a junction or symbolic link")
        for f in FOLDERS:
            p = os.path.join(self.root, f)
            if is_link(p):
                raise PathError(f"{f} is a junction or symbolic link")
            os.makedirs(p, exist_ok=True)
            if is_link(p):
                raise PathError(f"{f} is a junction or symbolic link")
        self.real = _norm(self.root)

    def path(self, folder, *parts):
        """An absolute path under root/folder; refuses '..', absolute parts, drive letters and anything that resolves
        outside the folder (for example through a link below it)."""
        if folder not in FOLDERS:
            raise PathError(f"folder {folder!r} is not one of {FOLDERS}")
        for x in parts:
            if not x or x in (".", "..") or os.path.isabs(x) or ":" in x or "/" in x or "\\" in x:
                raise PathError(f"bad path part {x!r}")
        base = os.path.join(self.root, folder)
        p = os.path.join(base, *parts)
        if not inside(p, base):
            raise PathError("path resolves outside its folder")
        return p

    def makedirs(self, folder, *parts):
        p = self.path(folder, *parts)
        os.makedirs(p, exist_ok=True)
        if not inside(p, os.path.join(self.root, folder)) or is_link(p):
            raise PathError("directory resolves outside its folder")
        return p

    def private_file(self, name):
        """Read-only input under root/private (the monitoring link). Never written by the collector."""
        p = os.path.join(self.root, "private", name)
        if not inside(p, self.root):
            raise PathError("private file outside the root")
        return p
