"""Give two or three workers separate, detached Git checkouts.
Use only trusted main repositories. Stop workers before running finish.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess


def check(ok, message):
    if not ok:
        raise ValueError(message)


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1")
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
           "-c", "worktree.useRelativePaths=false", "-c", "core.quotePath=false",
           "-C", str(repo), *map(str, args)]
    p = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    check(p.returncode == 0, f"Git refused {args[0]} in {repo}")
    return p.stdout.decode("utf8").rstrip("\r\n")


def plain(path):
    m = path.lstat()
    check(not stat.S_ISLNK(m.st_mode) and not getattr(m, "st_file_attributes", 0) &
          getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400),
          f"Refusing link or reparse point at {path}")
    return m


def clean(repo):
    check(Path(git(repo, "rev-parse", "--show-toplevel")).resolve() == repo,
          "Use the exact working tree root")
    check(not git(repo, "status", "--porcelain", "-uall", "--ignore-submodules=none"),
          f"Uncommitted work in {repo}")


def inventory(folder):
    # Propagate access errors. A partial traversal cannot prove nothing changed.
    for item in sorted(folder.iterdir()):
        info = plain(item)
        yield item, info
        if stat.S_ISDIR(info.st_mode):
            yield from inventory(item)


def verify(repo, path, base):
    plain(path)
    check(stat.S_ISREG(plain(path / ".git").st_mode), "Expected a linked worktree")
    clean(path)
    check(git(path, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD" and
          git(path, "rev-parse", "HEAD") == base, f"Changed HEAD at {path}")
    meta = Path(git(path, "rev-parse", "--absolute-git-dir")).resolve()
    check(meta.parent == repo / ".git" / "worktrees" and
          stat.S_ISREG(plain(meta / "gitdir").st_mode) and
          Path((meta / "gitdir").read_text(encoding="utf8").strip()).resolve()
          == path / ".git", "Unexpected registration")
    check(not any((meta / flag).exists() for flag in (
        "locked", "MERGE_HEAD", "BISECT_START", "CHERRY_PICK_HEAD", "REVERT_HEAD",
        "rebase-merge", "rebase-apply", "sequencer")), "Worker busy or locked")
    # Git status alone misses ignored files, empty folders and some tracked edits.
    h = hashlib.sha256()
    # A commit followed by a checkout back to the original HEAD also needs review.
    log = meta / "logs" / "HEAD"
    check(log.exists() and stat.S_ISREG(plain(log).st_mode) and log.stat().st_size,
          "Missing worktree HEAD history. Keep the worktrees for manual review.")
    h.update(log.read_bytes())
    for f, m in inventory(path):
        h.update(json.dumps([f.relative_to(path).as_posix(), m.st_mode]).encode())
        if stat.S_ISREG(m.st_mode):
            digest = hashlib.sha256()
            with f.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1048576), b""):
                    digest.update(chunk)
            h.update(digest.digest())
        else:
            check(stat.S_ISDIR(m.st_mode), "Unexpected checkout entry")
    return h.hexdigest()


def write(file, data):
    with file.open("x", encoding="utf8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")


def execute(action, repo, run, workers=2):
    check(action in ("create", "inspect", "finish"), "Unknown action")
    check(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", run), "Invalid run ID")
    check(".." not in Path(repo).parts, "Use the full path or a direct subdirectory")
    repo = Path(repo).resolve(strict=True)
    check(repo.parent != repo and (repo / ".git").is_dir(), "Use a main checkout")
    plain(repo / ".git")
    clean(repo)
    base = git(repo, "rev-parse", "--verify", "HEAD^{commit}")
    key = hashlib.sha256(os.fsencode(os.path.normcase(repo))).hexdigest()[:16]
    folder = repo.parent / f".worktree-crew-{key}-{run}"
    receipt = folder / "receipt.json"
    if action == "create":
        check(workers in (2, 3), "Choose two or three workers")
        check(not re.search(r"^(120000|160000) ", git(repo, "ls-files", "--stage"), re.M),
              "Tracked links and submodules require manual worktree management")
        # Preserve the repository's native history policy. No per-repo config changes.
        setting = git(repo, "config", "--default", "true", "--get", "core.logAllRefUpdates")
        check(setting.lower() in {"1", "true", "yes", "on", "always"},
              "Worker HEAD logs are required. This repository disables reflogs.")
        folder.mkdir(mode=0o700, exist_ok=False)
    else:
        plain(folder)
        check(stat.S_ISREG(plain(receipt).st_mode), "Unexpected receipt type")
        stored = json.loads(receipt.read_text(encoding="utf8"))
        check(isinstance(stored, dict) and isinstance(stored.get("workers"), list),
              "Invalid run receipt")
        workers = len(stored["workers"])
        check(workers in (2, 3), "Invalid worker count")

    # Recompute every path independently. Never use receipt paths as Git arguments.
    targets = [folder / f"worker-{n+1}" for n in range(workers)]
    record = dict(repo=str(repo), run=run, base=base, receipt=str(receipt),
                  workers=list(map(str, targets)), fingerprints=[])
    if action == "create":
        for path in targets:
            check(not os.path.lexists(path), "Target exists")
            git(repo, "worktree", "add", "--detach", path, base)
            check(not git(path, "ls-files", "--others", "--ignored", "--exclude-standard"),
                  f"Generated ignored files in {path}. Preserve and review by hand.")
            record["fingerprints"].append(verify(repo, path, base))
        clean(repo)
        check(git(repo, "rev-parse", "HEAD") == base, "Base changed during creation")
        write(receipt, record)
        return dict(record, status="created")

    check(set(folder.iterdir()) == {receipt, *targets}, "Unexpected run contents")
    for path in targets:
        record["fingerprints"].append(verify(repo, path, base))
    check(record == stored, "Base, worker contents or receipt changed")
    if action == "inspect":
        return dict(record, status="unchanged")
    for path, digest in zip(targets, record["fingerprints"]):
        clean(repo)
        check(git(repo, "rev-parse", "HEAD") == base, "Base changed after preflight")
        check(json.loads(receipt.read_text(encoding="utf8")) == stored,
              "Receipt changed during cleanup")
        check(verify(repo, path, base) == digest, "Work changed after preflight")
        git(repo, "worktree", "remove", path)
    write(folder / "finished.json", dict(run=run, base=base))
    return dict(record, status="finished")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "inspect", "finish"),
                        help="Create a team, check for drift, or remove an unchanged team")
    parser.add_argument("--repo", required=True, type=Path, help="Trusted Git root")
    parser.add_argument("--run", required=True, help="Unique run ID, e.g. fix-42")
    parser.add_argument("--workers", default=2, type=int, choices=(2, 3),
                        help="Number of worktrees to create (default 2)")
    args = parser.parse_args()
    try:
        print(json.dumps(execute(**vars(args))))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, json.dumps({"status": "blocked", "error": str(exc)}) + "\n")
