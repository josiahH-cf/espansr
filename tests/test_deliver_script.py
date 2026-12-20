"""scripts/deliver.py: the single unattended delivery route.

Every external command goes through an injected runner, so these tests drive
the real orchestration without touching git remotes, GitHub, or Espanso.
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("deliver", ROOT / "scripts" / "deliver.py")
deliver = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deliver)

TEMPLATE = "templates/one_shot.json"
MESSAGE = "feat: add a thing\n\nWhy it matters.\n\nCo-Authored-By: Someone <x@example.com>\n"
CI_JOBS = ("ci (3.11)", "ci (3.12)", "ci (3.13)", "ci-windows", "ci-macos")
CANDIDATE = "b" * 40
BRANCH_REF = "refs/heads/agent/feat-a-thing"
REFSPEC = f"{CANDIDATE}:{BRANCH_REF}"
PASSING = json.dumps(
    [{"name": name, "bucket": "pass", "state": "SUCCESS"} for name in CI_JOBS]
    + [{"name": "automerge", "bucket": "skipping", "state": "SKIPPED"}]
)


class FakeRunner:
    """Scripted stand-in for subprocess: records argv, answers by substring."""

    def __init__(self, live_dir: Path, overrides=None, status=None, matches=None, preserved=None):
        self.calls: list[list[str]] = []
        self.preserved = preserved
        self.overrides = overrides or {}
        self.live_dir = live_dir
        template = json.loads((ROOT / TEMPLATE).read_text(encoding="utf-8"))
        self.matches = {template["trigger"]: template["content"]} if matches is None else matches
        self.pr_created = False
        self.status = status if status is not None else f" M {TEMPLATE}\n M unrelated.txt\n"

    def __call__(self, argv, cwd=None, **kwargs):
        self.calls.append(list(argv))
        key = " ".join(argv)
        for pattern, (rc, out) in self.overrides.items():
            if pattern in key:
                return subprocess.CompletedProcess(argv, rc, stdout=out, stderr="")
        if key.startswith("gh pr create"):
            self.pr_created = True
        return subprocess.CompletedProcess(argv, *self._default(key))

    def _default(self, key):
        if key.startswith("git rev-parse --verify ") and key.endswith("^{commit}"):
            return 0, CANDIDATE + "\n", ""
        if key == "git rev-parse --abbrev-ref HEAD":
            return 0, "main\n", ""
        if key.startswith("git status --porcelain"):
            return 0, self.status, ""
        if key.startswith("git diff --cached --name-only"):
            return 0, f"{TEMPLATE}\n", ""
        if key.startswith("gh pr view"):
            if not self.pr_created:
                return 1, "", "no pull requests found"
            info = {"number": 7, "state": "OPEN", "url": "https://github.com/o/r/pull/7"}
            info.update(headRefOid=CANDIDATE, baseRefName="main")
            return 0, json.dumps(info), ""
        if key.startswith("gh pr checks") and "--json" in key:
            return 0, PASSING, ""
        if key.endswith("-m espansr doctor"):
            return 0, "[ok]   Validation: all templates valid\n" + deliver.INDEPENDENT_LINE, ""
        if "get_templates_dir" in key:
            state = {"templates_dir": str(self.live_dir), "matches": self.matches}
            if self.preserved is not None:
                state["preserved"] = self.preserved
            return 0, json.dumps(state), ""
        if key.startswith("git rev-parse --short"):
            return 0, "abc1234\n", ""
        if key.startswith("git remote get-url"):
            return 0, "https://github.com/o/r.git\n", ""
        return 0, "", ""

    def index(self, fragment: str) -> int:
        for position, argv in enumerate(self.calls):
            if fragment in " ".join(argv):
                return position
        raise AssertionError(f"never ran: {fragment}")

    def ran(self, fragment: str) -> bool:
        return any(fragment in " ".join(argv) for argv in self.calls)


@pytest.fixture()
def live_dir(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    shutil.copy(ROOT / TEMPLATE, live / Path(TEMPLATE).name)
    return live


def _delivery(runner, **overrides):
    options = {
        "branch": "agent/feat-a-thing",
        "message": MESSAGE,
        "body": None,
        "paths": [TEMPLATE],
        "runner": runner,
        "python": "py",
        "is_windows": True,
        "sleep": lambda _: None,
    }
    options.update(overrides)
    return deliver.Delivery(**options)


@pytest.mark.parametrize("ordinary_push", [False, True], ids=["default", "ordinary-push"])
def test_delivers_through_every_stage_in_order(
    live_dir, capsys, tmp_path, monkeypatch, ordinary_push
):
    runner = FakeRunner(live_dir)
    delivery_type = deliver.Delivery
    monkeypatch.setattr(deliver.shutil, "which", lambda _name: "gh")
    monkeypatch.setattr(
        deliver,
        "Delivery",
        lambda **options: delivery_type(
            **options, runner=runner, python="py", is_windows=True, sleep=lambda _: None
        ),
    )
    message_file = tmp_path / "message.txt"
    message_file.write_text(MESSAGE, encoding="utf-8")
    args = [
        "--branch",
        "agent/feat-a-thing",
        "--message-file",
        str(message_file),
        "--path",
        TEMPLATE,
    ]
    if ordinary_push:
        args.append("--ordinary-push")
    assert deliver.main(args) == 0

    push = ["git", "push"]
    if not ordinary_push:
        push.append("--force-with-lease")
    push += ["origin", REFSPEC]
    push_calls = [
        argv for argv in runner.calls if argv[:2] == ["git", "push"] and "--delete" not in argv
    ]
    assert push_calls == [push]
    worktree = runner.calls[runner.index("worktree add --detach")]
    assert worktree[-1] == CANDIDATE
    assert runner.ran(f"--match-head-commit {CANDIDATE}")
    assert runner.ran(f"--force-with-lease={BRANCH_REF}:{CANDIDATE} origin --delete {BRANCH_REF}")
    assert runner.ran(f"git update-ref --no-deref -d {BRANCH_REF} {CANDIDATE}")

    order = [
        "git fetch --prune origin",
        "git switch -c agent/feat-a-thing",
        f"git add -- {TEMPLATE}",
        "git commit -F",
        "worktree add --detach",
        "py -m ruff check .",
        "py -m black --check .",
        "py scripts/sync_discovery.py --check",
        "py -m pytest -q",
        " ".join(push),
        "gh pr create --base main --head agent/feat-a-thing --title feat: add a thing",
        "gh pr checks 7 --watch --fail-fast",
        "gh pr merge 7 --squash --subject feat: add a thing (#7)",
        "git switch main",
        "git pull --ff-only origin main",
        "py -m espansr refresh",
        "py -m espansr doctor",
    ]
    positions = [runner.index(step) for step in order]
    assert positions == sorted(positions)
    summary = capsys.readouterr().out
    assert "DELIVERY SUMMARY" in summary
    assert f"installed copies and Espanso expansions match main: {TEMPLATE}" in summary
    assert deliver.INDEPENDENT_LINE in summary


@pytest.mark.parametrize("merge_commit", ["a" * 40, ""])
def test_reinstall_from_release_requires_github_merge_commit(live_dir, merge_commit):
    runner = FakeRunner(
        live_dir, overrides={"--json mergeCommit --jq .mergeCommit.oid": (0, merge_commit)}
    )
    delivery = _delivery(runner, install_from_release=True)
    if not merge_commit:
        assert delivery.deliver() == deliver.EXIT_INSTALL
        assert not runner.ran("espansr refresh")
        return

    assert delivery.deliver() == 0
    assert (
        runner.index("git pull --ff-only origin main")
        < runner.index("--json mergeCommit --jq")
        < runner.index(f"espansr refresh --from-checkout {merge_commit}")
        < runner.index("espansr doctor")
    )


def test_ordinary_push_stops_on_non_fast_forward(live_dir, capsys):
    push = ["git", "push", "origin", REFSPEC]
    runner = FakeRunner(
        live_dir,
        overrides={" ".join(push): (1, "! [rejected] agent/feat-a-thing (non-fast-forward)")},
    )

    assert _delivery(runner, ordinary_push=True).deliver() == deliver.EXIT_PUBLISH
    assert [argv for argv in runner.calls if argv[:2] == ["git", "push"]] == [push]
    assert runner.index("py scripts/sync_discovery.py --check") < runner.index(" ".join(push))
    assert not runner.ran("gh pr")
    assert not runner.ran("espansr refresh")
    assert not runner.ran("espansr doctor")
    assert "non-fast-forward" in capsys.readouterr().out


def test_privacy_check_reads_the_push_destination_right_before_the_push(live_dir):
    """What the destination has comes from the push URL itself, never from origin/main."""
    runner = FakeRunner(live_dir)
    assert _delivery(runner).deliver() == 0
    reads = [i for i, argv in enumerate(runner.calls) if argv[:2] == ["git", "ls-remote"]]
    assert reads and runner.index("git commit -F") < reads[-1]
    assert reads[-1] < runner.index("git push --force-with-lease")
    assert runner.calls[reads[-1]] == ["git", "ls-remote", "https://github.com/o/r.git"]
    assert not runner.ran("origin/main..HEAD")


def test_a_token_in_a_push_url_never_reaches_the_printed_commands(live_dir, capsys):
    url = "https://x-access-token:TOKEN-5521@github.com/o/r.git"
    runner = FakeRunner(live_dir, overrides={"git remote get-url": (0, url + "\n")})
    delivery = _delivery(runner)
    assert delivery.deliver() == 0
    assert ["git", "ls-remote", url] in runner.calls  # git still gets the real URL
    assert "TOKEN-5521" not in capsys.readouterr().out
    assert "TOKEN-5521" not in " ".join(delivery.commands)
    assert "git ls-remote https://***@github.com/o/r.git" in delivery.commands


def test_commits_only_the_listed_paths(live_dir):
    runner = FakeRunner(live_dir)
    assert _delivery(runner).deliver() == 0
    added = [argv for argv in runner.calls if argv[:2] == ["git", "add"]]
    assert added == [["git", "add", "--", TEMPLATE]]
    assert not runner.ran("unrelated.txt")


def test_reinstall_is_refresh_never_publish(live_dir):
    runner = FakeRunner(live_dir)
    assert _delivery(runner).deliver() == 0
    assert runner.ran("-m espansr refresh")
    assert not runner.ran("publish")


def test_rejects_a_branch_name_outside_the_convention(live_dir):
    runner = FakeRunner(live_dir)
    assert _delivery(runner, branch="my-branch").deliver() == deliver.EXIT_PREFLIGHT
    assert runner.calls == []


def test_refuses_a_listed_path_without_changes(live_dir):
    runner = FakeRunner(live_dir, status=" M unrelated.txt\n")
    assert _delivery(runner).deliver() == deliver.EXIT_PREFLIGHT
    assert not runner.ran("git commit")


def test_failed_local_check_stops_before_push(live_dir, capsys):
    output = (
        "...\n" * 45
        + "E   Git failed for https://user:TOKEN@example.org/remote\n"
        + "secondary error\n" * 100
        + "1 failed"
    )
    runner = FakeRunner(live_dir, overrides={"-m pytest": (1, output)})
    assert _delivery(runner).deliver() == deliver.EXIT_CHECKS
    assert not runner.ran("git push")
    assert runner.ran("git worktree remove --force")
    report = capsys.readouterr().out
    assert "Git failed for https://***@example.org/remote" in report
    assert "TOKEN" not in report and "1 failed" in report
    assert report.count("secondary error") < 100


def test_stale_discovery_stops_before_running_the_suite(live_dir):
    runner = FakeRunner(live_dir, overrides={"scripts/sync_discovery.py": (1, "stale help")})
    assert _delivery(runner).deliver() == deliver.EXIT_CHECKS
    assert not runner.ran("-m pytest")
    assert not runner.ran("git push")
    assert runner.ran("git worktree remove --force")


def test_failed_ci_stops_before_merge(live_dir, capsys):
    failing = json.dumps([{"name": "ci-windows", "bucket": "fail", "state": "FAILURE"}])
    runner = FakeRunner(
        live_dir,
        overrides={"--watch": (1, ""), "gh pr checks 7 --json": (1, failing)},
    )
    assert _delivery(runner).deliver() == deliver.EXIT_CI
    assert "ci-windows FAILURE" in capsys.readouterr().out
    assert not runner.ran("gh pr merge")
    assert not runner.ran("espansr refresh")


@pytest.mark.parametrize("job", CI_JOBS)
@pytest.mark.parametrize("outcome", ["missing", "SKIPPED", "NEUTRAL"])
def test_each_required_ci_job_needs_a_final_success(live_dir, capsys, job, outcome):
    runner = FakeRunner(live_dir)
    final = [check for check in json.loads(PASSING) if check["name"] != job]
    if outcome != "missing":
        bucket = "skipping" if outcome == "SKIPPED" else "pass"
        final.append({"name": job, "bucket": bucket, "state": outcome})

    def changed_result(argv, **kwargs):
        if "--watch" in argv:
            runner.overrides["gh pr checks 7 --json"] = (0, json.dumps(final))
        return runner(argv, **kwargs)

    assert _delivery(changed_result).deliver() == deliver.EXIT_CI
    assert f"{job} {outcome}" in capsys.readouterr().out
    assert not runner.ran("gh pr merge")
    assert not runner.ran("espansr refresh")


def test_ci_waits_for_the_matrix_when_only_optional_checks_have_appeared(live_dir):
    optional = [check for check in json.loads(PASSING) if check["name"] == "automerge"]
    runner = FakeRunner(live_dir, overrides={"gh pr checks 7 --json": (0, json.dumps(optional))})

    def register_jobs(_):
        assert not runner.ran("--watch")
        runner.overrides.clear()

    assert _delivery(runner, sleep=register_jobs).deliver() == 0


@pytest.mark.parametrize("when", ["first", "final"])
@pytest.mark.parametrize(
    ("status", "out", "err", "expected"),
    [
        (1, "", "HTTP 401 at https://u:TOKEN@example.org", "HTTP 401"),
        (4, "", "gh auth login", "gh auth login"),
        (0, "<html>", "", "invalid JSON"),
        (0, '[{"name":"ci-windows"}]', "", "invalid check data"),
        (0, "{}", "", "invalid check data"),
        (None, "", "", "timed out"),
    ],
)
def test_broken_ci_queries_fail_at_stage_five(live_dir, capsys, when, status, out, err, expected):
    runner = FakeRunner(live_dir)

    def broken(argv, **kwargs):
        if argv[1:3] == ["pr", "checks"] and "--json" in argv:
            assert 0 < kwargs["timeout"] <= 60
            if when == "first" or runner.ran("--watch"):
                if status is None:
                    raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
                return subprocess.CompletedProcess(argv, status, out, err)
        return runner(argv, **kwargs)

    delivery = _delivery(broken, sleep=lambda _: pytest.fail("command errors are not pending"))
    assert delivery.deliver() == deliver.EXIT_CI
    report = capsys.readouterr().out
    assert expected in report and "TOKEN" not in report
    assert not runner.ran("gh pr merge")


def test_no_checks_then_pending_then_success(live_dir):
    runner = FakeRunner(live_dir)
    pending = json.loads(PASSING)
    pending[0].update(bucket="pending", state="IN_PROGRESS")
    replies = iter(
        [(1, "", "no checks reported on the 'test' branch"), (8, json.dumps(pending), "")]
    )
    delays = []

    def registering(argv, **kwargs):
        if argv[1:3] == ["pr", "checks"] and "--json" in argv and not runner.ran("--watch"):
            return subprocess.CompletedProcess(argv, *next(replies))
        return runner(argv, **kwargs)

    assert _delivery(registering, sleep=delays.append).deliver() == 0
    assert delays == [15]
    assert runner.ran("gh pr merge")


def test_local_commit_during_checks_stops_publication(live_dir):
    runner = FakeRunner(live_dir, overrides={f"rev-parse --verify {BRANCH_REF}": (0, "c" * 40)})
    assert _delivery(runner).deliver() == deliver.EXIT_PUBLISH
    assert not runner.ran("git push")


@pytest.mark.parametrize("when", ["before", "during"])
def test_pr_head_changed_before_or_during_ci_stops_merge(live_dir, when):
    runner = FakeRunner(live_dir)

    def moved(argv, **kwargs):
        response = runner(argv, **kwargs)
        if argv[1:4] == ["pr", "view", "7"] and (when == "before" or runner.ran("--watch")):
            response.stdout = json.dumps(dict(json.loads(response.stdout), headRefOid="c" * 40))
        return response

    assert _delivery(moved).deliver() == deliver.EXIT_CI
    assert runner.ran("--watch") == (when == "during")
    assert not runner.ran("gh pr merge")
    assert not runner.ran("espansr refresh")


def test_pr_query_failure_does_not_create_a_second_pr(live_dir):
    runner = FakeRunner(live_dir, overrides={"gh pr view": (0, "not json")})
    assert _delivery(runner).deliver() == deliver.EXIT_PUBLISH
    assert not runner.ran("gh pr create")
    assert not runner.ran("gh pr merge")


def test_late_branch_update_rejected_by_gh_stops_cleanup(live_dir):
    runner = FakeRunner(live_dir, overrides={f"--match-head-commit {CANDIDATE}": (1, "changed")})
    assert _delivery(runner).deliver() == deliver.EXIT_MERGE
    assert not runner.ran("--delete")
    assert not runner.ran("update-ref")
    assert not runner.ran("espansr refresh")


def test_verify_requires_espanso_running_independently_on_windows(live_dir):
    runner = FakeRunner(live_dir, overrides={"-m espansr doctor": (0, "[ok]   all good\n")})
    assert _delivery(runner).deliver() == deliver.EXIT_VERIFY


def test_verify_detects_an_installed_copy_that_differs_from_main(live_dir):
    (live_dir / Path(TEMPLATE).name).write_text('{"content": "stale"}', encoding="utf-8")
    runner = FakeRunner(live_dir)
    assert _delivery(runner).deliver() == deliver.EXIT_VERIFY


def test_verify_reports_a_preserved_starter_it_skipped_instead_of_failing(live_dir, capsys):
    """Decided 2026-12-11: the user's own copy stays; delivery reports main's skipped version."""
    mine = live_dir / Path(TEMPLATE).name
    mine.write_text('{"content": "my own version", "trigger": ":one-shot"}', encoding="utf-8")
    before = mine.read_bytes()
    runner = FakeRunner(
        live_dir, matches={":one-shot": "my own version"}, preserved=[Path(TEMPLATE).name]
    )

    assert _delivery(runner).deliver() == 0

    assert mine.read_bytes() == before
    out = capsys.readouterr().out
    assert (
        f"skipped {TEMPLATE}: the installed copy is the user's own (preserved-starters.json), "
        "so main's version was not installed. Apply it only when the user says so: "
        "espansr starters --adopt one_shot.json"
    ) in out
    assert "installed copies and Espanso expansions match main" not in out


@pytest.mark.parametrize("case", ["another-file-preserved", "preserved-but-missing"])
def test_verify_still_fails_a_differing_copy_that_is_not_a_preserved_one(live_dir, case):
    copy = live_dir / Path(TEMPLATE).name
    if case == "preserved-but-missing":
        copy.unlink()  # a missing starter is seeded, never preserved
        preserved = [copy.name]
    else:
        copy.write_text('{"content": "stale"}', encoding="utf-8")
        preserved = ["other.json"]
    runner = FakeRunner(live_dir, preserved=preserved)
    assert _delivery(runner).deliver() == deliver.EXIT_VERIFY


def test_installed_state_script_names_the_live_preserved_starters(tmp_path, monkeypatch, capsys):
    import espansr.core.config as config
    import espansr.integrations.espanso as espanso

    live, match = tmp_path / "templates", tmp_path / "match"
    live.mkdir()
    match.mkdir()
    (live / "one_shot.json").write_text(
        '{"name": "One", "content": "mine", "trigger": ":one-shot"}', encoding="utf-8"
    )
    (tmp_path / "preserved-starters.json").write_text(
        '["one_shot.json", "absent.json"]', encoding="utf-8"
    )
    (match / "espansr.yml").write_text(
        "matches:\n  - trigger: ':one-shot'\n    replace: mine\n", encoding="utf-8"
    )
    monkeypatch.setattr(config, "get_templates_dir", lambda: live)
    monkeypatch.setattr(espanso, "get_match_dir", lambda: match)

    exec(compile(deliver.INSTALLED_STATE_SCRIPT, "<installed-state>", "exec"), {})

    assert json.loads(capsys.readouterr().out) == {
        "templates_dir": str(live),
        "matches": {":one-shot": "mine"},
        "preserved": ["one_shot.json"],
    }


def test_the_summary_carries_the_refresh_report_of_skipped_preserved_starters(
    live_dir, capsys, tmp_path, monkeypatch
):
    monkeypatch.setattr(deliver.tempfile, "gettempdir", lambda: str(tmp_path))
    report = [
        "Kept 1 preserved starter(s) as they are (preserved-starters.json); their bundled "
        "update was skipped:",
        "  finance_review.json: bundled 0123456789ab differs from yours ba9876543210 in: content",
        "    skipped bundled version: C:\\checkout\\templates\\finance_review.json",
        "    to apply it, backing yours up first: espansr starters --adopt finance_review.json",
    ]
    fake = FakeRunner(live_dir)

    def runner(argv, cwd=None, **kwargs):
        if argv[1:4] == ["-m", "espansr", "refresh"]:
            kwargs["stdout"].write("\n".join(["Templates: ok", *report, *["more"] * 20]) + "\n")
        return fake(argv, cwd=cwd, **kwargs)

    assert _delivery(runner).deliver() == 0

    out = capsys.readouterr().out
    summary = out[out.index("DELIVERY SUMMARY") :]
    assert "\n".join(f"  {line}" for line in report) in summary
    assert deliver.skipped_preserved_report(["Templates: ok", "  indented", "Done"]) == []


def test_failed_reinstall_stops_with_its_own_exit_code(live_dir):
    runner = FakeRunner(live_dir, overrides={"-m espansr refresh": (1, "")})
    assert _delivery(runner).deliver() == deliver.EXIT_INSTALL
    assert not runner.ran("espansr doctor")


def test_verify_detects_a_stale_espanso_expansion(live_dir):
    """The store can update while the match file write fails; the trigger then expands old text."""
    runner = FakeRunner(live_dir, matches={":one-shot": "old text"})
    assert _delivery(runner).deliver() == deliver.EXIT_VERIFY


def test_commit_message_and_pr_body_reach_git_and_gh_as_utf8(live_dir, monkeypatch):
    """Windows Python writes text in the locale code page (often cp1252) unless told otherwise."""
    real = deliver.tempfile.NamedTemporaryFile

    def locale_default(mode="w+b", *args, encoding=None, **kwargs):
        if "b" not in mode and encoding is None:
            encoding = "cp1252"
        return real(mode, *args, encoding=encoding, **kwargs)

    monkeypatch.setattr(deliver.tempfile, "NamedTemporaryFile", locale_default)
    runner, read = FakeRunner(live_dir), {}

    def reading(argv, cwd=None, **kwargs):
        for flag in ("-F", "--body-file"):
            if flag in argv:  # git commit -F and gh pr create --body-file read the bytes
                read[argv[1]] = Path(argv[argv.index(flag) + 1]).read_bytes()
        return runner(argv, cwd=cwd, **kwargs)

    message = "feat: add a thing — café\n\nWhy it matters.\n"
    body = "Why it matters.\n\n\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)\n"
    assert _delivery(reading, message=message, body=body).deliver() == 0
    assert read["commit"].decode("utf-8").replace("\r\n", "\n") == message
    assert read["pr"].decode("utf-8").replace("\r\n", "\n") == body


def _cp1252_console():
    """stdout as Windows Python opens redirected output without PYTHONUTF8.

    surrogateescape covers only lone surrogates: U+FFFD or a check mark still raises.
    """
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="surrogateescape")


@pytest.mark.parametrize("refresh_exit", [0, 1], ids=["installed", "refresh-failed"])
def test_reinstall_called_directly_prints_the_refresh_log_on_a_cp1252_console(
    live_dir, tmp_path, monkeypatch, refresh_exit
):
    """A script that calls the stages itself, not main(), still learns how reinstall ended.

    The installer writes an ellipsis in the console code page, which the UTF-8
    read of the refresh log turns into U+FFFD, and a check mark: cp1252 has
    neither. Printing them raised UnicodeEncodeError after Espansr was
    installed, so the caller never got the stage's result or exit code.
    """
    console = _cp1252_console()
    monkeypatch.setattr(deliver.sys, "stdout", console)
    monkeypatch.setattr(deliver.tempfile, "gettempdir", lambda: str(tmp_path))
    runner = FakeRunner(live_dir)

    def installer(argv, cwd=None, **kwargs):
        if argv[1:] == ["-m", "espansr", "refresh"]:  # the child writes the log file itself
            log = kwargs["stdout"].fileno()
            os.write(log, "Reinstalling espansr via install.ps1\u2026\r\n".encode("cp1252"))
            os.write(log, "[ok]   synced \u2713\r\n".encode("utf-8"))
            return subprocess.CompletedProcess(argv, refresh_exit)
        return runner(argv, cwd=cwd, **kwargs)

    delivery = _delivery(installer)
    if refresh_exit:
        with pytest.raises(deliver.DeliveryError) as stopped:
            delivery.reinstall()
        assert stopped.value.code == deliver.EXIT_INSTALL
    else:
        delivery.reinstall()
    console.flush()
    shown = console.buffer.getvalue().decode("cp1252")
    assert "$ py -m espansr refresh" in shown
    assert "Reinstalling espansr via install.ps1?" in shown
    assert "[ok]   synced ?" in shown


def test_deliver_called_directly_reports_a_stop_reason_cp1252_cannot_encode(live_dir, monkeypatch):
    """The stop reason prints with "?" for what cp1252 lacks, and its exit code comes back."""
    console = _cp1252_console()
    monkeypatch.setattr(deliver.sys, "stdout", console)
    runner = FakeRunner(live_dir, overrides={"-m espansr doctor": (1, "[fail] Espanso \u2717")})
    assert _delivery(runner).deliver() == deliver.EXIT_VERIFY
    console.flush()
    shown = console.buffer.getvalue().decode("cp1252")
    assert "DELIVERY STOPPED (exit 8): espansr doctor reported a failure" in shown
    assert "[fail] Espanso ?" in shown


# ── Catching up with origin/main never stashes other work (real Git) ────────

FOREIGN = ".codex/config.toml"  # another tool's edit in the same checkout


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_local_checks_use_a_complete_worktree_from_a_sparse_checkout(tmp_path, monkeypatch):
    repo = tmp_path / "release"
    relative = "templates/delivery-fixture.json"
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    template = repo / relative
    template.parent.mkdir()
    template.write_text("{}", encoding="utf-8")
    _git(repo, "add", "--", relative)
    _git(
        repo,
        "-c",
        "user.name=Espansr fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "base",
    )
    head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "sparse-checkout", "set", "--no-cone", "/*", f"!/{relative}")
    patterns = _git(repo, "sparse-checkout", "list")
    assert not template.exists()

    checked_worktrees = set()

    def run_local_git_and_check_tree(argv, cwd, **kwargs):
        if argv[0] == "git":
            return deliver.run(argv, cwd=repo, **kwargs)
        if cwd == repo or not (cwd / relative).is_file():
            pytest.fail("checks did not receive a complete temporary worktree", pytrace=False)
        if _git(cwd, "rev-parse", "HEAD") != head:
            pytest.fail("checks did not receive the candidate commit", pytrace=False)
        checked_worktrees.add(cwd)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(deliver.tempfile, "tempdir", str(tmp_path))
    _delivery(run_local_git_and_check_tree).local_checks()

    assert len(checked_worktrees) == 1
    assert not checked_worktrees.pop().exists()
    assert not template.exists()
    assert _git(repo, "sparse-checkout", "list") == patterns
    assert _git(repo, "config", "--get", "core.sparseCheckout") == "true"
    assert _git(repo, "config", "--get", "core.sparseCheckoutCone") == "false"
    assert _git(repo, "status", "--porcelain") == ""


@pytest.fixture()
def checkout(tmp_path, monkeypatch):
    """A checkout of origin/main with a foreign tracked file, and a second clone to move origin."""
    for key in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(key, "espansr test")
    for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(key, "test@example.invalid")
    bare, repo, other = tmp_path / "origin.git", tmp_path / "repo", tmp_path / "other"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "templates").mkdir()
    (repo / "templates" / "shared.json").write_text(
        json.dumps({"name": "Shared", "content": "v1", "trigger": ":shared"}), encoding="utf-8"
    )
    (repo / ".codex").mkdir()
    (repo / FOREIGN).write_text('model = "a"\n', encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-q", "-u", "origin", "main")
    _git(tmp_path, "clone", "-q", str(bare), str(other))
    (repo / "templates" / "shared.json").write_text(
        json.dumps({"name": "Shared", "content": "v2", "trigger": ":shared"}), encoding="utf-8"
    )
    monkeypatch.setattr(deliver, "ROOT", repo)
    return repo, other


def _move_origin(other: Path) -> None:
    (other / "README.md").write_text("upstream moved on\n", encoding="utf-8")
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "upstream")
    _git(other, "push", "-q", "origin", "main")


def _real_delivery(repo: Path):
    def in_repo(argv, cwd=None, **kwargs):
        return deliver.run(argv, cwd=repo, **kwargs)

    return deliver.Delivery(
        branch="agent/feat-shared",
        message="feat: shared v2\n",
        body=None,
        paths=["templates/shared.json"],
        runner=in_repo,
    )


@pytest.mark.parametrize("moved", [False, True])
def test_cleanup_only_deletes_the_tested_revision(checkout, moved):
    """Real Git, including a remote update after the simulated squash merge."""
    repo, other = checkout
    run = _real_delivery(repo)
    run.preflight()
    branch = run.branch
    _git(repo, "push", "origin", branch)
    _git(other, "fetch", "origin", branch)
    _git(other, "merge", "--squash", "FETCH_HEAD")
    _commit_all(other, "feat: shared v2 (#7)")
    _git(other, "push", "origin", "main")
    if moved:
        (repo / "other.txt").write_text("somebody else's change\n", encoding="utf-8")
        later = _commit_all(repo, "wip: concurrent work")
        _git(repo, "push", "origin", branch)
    real = run.runner

    def merged(argv, **kwargs):
        if argv[:3] == ["gh", "pr", "merge"]:
            return subprocess.CompletedProcess(argv, 0)
        return real(argv, **kwargs)

    run.pr_number = 7
    run.runner = merged
    run.merge()
    remote = _git(repo, "ls-remote", "--heads", "origin", f"refs/heads/{branch}")
    if moved:
        assert _git(repo, "rev-parse", branch) == later
        assert remote.split()[0] == later
    else:
        assert _git(repo, "branch", "--list", branch) == ""
        assert remote == ""


def _dirty_foreign(repo: Path, shape: str) -> None:
    """unstaged: the working tree differs; staged: index and working tree do;
    staged-back: other content is staged, then the working tree is put back to HEAD."""
    path = repo / FOREIGN
    original = path.read_bytes()
    path.write_text('model = "b"  # theirs\n', encoding="utf-8")
    if shape != "unstaged":
        _git(repo, "add", FOREIGN)
    if shape == "staged-back":
        path.write_bytes(original)


def _foreign_state(repo: Path) -> tuple[str, bytes]:
    """The foreign file's index entry (mode, blob, stage) and working-tree bytes."""
    return _git(repo, "ls-files", "-s", "--", FOREIGN), (repo / FOREIGN).read_bytes()


def _stashing(commands: list[str]) -> list[str]:
    return [c for c in commands if " rebase " in f" {c} " or " stash" in c]


@pytest.mark.parametrize("shape", ["unstaged", "staged", "staged-back"])
def test_catching_up_refuses_instead_of_stashing_other_uncommitted_work(checkout, shape):
    repo, other = checkout
    _move_origin(other)
    _dirty_foreign(repo, shape)
    before = _git(repo, "rev-parse", "HEAD"), _foreign_state(repo)
    delivery = _real_delivery(repo)

    with pytest.raises(deliver.DeliveryError, match=r"behind origin/main.*\.codex/config\.toml"):
        delivery.preflight()

    assert _stashing(delivery.commands) == []
    assert (_git(repo, "rev-parse", "HEAD"), _foreign_state(repo)) == before
    assert _git(repo, "branch", "--show-current") == "main"
    assert _git(repo, "stash", "list") == ""


@pytest.mark.parametrize("shape", ["unstaged", "staged-back"])
def test_other_uncommitted_work_stays_as_it_is_when_already_up_to_date(checkout, shape):
    repo, _ = checkout
    _dirty_foreign(repo, shape)
    before = _foreign_state(repo)

    _real_delivery(repo).preflight()

    assert _git(repo, "show", "--name-only", "--format=", "HEAD") == "templates/shared.json"
    assert _foreign_state(repo) == before


def test_a_change_made_while_catching_up_is_never_stashed_even_with_autostash_set(checkout):
    """Another session stages a change between the check and the rebase."""
    repo, other = checkout
    _move_origin(other)
    _git(repo, "config", "rebase.autoStash", "true")  # what the rebase would inherit
    delivery = _real_delivery(repo)
    run, seen = delivery.runner, []

    def meanwhile(argv, cwd=None, **kwargs):
        if "rebase" in argv and "--abort" not in argv:
            _dirty_foreign(repo, "staged-back")
            seen.append(_foreign_state(repo))
        return run(argv, cwd=cwd, **kwargs)

    delivery.runner = meanwhile
    with pytest.raises(deliver.DeliveryError, match="nothing was stashed"):
        delivery.preflight()

    assert len(seen) == 1 and _foreign_state(repo) == seen[0]
    assert _git(repo, "stash", "list") == ""


def test_a_delivery_with_nothing_else_uncommitted_still_catches_up(checkout):
    repo, other = checkout
    _move_origin(other)

    _real_delivery(repo).preflight()

    assert _git(repo, "merge-base", "--is-ancestor", "origin/main", "HEAD") == ""
    assert _git(repo, "log", "-1", "--format=%s") == "feat: shared v2"
    assert (repo / "README.md").is_file()


# ── Resuming after a merge done elsewhere (real Git) ─────────────────────────

SHARED = "templates/shared.json"
RESUMED = ["CHANGELOG.md", SHARED]
RESUME_MESSAGE = "feat: shared v2\n\nWhy it matters.\n"


def _shared(content: str) -> str:
    return json.dumps({"name": "Shared", "content": content, "trigger": ":shared"})


def _commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def elsewhere(tmp_path, monkeypatch):
    """A release checkout stopped on its branch, and a second clone that merged the change.

    As on 2026-12-10: Windows committed the change and could not push, so a
    WSL clone pushed, waited for CI and squash-merged it as "<subject> (#7)".
    """
    for key in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(key, "espansr test")
    for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(key, "test@example.invalid")
    bare, repo, other = tmp_path / "origin.git", tmp_path / "release", tmp_path / "other"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(tmp_path, "clone", "-q", str(bare), str(repo))
    (repo / "templates").mkdir()
    (repo / SHARED).write_text(_shared("v1"), encoding="utf-8")
    (repo / "CHANGELOG.md").write_text("## [Unreleased]\n\n- older entry\n", encoding="utf-8")
    _commit_all(repo, "base")
    _git(repo, "push", "-q", "origin", "HEAD:main")
    _git(repo, "switch", "-q", "-c", "agent/feat-shared")
    (repo / SHARED).write_text(_shared("v2"), encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        "## [Unreleased]\n\n- shared v2\n- older entry\n", encoding="utf-8"
    )
    branch_commit = _commit_all(repo, RESUME_MESSAGE.splitlines()[0])
    _git(tmp_path, "clone", "-q", str(bare), str(other))
    _git(other, "fetch", "-q", str(repo), "agent/feat-shared")
    _git(other, "merge", "-q", "--squash", "FETCH_HEAD")
    merge = _commit_all(other, "feat: shared v2 (#7)")
    _git(other, "push", "-q", "origin", "HEAD:main")
    live = tmp_path / "live"
    live.mkdir()
    (live / "shared.json").write_text(_shared("v2"), encoding="utf-8")
    monkeypatch.setattr(deliver, "ROOT", repo)
    monkeypatch.setattr(deliver.tempfile, "gettempdir", lambda: str(tmp_path))
    return {
        "bare": bare,
        "repo": repo,
        "other": other,
        "live": live,
        "merge": merge,
        "branch_commit": branch_commit,
    }


def _resume_delivery(env, **overrides):
    """deliver.py on the release checkout: real Git, a signed-out gh, a fake Espansr."""
    calls = []

    def runner(argv, cwd=None, **kwargs):
        calls.append(" ".join(argv))
        if argv[0] == "git":
            return deliver.run(argv, cwd=env["repo"], **kwargs)
        if argv[0] == "gh":  # Windows on 2026-12-10: no GitHub sign-in
            return subprocess.CompletedProcess(argv, 4, stdout="", stderr="gh auth login")
        if argv[1:4] == ["-m", "espansr", "refresh"]:
            return subprocess.CompletedProcess(argv, 0)
        if argv[1:] == ["-m", "espansr", "doctor"]:
            out = "[ok]   all good\n" + deliver.INDEPENDENT_LINE
            return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
        if argv[1] == "-c":
            state = {"templates_dir": str(env["live"]), "matches": {":shared": "v2"}}
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(state), stderr="")
        raise AssertionError(f"unexpected command: {argv}")

    options = {
        "branch": "agent/feat-shared",
        "message": RESUME_MESSAGE,
        "body": None,
        "paths": RESUMED,
        "runner": runner,
        "python": "py",
        "is_windows": True,
        "sleep": lambda _: None,
    }
    options.update(overrides)
    return deliver.Delivery(**options), calls


def _origin_refs(bare: Path) -> str:
    return _git(bare, "for-each-ref", "--format=%(refname) %(objectname)")


def _never_published(calls: list[str]) -> None:
    for fragment in ("git push", "gh ", "git commit", "git rebase", "-m pytest", "stash"):
        assert not [c for c in calls if fragment in c], fragment


@pytest.mark.parametrize("from_release", [True, False], ids=["install-from-release", "refresh"])
def test_a_rerun_after_a_merge_done_elsewhere_resumes_without_pushing(
    elsewhere, capsys, from_release
):
    env = elsewhere
    before = _origin_refs(env["bare"])
    delivery, calls = _resume_delivery(env, install_from_release=from_release)

    assert delivery.deliver() == 0

    _never_published(calls)
    assert _origin_refs(env["bare"]) == before
    repo = env["repo"]
    assert _git(repo, "branch", "--show-current") == "main"
    assert _git(repo, "rev-parse", "HEAD") == env["merge"] == _git(repo, "rev-parse", "origin/main")
    assert _git(repo, "branch", "--list", "agent/feat-shared") == ""  # exactly the merged change
    refresh = [c for c in calls if "-m espansr refresh" in c]
    expected = f"py -m espansr refresh --from-checkout {env['merge']}"
    assert refresh == [expected if from_release else "py -m espansr refresh"]
    order = ["git fetch --prune origin", "git merge --ff-only", "espansr refresh", "espansr doctor"]
    positions = [next(i for i, c in enumerate(calls) if step in c) for step in order]
    assert positions == sorted(positions)
    out = capsys.readouterr().out
    assert f'RESUMING: main already has this change as {env["merge"][:12]}' in out
    assert "resumed: the pull request was merged elsewhere" in out
    assert "this run pushed nothing and opened or merged no pull request" in out
    assert "pull request: #7" in out
    assert f"installed copies and Espanso expansions match main: {SHARED}" in out


def test_a_rerun_on_a_main_that_already_has_the_merge_reinstalls_and_verifies(elsewhere, capsys):
    """An earlier run merged, pulled and then stopped at reinstall (exit 7)."""
    env = elsewhere
    repo = env["repo"]
    _git(repo, "switch", "-q", "main")
    _git(repo, "pull", "-q", "--ff-only", "origin", "main")
    _git(repo, "branch", "-q", "-D", "agent/feat-shared")
    delivery, calls = _resume_delivery(env, install_from_release=True)

    assert delivery.deliver() == 0

    _never_published(calls)
    assert f"py -m espansr refresh --from-checkout {env['merge']}" in calls
    assert "espansr doctor" in " ".join(calls)
    assert "RESUMING" in capsys.readouterr().out


def test_a_resume_installs_main_as_it_is_now_when_main_moved_past_the_merge(elsewhere, capsys):
    env = elsewhere
    other = env["other"]
    (other / "CHANGELOG.md").write_text(
        "## [Unreleased]\n\n- a later change\n- shared v2\n- older entry\n", encoding="utf-8"
    )
    later = _commit_all(other, "docs: a later change (#8)")
    _git(other, "push", "-q", "origin", "HEAD:main")
    delivery, calls = _resume_delivery(env, install_from_release=True)

    assert delivery.deliver() == 0

    _never_published(calls)
    assert _git(env["repo"], "rev-parse", "HEAD") == later
    assert f"py -m espansr refresh --from-checkout {later}" in calls
    out = capsys.readouterr().out
    assert f"which contains the merge {env['merge'][:12]} of #7 and later commits" in out


def test_another_sessions_commit_on_the_branch_keeps_the_branch(elsewhere, capsys):
    env = elsewhere
    repo = env["repo"]
    (repo / "notes.txt").write_text("another session's work\n", encoding="utf-8")
    theirs = _commit_all(repo, "wip: another session")
    delivery, calls = _resume_delivery(env)

    assert delivery.deliver() == 0

    _never_published(calls)
    assert _git(repo, "rev-parse", "agent/feat-shared") == theirs
    assert "Kept the local branch agent/feat-shared" in capsys.readouterr().out


@pytest.mark.parametrize("shape", ["older-same-subject", "follow-up-fix"])
def test_a_change_main_does_not_hold_yet_is_delivered_as_before(elsewhere, shape):
    """Same subject on main is not enough: main must hold this very change."""
    env = elsewhere
    repo = env["repo"]
    if shape == "older-same-subject":
        # The squash merge on main changed shared.json differently: v1 -> v1b.
        other = env["other"]
        _git(other, "reset", "-q", "--hard", "HEAD~1")
        (other / SHARED).write_text(_shared("v1b"), encoding="utf-8")
        (other / "CHANGELOG.md").write_text(
            "## [Unreleased]\n\n- shared v1b\n- older entry\n", encoding="utf-8"
        )
        _commit_all(other, "feat: shared v2 (#3)")
        _git(other, "push", "-q", "--force", "origin", "HEAD:main")
    else:
        # Merged elsewhere, then a fix was made here that main does not have yet.
        (repo / SHARED).write_text(_shared("v2 fixed"), encoding="utf-8")
    delivery, calls = _resume_delivery(env)

    if shape == "older-same-subject":
        with pytest.raises(deliver.DeliveryError, match="rebase onto origin/main did not complete"):
            delivery.preflight()  # the ordinary path: it conflicts with main's v1b
    else:
        delivery.preflight()
        assert _git(repo, "log", "-1", "--format=%s") == "feat: shared v2"
        assert _git(repo, "show", "HEAD:" + SHARED) == _shared("v2 fixed")
        assert _git(repo, "merge-base", "--is-ancestor", env["merge"], "HEAD") == ""

    assert delivery.merged is None
    assert any(c.startswith("git commit") or c.startswith("git rebase") for c in calls)
    assert not [c for c in calls if c.startswith(("git push", "gh "))]


def test_a_resume_with_no_install_only_fast_forwards_and_keeps_other_work(elsewhere, capsys):
    env = elsewhere
    repo = env["repo"]
    (repo / "scratch.txt").write_text("another session's draft\n", encoding="utf-8")
    delivery, calls = _resume_delivery(env, install=False)

    assert delivery.deliver() == 0

    _never_published(calls)
    assert not [c for c in calls if "-m espansr" in c]
    assert _git(repo, "rev-parse", "HEAD") == env["merge"]
    assert (repo / "scratch.txt").read_text(encoding="utf-8") == "another session's draft\n"
    assert _git(repo, "status", "--porcelain") == "?? scratch.txt"
    out = capsys.readouterr().out
    assert "nothing is reinstalled (--no-install)" in out
    assert "reinstall skipped (--no-install)" in out
