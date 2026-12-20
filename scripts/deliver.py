#!/usr/bin/env python
"""Deliver one change unattended: commit, check, PR, CI, merge, reinstall, verify.

This is the project's single delivery route, so every model and client runs
the same steps the same way. Only the listed paths are committed, so edits
from other sessions in the same checkout are never swept in, and the local
checks run in a temporary worktree of exactly the commit being pushed.

Usage::

    python scripts/deliver.py --branch agent/feat-short-name \\
        --message-file msg.txt [--body-file pr.md] --path FILE [--path FILE ...]

Run it from the repository root on ``main`` (the branch is created) or on the
named branch (rerun after a fix). The first line of the message file is the
commit subject and the pull request title; the merge subject adds ``(#N)``.

A rerun after the pull request was merged somewhere else (another machine
pushed and merged it, or an earlier run merged it and stopped later) resumes
there: when GitHub main or the local main already holds this change, it only
fetches, fast-forwards main, reinstalls and verifies. It never pushes, opens
or merges a pull request again.

Exit codes: 0 delivered; 2 preflight; 3 local checks; 4 push or pull request;
5 CI; 6 merge; 7 reinstall; 8 verification.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
BRANCH_PATTERN = re.compile(r"^(agent|user)/(feat|bug|refactor|chore|docs)-[a-z0-9][a-z0-9-]*$")
LOCAL_ONLY_MARK = re.compile(r'"local_only"\s*:\s*true\b')
URL_CREDENTIALS = re.compile(r"(?<=://)[^/@\s]+@")
INDEPENDENT_LINE = "Espanso process: running independently"
REQUIRED_CI = {"ci (3.11)", "ci (3.12)", "ci (3.13)", "ci-windows", "ci-macos"}
# Run with the project's Python: where templates are installed, and what each
# espansr trigger expands to in Espanso's generated match file.
INSTALLED_STATE_SCRIPT = (
    "import json, yaml\n"
    "from espansr.core.config import get_templates_dir\n"
    "from espansr.integrations.espanso import get_match_dir\n"
    "data = yaml.safe_load((get_match_dir() / 'espansr.yml').read_text(encoding='utf-8'))\n"
    "matches = {m.get('trigger'): m.get('replace') for m in (data or {}).get('matches', [])}\n"
    "try:\n"
    "    from espansr.core.templates import preserved_starters\n"
    "    preserved = sorted(preserved_starters(get_templates_dir()))\n"
    "except Exception:\n"
    "    preserved = []\n"
    "print(json.dumps({'templates_dir': str(get_templates_dir()), 'matches': matches,"
    " 'preserved': preserved}))\n"
)

EXIT_PREFLIGHT, EXIT_CHECKS, EXIT_PUBLISH, EXIT_CI, EXIT_MERGE, EXIT_INSTALL, EXIT_VERIFY = (
    2,
    3,
    4,
    5,
    6,
    7,
    8,
)

Runner = Callable[..., subprocess.CompletedProcess]


def local_only_state(path: Path) -> str:
    """The rule of ``espansr.core.templates.local_only_state``, without importing espansr."""
    try:
        return local_only_state_bytes(path.read_bytes())
    except OSError:
        return "unknown"


def template_codec(raw: bytes) -> str:
    """UTF-16 after a UTF-16 byte-order mark, otherwise UTF-8 (a BOM allowed)."""
    return "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"


def template_object(raw: bytes) -> dict | None:
    """The JSON object in a template's bytes, decoded as the privacy rule decodes them."""
    try:
        data = json.loads(raw.decode(template_codec(raw)))
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return None
    return data if isinstance(data, dict) else None


def local_only_state_bytes(raw: bytes) -> str:
    """Classify a template's bytes as private, shareable, or unknown (fails closed)."""
    codec = template_codec(raw)
    try:
        text = raw.decode(codec)
    except UnicodeDecodeError:
        # Bytes the loader cannot read are never shareable; only a mark still
        # legible in them keeps the file private rather than unknown.
        legible = raw.decode(codec, errors="replace")
        return "private" if LOCAL_ONLY_MARK.search(legible) else "unknown"
    objects: list = []

    def remember(pairs: list) -> dict:
        objects.append(pairs)
        return dict(pairs)

    try:
        data = json.loads(text, object_pairs_hook=remember)
    except (ValueError, RecursionError):
        return "private" if LOCAL_ONLY_MARK.search(text) else "unknown"
    if not isinstance(data, dict):
        return "unknown"
    values = [value for key, value in objects[-1] if key == "local_only"]
    if not values:
        return "shareable"
    if len(values) == 1 and values[0] is True:
        return "private"
    return "shareable" if len(values) == 1 and values[0] is False else "unknown"


def is_template_path(path: str) -> bool:
    parts = path.split("/")
    return (
        parts[0] == "templates"
        and path.endswith(".json")
        and not {"_versions", "_meta"}.intersection(parts)
    )


def is_local_only_template(path: Path) -> bool:
    """True when the JSON file at *path* is marked local only."""
    return path.suffix == ".json" and path.is_file() and local_only_state(path) == "private"


def is_local_only_bytes(raw: bytes) -> bool:
    return local_only_state_bytes(raw) == "private"


def private_identities(templates: Path) -> dict[str, set[str]]:
    """Triggers, capability IDs and prompt texts of every template here that is not shareable.

    Tracked or not, listed for delivery or not, as ``espansr push`` reads them.
    """
    found: dict[str, set[str]] = {"trigger": set(), "capability_id": set(), "content": set()}
    for path in sorted(templates.glob("**/*.json")) if templates.is_dir() else []:
        if {"_versions", "_meta", ".git"}.intersection(path.relative_to(templates).parts):
            continue
        if not path.is_file() or local_only_state(path) == "shareable":
            continue
        try:
            data = template_object(path.read_bytes()) or {}
        except OSError:
            continue
        for key, values in found.items():
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                values.add(value)
    return found


def masked(text: str) -> str:
    """*text* with any credentials in a URL (``https://user:token@host``) hidden."""
    return URL_CREDENTIALS.sub("***@", text)


def check_failure_output(output: str) -> str:
    """Keep the first pytest exception visible even after hundreds of follow-on errors."""
    lines = output.splitlines()
    if len(lines) > 40:
        error = next((i for i, line in enumerate(lines) if line.startswith("E   ")), 0)
        start = min(max(error - 8, 0), len(lines) - 40)
        lines = lines[start : start + 20] + ["..."] + lines[-20:]
    return masked("\n".join(lines))


def say(text: str = "", *, flush: bool = False) -> None:
    """Print one line of output that the console's code page can never stop.

    Windows Python writes redirected output in the locale code page (often
    cp1252) unless PYTHONUTF8 is set, and installer output can hold characters
    it lacks: an ellipsis the installer wrote in cp1252 reads back from the
    refresh log as U+FFFD. Raising there ended a delivery after Espansr was
    installed, without its exit code. main() makes the streams replace such
    characters, but scripts also call the stages directly, so each line shows
    them as ``?`` here whatever the caller set up.
    """
    try:
        print(text, flush=flush)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(encoding, "replace").decode(encoding, "replace"), flush=flush)


def same_template(raw: bytes, identities: dict[str, set[str]]) -> bool:
    """True when *raw* is a version of one of those templates, whatever its name."""
    data = template_object(raw)
    return data is not None and any(
        isinstance(data.get(key), str) and data.get(key) in values
        for key, values in identities.items()
    )


class DeliveryError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def run(argv: Sequence[str], *, cwd: Path = ROOT, **kwargs) -> subprocess.CompletedProcess:
    """Default runner: text output captured unless the caller redirects it."""
    kwargs.setdefault("capture_output", "stdout" not in kwargs)
    kwargs.setdefault("text", True)
    kwargs.setdefault("check", False)
    return subprocess.run(list(argv), cwd=str(cwd), **kwargs)


def skipped_preserved_report(lines: Sequence[str]) -> list[str]:
    """The last report in refresh output of bundled updates skipped for preserved starters."""
    found: list[str] = []
    for index, line in enumerate(lines):
        if line.startswith("Kept ") and "preserved starter(s)" in line:
            found = [line]
            for following in lines[index + 1 :]:
                if not following.startswith("  "):
                    break
                found.append(following)
    return found


def project_python() -> str:
    """The repository virtualenv's Python (it carries CI's tool versions)."""
    for candidate in (ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python"):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


class Delivery:
    def __init__(
        self,
        *,
        branch: str,
        message: str,
        body: str | None,
        paths: list[str],
        install: bool = True,
        install_from_release: bool = False,
        ordinary_push: bool = False,
        checks_timeout: float = 45 * 60,
        runner: Runner = run,
        python: str | None = None,
        is_windows: bool = os.name == "nt",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.branch = branch
        self.message = message.strip() + "\n"
        self.subject = self.message.splitlines()[0].strip()
        self.commit_body = "\n".join(self.message.splitlines()[1:]).strip()
        self.body = (body or self.commit_body or self.subject).strip() + "\n"
        self.paths = [p.replace("\\", "/") for p in paths]
        self.install = install
        self.install_from_release = install_from_release
        self.ordinary_push = ordinary_push
        self.checks_timeout = checks_timeout
        self.runner = runner
        self.python = python or project_python()
        self.is_windows = is_windows
        self.sleep = sleep
        # The refresh's report of bundled updates it skipped for preserved starters.
        self.preserved_report: list[str] = []
        self.commands: list[str] = []
        self.pr_number: int | None = None
        self.pr_url = ""
        # Set when main already holds this change (merged elsewhere): (commit, PR number).
        self.merged: tuple[str, int] | None = None
        # The full commit a resumed run reinstalls from (main after the fast-forward).
        self.install_commit = ""
        self.candidate = ""

    # ── helpers ──────────────────────────────────────────────────────────────

    def _run(self, argv: Sequence[str], *, cwd: Path = ROOT, **kwargs):
        shown = masked(" ".join(argv))  # git ls-remote takes a URL that may carry a token
        self.commands.append(shown)
        say(f"$ {shown}", flush=True)
        return self.runner(list(argv), cwd=cwd, **kwargs)

    def _git(self, *args: str, **kwargs):
        return self._run(["git", *args], **kwargs)

    def _must(self, result, code: int, what: str):
        if result.returncode != 0:
            detail = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()
            raise DeliveryError(code, f"{what} failed (exit {result.returncode}): {masked(detail)}")
        return result

    def _commit_id(self, ref: str, code: int) -> str:
        result = self._git("rev-parse", "--verify", f"{ref}^{{commit}}")
        sha = self._must(result, code, f"reading {ref}").stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha):
            raise DeliveryError(code, f"Git did not report a full commit ID for {ref}")
        return sha

    def _push_urls(self, code: int) -> list[str]:
        """Every URL ``git push origin`` sends to (a pushurl, several, pushInsteadOf applied)."""
        listed = self._git("remote", "get-url", "--push", "--all", "origin")
        urls = [line.strip() for line in (listed.stdout or "").splitlines() if line.strip()]
        if listed.returncode != 0 or not urls:
            raise DeliveryError(
                code, "could not read where git push origin sends, so nothing was pushed"
            )
        return urls

    def _destination_commits(self, url: str, code: int) -> list[str]:
        """Commits and tags *url* has now, read from *url* itself, that this checkout has too.

        Never origin's remote-tracking refs: they describe the fetch URL as of
        the last fetch, so a pushurl, a second push URL, or a retargeted origin
        whose narrow fetch refspec leaves the old refs unpruned makes them
        describe another repository. Only objects this checkout has can bound
        what a push sends, so any other commit stays in the check.
        """
        listing = self._git("ls-remote", url)
        if listing.returncode != 0:
            raise DeliveryError(
                code,
                f"could not read what {masked(url)} already has, so delivery cannot check what "
                "the push would send; nothing was pushed",
            )
        oids = sorted(
            {line.split("\t", 1)[0] for line in (listing.stdout or "").splitlines() if "\t" in line}
        )
        if not oids:
            return []
        found = self._git(
            "cat-file", "--batch-check", input="".join(f"{o}\n" for o in oids).encode(), text=False
        )
        if found.returncode != 0:
            raise DeliveryError(code, f"could not compare {masked(url)} with this checkout")
        fields = (line.split() for line in (found.stdout or b"").decode().splitlines())
        return [f[0] for f in fields if len(f) == 3 and f[1] in ("commit", "tag")]

    def _local_only_history(self, revision: str = "HEAD", code: int = EXIT_PREFLIGHT) -> list[str]:
        """Templates in what pushing *revision* to origin sends that are local only or unclear.

        What a push sends is what each push URL lacks, read from that URL now
        (see ``_destination_commits``), never origin/main: a pushurl, a second
        push URL, or a stale tracking ref left by a retargeted origin would
        leave history the destination lacks unchecked. An unreadable
        destination stops delivery. Every version is read, merge commits
        included; one that cannot be classified counts, so delivery fails
        closed. So does an earlier version of a template that is not shareable
        here now (tracked or untracked, listed or not) under a name no
        shareable file has now: same trigger, capability ID or prompt text, as
        ``espansr push`` checks.
        """
        identities = private_identities(ROOT / "templates")
        carried: set[str] = set()
        for url in self._push_urls(code):
            present = self._destination_commits(url, code)
            log = self._git(
                *("log", "-z", "--raw", "-m", "--no-renames", "--no-abbrev", "--diff-filter=AMT"),
                *(["--stdin"] if present else []),
                *("--format=", revision, "--", "templates"),
                input="".join(f"^{oid}\n" for oid in present).encode() if present else None,
                text=False,
            )
            if log.returncode != 0:
                raise DeliveryError(code, "could not read unpushed commits for privacy")
            carried |= self._carried(log.stdout or b"", identities)
        return sorted(carried)

    def _carried(self, raw_log: bytes, identities: dict[str, set[str]]) -> set[str]:
        """Paths of the versions in a ``git log -z --raw`` listing that must not be sent."""
        shared_now: dict[str, bool] = {}
        tokens, carried, index = raw_log.split(b"\0"), set(), 0
        while index < len(tokens) - 1:
            fields = tokens[index].split()
            if not (tokens[index].startswith(b":") and len(fields) >= 5):
                index += 1
                continue
            mode, blob = fields[1].decode(), fields[3].decode()
            path = tokens[index + 1].decode("utf-8", "surrogateescape")
            index += 2
            if not path.endswith(".json") or mode in ("120000", "160000"):
                continue
            if is_local_only_template(ROOT / path):
                carried.add(path)
                continue
            content = self._git("cat-file", "blob", blob, text=False)
            raw = content.stdout or b""
            state = local_only_state_bytes(raw)
            if content.returncode != 0 or state == "private":
                carried.add(path)
            elif is_template_path(path) and state == "unknown":
                carried.add(path)
            elif is_template_path(path) and same_template(raw, identities):
                if path not in shared_now:
                    file = ROOT / path
                    shared_now[path] = file.is_file() and local_only_state(file) == "shareable"
                if not shared_now[path]:
                    carried.add(path)
        return carried

    def _unlisted_changes(self) -> list[str]:
        """Tracked files outside the listed paths with staged or unstaged changes.

        The index and the working tree are read separately: a file staged with
        other content and then put back in the working tree matches HEAD there.
        """
        names: set[str] = set()
        for diff_args in (("--cached",), ()):
            diff = self._git("diff", *diff_args, "--name-only", "-z", text=False)
            if diff.returncode != 0:
                raise DeliveryError(EXIT_PREFLIGHT, "could not read uncommitted changes")
            names.update((diff.stdout or b"").decode("utf-8", "surrogateescape").split("\0"))
        return sorted(name for name in names if name and name not in self.paths)

    def _patch_id(self, *revisions: str, paths: Sequence[str] | None = None) -> str | None:
        """A stable ID of the lines a diff adds and removes ("" for no change, None if unread).

        Zero context lines, so the ID ignores line numbers and the lines around
        each change: the same change keeps its ID after main moved around it.
        One revision compares the working tree with it.
        """
        pathspec = [f":(literal){path}" for path in paths] if paths is not None else []
        diff = self._git(
            *("diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", "--binary"),
            *revisions,
            "--",
            *pathspec,
            text=False,
        )
        if diff.returncode != 0:
            return None
        if not (diff.stdout or b"").strip():
            return ""
        result = self._git("patch-id", "--stable", input=diff.stdout, text=False)
        fields = (result.stdout or b"").split()
        return fields[0].decode() if result.returncode == 0 and fields else None

    def _merged_elsewhere(self) -> tuple[str, int] | None:
        """The squash merge on GitHub main (or the local main) that already holds this change.

        Read only. A merge counts when its subject is this subject plus
        ``(#N)``, the form this script's merge and GitHub's squash button give
        it, and it changes exactly the listed paths. While this checkout still
        holds the change (committed on the branch or not), the merge must
        change those paths in the same way, so an older merge with the same
        subject, or a follow-up fix made after the merge, is never mistaken
        for it. Anything unreadable counts as not merged.
        """
        base = self._git("merge-base", "HEAD", "refs/remotes/origin/main")
        if base.returncode != 0 or not base.stdout.strip():
            return None
        ours = self._patch_id(base.stdout.strip(), paths=self.paths)
        if ours is None:
            return None
        log = self._git(
            *("log", "--ignore-missing", "--max-count=200", "--format=%H %s"),
            *("refs/remotes/origin/main", "refs/heads/main", "--"),
        )
        if log.returncode != 0:
            return None
        squash = re.compile(re.escape(self.subject) + r" \(#([1-9][0-9]*)\)")
        for line in (log.stdout or "").splitlines():
            commit, _, subject = line.partition(" ")
            found = squash.fullmatch(subject)
            if not found:
                continue
            touched = self._git(
                "diff", "--name-only", "--no-renames", "-z", f"{commit}^1", commit, text=False
            )
            names = (touched.stdout or b"").decode("utf-8", "surrogateescape").split("\0")
            if touched.returncode != 0 or {name for name in names if name} != set(self.paths):
                continue
            if ours and self._patch_id(f"{commit}^1", commit, paths=self.paths) != ours:
                continue
            return commit, int(found.group(1))
        return None

    def _pull_request_url(self, number: int) -> str:
        """Pull request *number*'s GitHub address, from origin's URL (never its credentials)."""
        url = self._git("remote", "get-url", "origin").stdout or ""
        found = re.search(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/*\s*$", url)
        return f"https://github.com/{found[1]}/{found[2]}/pull/{number}" if found else ""

    # ── stages ───────────────────────────────────────────────────────────────

    def preflight(self) -> None:
        if not BRANCH_PATTERN.match(self.branch):
            raise DeliveryError(
                EXIT_PREFLIGHT,
                f"branch {self.branch!r} must look like agent/<type>-<short-name>, type one of "
                "feat, bug, refactor, chore, docs",
            )
        if not self.paths:
            raise DeliveryError(EXIT_PREFLIGHT, "list at least one --path to commit")
        current = self._must(
            self._git("rev-parse", "--abbrev-ref", "HEAD"), EXIT_PREFLIGHT, "git rev-parse"
        ).stdout.strip()
        if current not in ("main", self.branch):
            raise DeliveryError(
                EXIT_PREFLIGHT, f"run from main or {self.branch}; currently on {current}"
            )
        self._must(self._git("fetch", "--prune", "origin"), EXIT_PREFLIGHT, "git fetch")
        self.merged = self._merged_elsewhere()
        if self.merged:
            commit, number = self.merged
            then = (
                "then Espansr is reinstalled and verified"
                if self.install
                else "and nothing is reinstalled (--no-install)"
            )
            say(
                f"\nRESUMING: main already has this change as {commit[:12]} "
                f'"{self.subject} (#{number})", merged elsewhere. Nothing is pushed, opened '
                f"or merged: main is fast-forwarded, {then}.\n",
                flush=True,
            )
            return

        status = self._git("status", "--porcelain", "--untracked-files=all").stdout
        changed = {line[3:].strip().strip('"').split(" -> ")[-1] for line in status.splitlines()}
        committed = set()
        if current == self.branch:
            committed = set(self._git("diff", "--name-only", "origin/main...HEAD").stdout.split())
        missing = [p for p in self.paths if p not in changed and p not in committed]
        if missing:
            raise DeliveryError(EXIT_PREFLIGHT, f"listed paths have no changes: {missing}")
        private = sorted(p for p in set(self.paths) | committed if is_local_only_template(ROOT / p))
        if private:
            raise DeliveryError(
                EXIT_PREFLIGHT, f"local-only templates are never delivered: {private}"
            )
        unclear = sorted(
            p
            for p in set(self.paths) | committed
            if is_template_path(p)
            and (ROOT / p).is_file()
            and local_only_state(ROOT / p) == "unknown"
        )
        if unclear:
            raise DeliveryError(
                EXIT_PREFLIGHT,
                "cannot tell whether these templates are local only (unreadable, invalid JSON, "
                f'or "local_only" not true/false); fix them first: {unclear}',
            )
        carried = self._local_only_history()
        if carried:
            raise DeliveryError(
                EXIT_PREFLIGHT,
                f"unpushed commits carry local-only templates, never delivered: {carried}",
            )
        # Catching up must never stash and replay uncommitted work that is not
        # part of this delivery (a staged change comes back unstaged); refuse.
        based = self._git("merge-base", "--is-ancestor", "origin/main", "HEAD").returncode == 0
        if not based:
            others = self._unlisted_changes()
            if others:
                raise DeliveryError(
                    EXIT_PREFLIGHT,
                    f"{current} is behind origin/main, and catching up would stash other "
                    f"uncommitted changes in this checkout: {others}. Nothing was committed, "
                    "stashed or rebased. Bring it up to date without stashing them (on main, "
                    "git merge --ff-only origin/main), then rerun.",
                )

        if current == "main":
            self._must(self._git("switch", "-c", self.branch), EXIT_PREFLIGHT, "git switch")
        self._must(self._git("add", "--", *self.paths), EXIT_PREFLIGHT, "git add")
        # Only the listed paths: anything else already staged (another session's
        # work, or a private template staged by hand) stays out of the commit.
        listed = [f":(literal){path}" for path in self.paths]
        staged = self._git("diff", "--cached", "--name-only", "--", *listed).stdout.split()
        if staged:
            # git reads the message, like gh the body below, as UTF-8 whatever the locale.
            with tempfile.NamedTemporaryFile(
                "w", suffix=".txt", delete=False, encoding="utf-8"
            ) as handle:
                handle.write(self.message)
            try:
                self._must(
                    self._git("commit", "-F", handle.name, "--only", "--", *listed),
                    EXIT_PREFLIGHT,
                    "git commit",
                )
            finally:
                os.unlink(handle.name)

        if not based:  # nothing else was uncommitted; never stash, whatever the config says
            rebased = self._git(
                "-c", "rebase.autoStash=false", "rebase", "--no-autostash", "origin/main"
            )
            if rebased.returncode != 0:
                self._git("rebase", "--abort")
                raise DeliveryError(
                    EXIT_PREFLIGHT,
                    "rebase onto origin/main did not complete (a conflict, or changes made "
                    "meanwhile); nothing was stashed. Resolve it and rerun",
                )

        self.candidate = self._commit_id("HEAD", EXIT_PREFLIGHT)

    def local_checks(self) -> None:
        if not self.candidate:
            self.candidate = self._commit_id("HEAD", EXIT_CHECKS)
        worktree = Path(tempfile.mkdtemp(prefix="esp-deliver-"))
        worktree.rmdir()
        # Check the whole committed tree even when the release checkout is sparse.
        self._must(
            self._git(
                "-c",
                "core.sparseCheckout=false",
                "-c",
                "core.sparseCheckoutCone=false",
                "worktree",
                "add",
                "--detach",
                str(worktree),
                self.candidate,
            ),
            EXIT_CHECKS,
            "git worktree add",
        )
        env = {**os.environ, "PYTHONPATH": str(worktree)}
        try:
            # Catch cheap formatting and discovery failures before the full suite.
            for argv in (
                [self.python, "-m", "ruff", "check", "."],
                [self.python, "-m", "black", "--check", "."],
                [self.python, "scripts/sync_discovery.py", "--check"],
                [self.python, "-m", "pytest", "-q", "--tb=short"],
            ):
                result = self._run(argv, cwd=worktree, env=env, errors="replace")
                if result.returncode != 0:
                    detail = check_failure_output(result.stdout + "\n" + result.stderr)
                    raise DeliveryError(EXIT_CHECKS, f"{' '.join(argv[1:])} failed:\n{detail}")
                if "pytest" in argv and result.stdout.strip():
                    say(masked(result.stdout.strip().splitlines()[-1]), flush=True)
        finally:
            self._git("worktree", "remove", "--force", str(worktree))

    def publish(self) -> None:
        # Read the outgoing commits again as they are now (committed, rebased),
        # and the branch the push sends, so nothing private is pushed whatever
        # changed since preflight.
        ref = f"refs/heads/{self.branch}"
        current = self._commit_id(ref, EXIT_PUBLISH)
        carried = self._local_only_history(current, EXIT_PUBLISH)
        if carried:
            raise DeliveryError(
                EXIT_PUBLISH,
                f"unpushed commits carry local-only templates, never delivered: {carried}",
            )
        if current != self.candidate:
            raise DeliveryError(EXIT_PUBLISH, f"{self.branch} moved since preflight. Rerun checks.")
        # A concurrent local commit after the comparison cannot change the push.
        force_options = [] if self.ordinary_push else ["--force-with-lease"]
        self._must(
            self._git("push", *force_options, "origin", f"{self.candidate}:{ref}"),
            EXIT_PUBLISH,
            "git push",
        )
        info = self._pull_request(self.branch, EXIT_PUBLISH, allow_missing=True)
        if info.get("state") != "OPEN":
            with tempfile.NamedTemporaryFile(
                "w", suffix=".md", delete=False, encoding="utf-8"
            ) as handle:
                handle.write(self.body)
            try:
                self._must(
                    self._run(
                        [
                            "gh",
                            "pr",
                            "create",
                            "--base",
                            "main",
                            "--head",
                            self.branch,
                            "--title",
                            self.subject,
                            "--body-file",
                            handle.name,
                        ]
                    ),
                    EXIT_PUBLISH,
                    "gh pr create",
                )
            finally:
                os.unlink(handle.name)
            info = self._pull_request(self.branch, EXIT_PUBLISH)
        self.pr_number = info["number"]
        self.pr_url = info.get("url", "")

    def _query(self, argv: list[str], code: int, timeout: float = 60):
        what = " ".join(argv[:3])
        try:
            return self._run(argv, timeout=timeout, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired as exc:
            raise DeliveryError(code, f"{what} timed out after {timeout:g}s") from exc
        except OSError as exc:
            raise DeliveryError(code, f"{what} failed: {masked(str(exc))}") from exc

    def _pull_request(self, target: str, code: int, *, allow_missing: bool = False) -> dict:
        fields = "number,state,url,headRefOid,baseRefName"
        result = self._query(["gh", "pr", "view", target, "--json", fields], code)
        if (
            allow_missing
            and result.returncode == 1
            and result.stderr.lower().startswith("no pull requests")
        ):
            return {}
        self._must(result, code, "gh pr view")
        try:
            info = json.loads(result.stdout)
            if (
                isinstance(info, dict)
                and type(info.get("number")) is int
                and info["number"] > 0
                and info.get("state") in ("OPEN", "CLOSED", "MERGED")
            ):
                return info
        except (ValueError, RecursionError):
            pass
        raise DeliveryError(code, "gh pr view returned invalid pull request data")

    def _check_head(self, number: str) -> None:
        info = self._pull_request(number, EXIT_CI)
        if (
            str(info["number"]) != number
            or info["state"] != "OPEN"
            or info.get("baseRefName") != "main"
            or info.get("headRefOid") != self.candidate
        ):
            raise DeliveryError(
                EXIT_CI, f"PR #{number} must be open against main at tested commit {self.candidate}"
            )

    def _ci_checks(self, number: str) -> list[dict]:
        query = ["gh", "pr", "checks", number, "--json", "name,bucket,state"]
        result = self._query(query, EXIT_CI, min(60, self.checks_timeout))
        # gh exits 8 for pending checks and 1 for failed checks or a command error.
        if result.returncode == 1 and result.stderr.lower().startswith("no checks reported"):
            return []
        if result.returncode not in (0, 1, 8) or (result.returncode and not result.stdout.strip()):
            self._must(result, EXIT_CI, "gh pr checks")
        try:
            rows = json.loads(result.stdout)
        except (ValueError, RecursionError) as exc:
            raise DeliveryError(EXIT_CI, "gh pr checks returned invalid JSON") from exc
        if not isinstance(rows, list) or not all(
            isinstance(row, dict)
            and isinstance(row.get("name"), str)
            and row["name"].strip()
            and isinstance(row.get("state"), str)
            and row["state"].strip()
            and row.get("bucket") in ("pass", "fail", "pending", "cancel", "skipping")
            for row in rows
        ):
            raise DeliveryError(EXIT_CI, "gh pr checks returned invalid check data")
        if result.returncode == 1 and not any(row["bucket"] in ("fail", "cancel") for row in rows):
            self._must(result, EXIT_CI, "gh pr checks")
        if result.returncode == 8 and not any(row["bucket"] == "pending" for row in rows):
            self._must(result, EXIT_CI, "gh pr checks")
        return rows

    def wait_for_ci(self) -> None:
        number = str(self.pr_number)
        self._check_head(number)
        deadline = time.monotonic() + 5 * 60
        while True:
            # An optional job can finish before GitHub registers the test matrix.
            checks = self._ci_checks(number)
            missing = REQUIRED_CI - {c["name"] for c in checks}
            if not missing or any(c["bucket"] in ("fail", "cancel") for c in checks):
                break
            if time.monotonic() > deadline:
                raise DeliveryError(EXIT_CI, f"Missing CI checks: {', '.join(sorted(missing))}")
            self.sleep(15)
        watched = self._query(
            ["gh", "pr", "checks", number, "--watch", "--fail-fast", "--interval", "30"],
            EXIT_CI,
            self.checks_timeout,
        )
        # gh can report success for a skipped job. Require positive evidence for each gate.
        final = self._ci_checks(number)
        missing = REQUIRED_CI - {c["name"] for c in final}
        problems = [f"{name} missing" for name in sorted(missing)]
        for check in final:
            name, bucket = check["name"], check["bucket"]
            if bucket in ("fail", "cancel", "pending") or (
                name in REQUIRED_CI and (bucket != "pass" or check.get("state") != "SUCCESS")
            ):
                problems.append(f"{name} {check.get('state') or bucket}")
        if watched.returncode or problems:
            detail = ", ".join(problems) or masked(watched.stderr.strip()) or "gh pr checks failed"
            raise DeliveryError(EXIT_CI, f"CI did not pass: {detail}")
        self._check_head(number)

    def merge(self) -> None:
        number = str(self.pr_number)
        self._must(
            self._run(
                [
                    "gh",
                    "pr",
                    "merge",
                    number,
                    "--squash",
                    "--subject",
                    f"{self.subject} (#{number})",
                    "--body",
                    self.commit_body,
                    "--match-head-commit",
                    self.candidate,
                ]
            ),
            EXIT_MERGE,
            "gh pr merge",
        )
        self._must(self._git("switch", "main"), EXIT_MERGE, "git switch main")
        self._must(self._git("pull", "--ff-only", "origin", "main"), EXIT_MERGE, "git pull")
        ref = f"refs/heads/{self.branch}"
        if self._git(
            "push", f"--force-with-lease={ref}:{self.candidate}", "origin", "--delete", ref
        ).returncode:
            say(f"Remote branch {self.branch} already absent, changed or could not be deleted.")
        self._delete_local_branch(self.candidate)

    def _delete_local_branch(self, expected: str) -> None:
        """Leave a checked-out or concurrently updated branch untouched."""
        ref = f"refs/heads/{self.branch}"
        occupied = self._git("for-each-ref", "--format=%(worktreepath)", ref)
        if (
            occupied.returncode
            or occupied.stdout.strip()
            or self._git("update-ref", "--no-deref", "-d", ref, expected).returncode
        ):
            say(f"Kept the local branch {self.branch}: in use, changed or could not be deleted.")

    def catch_up(self) -> None:
        """Resume after a merge done elsewhere: bring main up to it, push nothing.

        The fetch already ran in preflight. Main is fast-forwarded to
        origin/main and must then contain the merge. The local branch is
        deleted only when main contains it or it holds exactly the merged
        change, so another session's commits on it are never lost. The remote
        branch is left as it is: deleting it would be a push.
        """
        commit, number = self.merged
        self.pr_number = number
        self.pr_url = self._pull_request_url(number)
        current = self._git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if current != "main":
            self._must(self._git("switch", "main"), EXIT_MERGE, "git switch main")
        self._must(
            self._git("merge", "--ff-only", "refs/remotes/origin/main"),
            EXIT_MERGE,
            "fast-forwarding main to origin/main (nothing was pushed)",
        )
        if self._git("merge-base", "--is-ancestor", commit, "HEAD").returncode != 0:
            raise DeliveryError(
                EXIT_MERGE, f"main does not contain the merge {commit} after the fast-forward"
            )
        branch_ref = f"refs/heads/{self.branch}"
        branch = self._git("rev-parse", "--verify", "--quiet", branch_ref)
        if branch.returncode == 0:
            tip = branch.stdout.strip()
            contained = self._git("merge-base", "--is-ancestor", tip, "HEAD").returncode
            base = self._git("merge-base", tip, commit).stdout.strip()
            mine = self._patch_id(base, tip) if base else None
            if contained == 0 or (mine and mine == self._patch_id(f"{commit}^1", commit)):
                self._delete_local_branch(tip)
            else:
                say(
                    f"Kept the local branch {self.branch}: its commits are not exactly the merged "
                    "change. Delete it yourself once nothing on it is needed.",
                    flush=True,
                )
        self.install_commit = self._must(
            self._git("rev-parse", "HEAD"), EXIT_MERGE, "git rev-parse HEAD"
        ).stdout.strip()
        if self.install_commit != commit:
            say(
                f"main is at {self.install_commit[:12]}, which contains the merge {commit[:12]} "
                f"of #{number} and later commits; Espansr is reinstalled from main as it is now.",
                flush=True,
            )

    def reinstall(self) -> None:
        command = [self.python, "-m", "espansr", "refresh"]
        if self.install_from_release and self.install_commit:
            # A resumed run reinstalls from main as fast-forwarded; it contains the merge.
            if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", self.install_commit):
                raise DeliveryError(EXIT_INSTALL, "main's commit is not a full commit ID")
            command.extend(["--from-checkout", self.install_commit])
        elif self.install_from_release:
            merged = self._must(
                self._query(
                    [
                        "gh",
                        "pr",
                        "view",
                        str(self.pr_number),
                        "--json",
                        "mergeCommit",
                        "--jq",
                        ".mergeCommit.oid",
                    ],
                    EXIT_INSTALL,
                ),
                EXIT_INSTALL,
                "reading the pull request's merge commit",
            ).stdout.strip()
            if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", merged):
                raise DeliveryError(EXIT_INSTALL, "GitHub did not report a full merge commit ID")
            command.extend(["--from-checkout", merged])

        log = Path(tempfile.gettempdir()) / "espansr-deliver-refresh.log"
        # The installer restarts Espanso; never hand it a pipe the daemon could inherit.
        with open(log, "w", encoding="utf-8") as handle:
            result = self._run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
            )
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        say("\n".join(lines[-12:]))
        if result.returncode != 0:
            raise DeliveryError(EXIT_INSTALL, f"espansr refresh failed; log: {log}")
        # The refresh's own report of updates it skipped for preserved starters
        # belongs in the summary even when it scrolled out of the tail.
        self.preserved_report = skipped_preserved_report(lines)
        if self.preserved_report and self.preserved_report[0] not in lines[-12:]:
            say("\n".join(self.preserved_report))

    def verify(self) -> list[str]:
        evidence = []
        doctor = self._run([self.python, "-m", "espansr", "doctor"], stdin=subprocess.DEVNULL)
        output = doctor.stdout + doctor.stderr
        if doctor.returncode != 0:
            raise DeliveryError(EXIT_VERIFY, f"espansr doctor reported a failure:\n{output}")
        if self.is_windows and INDEPENDENT_LINE not in output:
            raise DeliveryError(EXIT_VERIFY, f"Espanso is not running independently:\n{output}")
        evidence.append(
            "espansr doctor: no failures" + (f"; {INDEPENDENT_LINE}" if self.is_windows else "")
        )

        templates = [p for p in self.paths if p.startswith("templates/") and p.endswith(".json")]
        if templates:
            installed = json.loads(
                self._must(
                    self._run([self.python, "-c", INSTALLED_STATE_SCRIPT]),
                    EXIT_VERIFY,
                    "reading the installed templates and Espanso matches",
                ).stdout
            )
            live_dir = Path(installed["templates_dir"])
            matches = installed["matches"]
            # Live starters the user listed in preserved-starters.json are theirs: an
            # update skips them, so main's version is reported, never forced in.
            preserved = set(installed.get("preserved") or [])
            matched, skipped = [], []
            for rel in templates:
                source = ROOT / rel
                if not source.is_file():
                    continue  # a removed template has no installed copy to compare
                expected = json.loads(source.read_text(encoding="utf-8"))
                copy = live_dir / source.name
                if not copy.is_file() or json.loads(copy.read_text(encoding="utf-8")) != expected:
                    if source.name in preserved and copy.is_file():
                        skipped.append(rel)
                        continue
                    raise DeliveryError(EXIT_VERIFY, f"installed copy differs from main: {rel}")
                trigger = expected.get("trigger")
                if trigger and (
                    trigger not in matches
                    or (not expected.get("variables") and matches[trigger] != expected["content"])
                ):
                    raise DeliveryError(
                        EXIT_VERIFY, f"Espanso's {trigger} expansion differs from main: {rel}"
                    )
                matched.append(rel)
            if matched:
                evidence.append(
                    f"installed copies and Espanso expansions match main: {', '.join(matched)}"
                )
            for rel in skipped:
                name = Path(rel).name
                line = (
                    f"skipped {rel}: the installed copy is the user's own "
                    "(preserved-starters.json), so main's version was not installed. Apply it "
                    f"only when the user says so: espansr starters --adopt {name}"
                )
                say(line, flush=True)
                evidence.append(line)
        return evidence + self.preserved_report

    def deliver(self) -> int:
        try:
            self.preflight()
            if self.merged:
                self.catch_up()
            else:
                self.local_checks()
                self.publish()
                self.wait_for_ci()
                self.merge()
            if self.install:
                self.reinstall()
            evidence = self.verify() if self.install else ["reinstall skipped (--no-install)"]
        except DeliveryError as exc:
            say(f"\nDELIVERY STOPPED (exit {exc.code}): {exc}", flush=True)
            return exc.code
        merged = self._git("rev-parse", "--short", "HEAD").stdout.strip()
        say("\nDELIVERY SUMMARY")
        if self.merged:
            say(
                f"  resumed: the pull request was merged elsewhere as {self.merged[0][:12]}; "
                "this run pushed nothing and opened or merged no pull request"
            )
        say(f"  pull request: {self.pr_url or '#' + str(self.pr_number)}")
        say(f"  merged to main: {merged}")
        for line in evidence:
            say(f"  {line}")
        say("  commands run:")
        for command in self.commands:
            say(f"    {command}")
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--branch", required=True)
    parser.add_argument("--message-file", required=True, type=Path)
    parser.add_argument("--body-file", type=Path)
    parser.add_argument("--path", dest="paths", action="append", default=[])
    parser.add_argument(
        "--ordinary-push",
        action="store_true",
        help="use a plain branch push and stop on a non-fast-forward update",
    )
    install_group = parser.add_mutually_exclusive_group()
    install_group.add_argument(
        "--no-install", action="store_true", help="only when the user says so"
    )
    install_group.add_argument(
        "--install-from-release",
        action="store_true",
        help=(
            "reinstall from this clean checkout at the PR's full merge commit and record it "
            "(after a merge done elsewhere: at main's fast-forwarded commit, which contains it)"
        ),
    )
    parser.add_argument("--checks-timeout-minutes", type=float, default=45)
    args = parser.parse_args(argv)
    # Installer output can hold characters a Windows console code page lacks;
    # replace them rather than crash after the merge (say() covers direct stage calls).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not shutil.which("gh"):
        say("DELIVERY STOPPED (exit 2): the GitHub CLI (gh) is not on PATH")
        return EXIT_PREFLIGHT
    delivery = Delivery(
        branch=args.branch,
        message=args.message_file.read_text(encoding="utf-8"),
        body=args.body_file.read_text(encoding="utf-8") if args.body_file else None,
        paths=args.paths,
        install=not args.no_install,
        install_from_release=args.install_from_release,
        ordinary_push=args.ordinary_push,
        checks_timeout=args.checks_timeout_minutes * 60,
    )
    return delivery.deliver()


if __name__ == "__main__":
    sys.exit(main())
