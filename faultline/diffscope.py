"""Diff-scoped mutation: only break the lines a pull request actually changed.

Mutating a whole repository is the right thing for a benchmark and the wrong thing for a code
review: a reviewer wants to know whether *this diff* is guarded, not whether the project has
been well tested for years. `faultline scan . --base origin/main` therefore restricts mutation to
the lines added or modified between the base ref and HEAD.

The scope is computed from `git diff -U0 <base>...HEAD`. Only the *new* side of each hunk counts:
a deleted line no longer exists to mutate, and an untouched line is out of scope. Anything that
cannot be determined (not a git repo, unknown ref, git missing) raises a clear error rather than
silently falling back to whole-repo mutation, because silently doing more work is exactly the
kind of surprise that makes a review tool untrustworthy.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# `@@ -old_start[,old_count] +new_start[,new_count] @@ optional section heading`
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class DiffScopeError(RuntimeError):
    """Raised when the changed-line set cannot be determined."""


@dataclass
class DiffScope:
    """The lines a PR touched, keyed by repo-relative posix path."""

    base: str
    head: str
    lines: dict[str, set[int]] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    # Files that were added or deleted outright are worth reporting separately: a new file has
    # every line in scope, and a deleted file has none.
    added_files: list[str] = field(default_factory=list)
    deleted_files: list[str] = field(default_factory=list)

    @property
    def changed_line_count(self) -> int:
        return sum(len(values) for values in self.lines.values())

    def contains(self, relpath: str, lineno: int) -> bool:
        return lineno in self.lines.get(relpath, set())

    def describe(self) -> str:
        files = len(self.lines)
        return (
            f"{self.changed_line_count} changed lines in {files} "
            f"{'file' if files == 1 else 'files'}"
        )

    def to_dict(self) -> dict:
        return {
            "base": self.base,
            "head": self.head,
            "changed_lines": self.changed_line_count,
            "files": sorted(self.lines),
            "added_files": sorted(self.added_files),
            "deleted_files": sorted(self.deleted_files),
        }


def _git(repo_root: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=str(repo_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=60,
        )
    except FileNotFoundError as error:  # pragma: no cover - git is present on any dev machine
        raise DiffScopeError("git is not installed, so --base cannot be resolved") from error
    except subprocess.TimeoutExpired as error:  # pragma: no cover - defensive
        raise DiffScopeError(f"git {args[0]} timed out") from error
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        message = detail[-1] if detail else f"exit {completed.returncode}"
        raise DiffScopeError(f"git {' '.join(args)} failed: {message}")
    return completed.stdout


def _resolve(repo_root: Path, ref: str) -> str:
    """Resolve a ref to a commit sha, with a message that says what to do about it."""
    try:
        return _git(repo_root, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    except DiffScopeError as error:
        raise DiffScopeError(
            f"cannot resolve base ref {ref!r} in {repo_root} — pass a commit, branch or tag that "
            f"exists here (for a shallow CI clone use the merge base explicitly, e.g. "
            f"--base origin/main). git said: {error}"
        ) from error


def parse_unified_diff(diff_text: str) -> DiffScope:
    """Parse `git diff -U0` output into the set of new-side lines per file.

    A file block in `git diff` looks like::

        diff --git a/x.py b/x.py
        new file mode 100644          <- present only for an added file
        --- /dev/null                 <- the *old* side
        +++ b/x.py                    <- the *new* side
        @@ -0,0 +1,3 @@

    so the `---` line tells us whether the file is new, and it arrives before `+++`. The
    per-block flags are therefore buffered until the `+++` line names the file.
    """
    scope = DiffScope(base="", head="")
    current: str | None = None
    old_is_null = False
    new_is_null = False
    old_path = ""
    added = False
    deleted = False

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current = None
            old_is_null = new_is_null = added = deleted = False
            continue
        if line.startswith("new file mode"):
            added = True
            continue
        if line.startswith("deleted file mode"):
            deleted = True
            continue
        if line.startswith("--- "):
            source = line[4:].strip()
            old_is_null = source == "/dev/null"
            old_path = source[2:] if source.startswith("a/") else source
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            new_is_null = target == "/dev/null"
            if new_is_null:
                # The file exists only on the old side: nothing to mutate. Its old path came
                # from the `---` line, which is the only place it is still named.
                if deleted and old_path:
                    scope.deleted_files.append(old_path)
                current = None
                continue
            current = target[2:] if target.startswith("b/") else target
            if added or old_is_null:
                scope.added_files.append(current)
            scope.lines.setdefault(current, set())
            continue
        if deleted or new_is_null:
            continue
        match = _HUNK.match(line)
        if match and current is not None:
            start = int(match.group(1))
            count = int(match.group(2)) if match.group(2) is not None else 1
            if count > 0:
                scope.lines[current].update(range(start, start + count))
    # A file whose only hunk was a deletion has no new-side lines left; drop the empty entry so
    # the file count reflects files that can actually be mutated.
    scope.lines = {path: lines for path, lines in scope.lines.items() if lines}
    return scope


def changed_lines(repo_root: Path, base: str) -> DiffScope:
    """Lines changed between ``base`` and the working tree's HEAD."""
    repo_root = Path(repo_root)
    if not (repo_root / ".git").exists():
        raise DiffScopeError(
            f"{repo_root} is not a git repository (no .git), so --base has nothing to diff against"
        )
    head = _git(repo_root, "rev-parse", "HEAD").strip()
    resolved = _resolve(repo_root, base)
    # `-U0` gives exact hunk ranges with no context lines; `--no-color` and `--no-ext-diff` keep
    # the output parseable regardless of the user's git config.
    diff_text = _git(
        repo_root,
        "diff",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        "--find-renames",
        f"{resolved}...{head}",
    )
    scope = parse_unified_diff(diff_text)
    scope.base = base
    scope.head = head
    return scope
