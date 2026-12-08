"""Pre-registration checks, run before any study.

check(hypothesis_file): the file's sha256 must equal its row in research/hypotheses/README.md, the file must be
committed and unchanged since (no working-tree or staged change), and its last commit must be older than now. Returns
the record a result must carry: {file, sha256, commit, commit_time}.

unlock_holdout(in_sample_result): holdout numbers may be computed only once the in-sample result file exists, is
committed and unchanged. Returns its sha256, which the holdout result must record. Studies call this only when run
with --unlock-holdout."""
import hashlib, os, re, subprocess, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
README = os.path.join(ROOT, "research", "hypotheses", "README.md")


class PreregError(RuntimeError):
    pass


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _git(root, *args):
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True)
    if r.returncode != 0:
        raise PreregError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def _committed_unchanged(path, root):
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    if not _git(root, "ls-files", "--", rel):
        raise PreregError(f"{rel} is not committed")
    if _git(root, "status", "--porcelain", "--", rel):
        raise PreregError(f"{rel} has changes that aren't committed")
    commit, ct = _git(root, "log", "-1", "--format=%H %ct", "--", rel).split()
    if int(ct) >= time.time():
        raise PreregError(f"{rel}: its commit is not older than this run")
    return commit, int(ct)


def registered_sha(name, readme=README):
    with open(readme, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"\|\s*([^|]+?\.md)\s*\|\s*([0-9a-f]{64})\s*\|", line)
            if m and m.group(1) == name:
                return m.group(2)
    raise PreregError(f"{name} has no fingerprint in {os.path.basename(readme)}")


def check(hyp_file, root=ROOT, readme=None):
    readme = readme or os.path.join(root, "research", "hypotheses", "README.md")
    want, got = registered_sha(os.path.basename(hyp_file), readme), _sha(hyp_file)
    if want != got:
        raise PreregError(f"{os.path.basename(hyp_file)} changed since registration (sha256 {got[:12]}... != {want[:12]}...)")
    commit, ct = _committed_unchanged(hyp_file, root)
    return {"file": os.path.relpath(hyp_file, root).replace(os.sep, "/"), "sha256": got, "commit": commit, "commit_time": ct}


def unlock_holdout(in_sample_result, root=ROOT):
    if not os.path.isfile(in_sample_result):
        raise PreregError("holdout locked: the in-sample result file doesn't exist yet")
    commit, _ = _committed_unchanged(in_sample_result, root)
    return {"in_sample_result": os.path.relpath(in_sample_result, root).replace(os.sep, "/"), "sha256": _sha(in_sample_result),
            "commit": commit}
