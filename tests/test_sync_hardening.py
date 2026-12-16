"""Official main is a read-only source, even with a writable Git remote."""

import json
import subprocess

import pytest
import yaml

from espansr import __main__ as cli
from espansr.core import shared_sync
from espansr.core.config import get_config_dir, get_templates_dir
from espansr.core.install_meta import record_install_meta
from espansr.integrations import espanso


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "protocol.ext.allow=always", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    ).stdout.strip()


def fixture_url(repo, *, read_only=False):
    # Use native Git for the local protocol, including on restricted Windows
    # sessions where Git for Windows' MSYS shell cannot start.
    command = "upload-pack" if read_only else "%s"
    path = repo.as_posix().replace("%", "%%").replace(" ", "% ")
    return f"ext::git {command} {path}"


def write(root, name, trigger, body, **kwargs):
    path = root / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"name": name, "trigger": trigger, "content": body, **kwargs}
    path.write_bytes(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8") + b"\r\n")
    return path


def publish(repo, remote):
    # The owner intentionally selects synthetic bundled files on Personal.
    git(repo, "add", "--", "templates")
    git(repo, "commit", "-m", "Review shared starter changes")
    git(repo, "push", fixture_url(remote), "HEAD:refs/heads/main")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path, monkeypatch):
    for owner in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{owner}_NAME", "Synthetic maintainer")
        monkeypatch.setenv(f"GIT_{owner}_EMAIL", "example@example.invalid")
    remote, repo = tmp_path / "upstream.git", tmp_path / "personal"
    git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    git(tmp_path, "init", "-b", "main", str(repo))
    source = repo / "templates"
    for name in ("stable", "edited", "retired", "retired_edit", "removed", "preserved", "private"):
        write(source, name, f":{name}", f"Official {name} v1. ")
    write(source, "old", ":old", "Unchanged old starter.", capability_id="rename")
    write(source, "old_edit", ":old-edit", "Earlier starter.", capability_id="rename-edit")
    revision = publish(repo, remote)

    match = tmp_path / "espanso" / "match"
    match.mkdir(parents=True)
    live = get_templates_dir()
    from espansr.core.config import get_config_manager

    get_config_manager().update(**{"espanso.config_path": str(match.parent)})
    monkeypatch.setattr(cli, "_get_bundled_dir", lambda: source)
    monkeypatch.setattr(cli, "clean_stale_espanso_files", lambda: None)
    monkeypatch.setattr(espanso, "clean_stale_espanso_files", lambda: None)
    monkeypatch.setattr(espanso, "reload_managed_matches", lambda: True)
    monkeypatch.setattr(espanso, "_find_espanso_executable", lambda: None)
    monkeypatch.setattr(shared_sync, "_UPSTREAM", ("ext", fixture_url(remote)))
    return repo, remote, source, live, match, revision


def expansions(match):
    raw = yaml.safe_load((match / "espansr.yml").read_bytes())["matches"]
    assert len({row["trigger"] for row in raw}) == len(raw)
    return {row["trigger"]: row["replace"] for row in raw}


def working_files(live, match):
    return {
        str(path): path.read_bytes()
        for path in (
            *live.rglob("*.json"),
            *match.glob("*.yml"),
            get_config_dir() / "shared-starters.json",
        )
        if path.is_file()
    }


def test_pull_only_cli_preserves_overlays_and_ignores_the_fork_and_push_configuration(
    world, tmp_path, monkeypatch, capsys
):
    personal, remote, source, live, match, _ = world
    assert cli.cmd_setup(None) == 0
    mine = {
        "edited": write(live, "edited", ":edited", "Work's edited starter. \n "),
        "old_edit": write(live, "old_edit", ":old-edit", "Keep my old command."),
        "retired_edit": write(live, "retired_edit", ":retired_edit", "Keep my retired command."),
        "preserved": write(live, "preserved", ":preserved", "My selected starter."),
        "custom": write(live, "custom", ":held", "Work's own command."),
        "private": write(live / "own", "my_private", ":private", "PRIVATE-426. ", local_only=True),
    }
    # Templates can have the same display name even with different shortcuts.
    # Reapplying the same revision must keep their order in the generated YAML.
    custom = json.loads(mine["custom"].read_bytes())
    custom["name"] = "stable"
    mine["custom"].write_bytes(json.dumps(custom, indent=2).encode("utf-8"))
    (live / "private.json").unlink()  # a private owner moved into a local folder
    (live / "removed.json").unlink()
    (match / "base.yml").write_text("matches:\n- trigger: ':external'\n  replace: Existing\n")
    (live.parent / "preserved-starters.json").write_text('["preserved.json"]')
    before = {path: path.read_bytes() for path in mine.values()}

    fork, work = tmp_path / "fork.git", tmp_path / "work"
    git(tmp_path, "clone", "--bare", fixture_url(remote), str(fork))
    git(tmp_path, "clone", fixture_url(fork), str(work))
    write(work / "templates", "fork_only", ":fork-only", "Fork content")
    fork_rev = publish(work, fork)
    (work / "local.txt").write_text("a divergent local commit")
    git(work, "add", "local.txt")
    git(work, "commit", "-m", "Local Work commit")
    dirty = write(work / "templates", "dirty", ":dirty", "PRIVATE-STAGED-535", local_only=True)
    git(work, "add", "--", dirty.relative_to(work).as_posix())
    (work / "unstaged.txt").write_text("Do not touch")
    git(work, "config", "push.default", "matching")
    git(work, "config", "remote.origin.push", "HEAD:refs/heads/work-edits")
    git(work, "config", "remote.origin.pushurl", str(remote))
    record_install_meta(work)
    from espansr.core.config import get_config_manager

    get_config_manager().update(**{"remote.url": str(fork), "remote.auto_pull": True})
    (source / "retired.json").unlink()
    (source / "retired_edit.json").unlink()
    (source / "old.json").unlink()
    (source / "old_edit.json").unlink()
    write(source, "renamed", ":new", "Renamed official command.", capability_id="rename")
    write(
        source, "renamed_edit", ":new-edit", "Renamed edited command.", capability_id="rename-edit"
    )
    write(source, "collision", ":held", "Shared duplicate")
    write(source, "outside_collision", ":external", "An external match has the trigger")
    for name in ("stable", "preserved", "private", "removed"):
        write(source, name, f":{name}", f"Official {name} v2. ")
    write(source, "edited", ":edited-v2", "A shared change for the edited starter.")
    official = publish(personal, remote)
    head, status = git(work, "rev-parse", "HEAD"), git(work, "status", "--porcelain=v1")
    index = (work / ".git" / "index").read_bytes()
    git_env = tmp_path / "host-gitconfig"
    git(
        tmp_path,
        "config",
        "-f",
        str(git_env),
        f"url.{fixture_url(fork)}.insteadOf",
        fixture_url(remote),
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git_env))
    capsys.readouterr()

    commands = []
    real_run = subprocess.run

    def watch(argv, *args, **kwargs):
        commands.append(argv)
        return real_run(argv, *args, **kwargs)

    def no_install(*args):
        pytest.fail("Consumer Sync invoked an installer")

    with monkeypatch.context() as mp:
        mp.setattr(subprocess, "run", watch)
        mp.setattr(cli, "run_installer", no_install)
        mp.setattr("espansr.core.remote.RemoteManager", no_install)
        assert cli.cmd_sync(cli._build_parser().parse_args(["sync"])) == 0
        output = capsys.readouterr().out
        assert "Development checkout skipped because it has local changes." in output
        assert official in output
        for name in (
            "collision",
            "edited",
            "outside_collision",
            "preserved",
            "private",
            "removed",
            "renamed_edit",
            "retired_edit",
        ):
            assert f"Skipped {name}.json:" in output, output
        assert "PRIVATE-426" not in output
        after = working_files(live, match)
        assert cli.cmd_sync(cli._build_parser().parse_args(["sync", "--no-push"])) == 0
        assert working_files(live, match) == after
        assert "0 file(s) changed, 8 shared change(s) skipped." in capsys.readouterr().out

    assert all(argv[0] == "git" for argv in commands), commands
    forbidden = {"add", "commit", "push", "stash", "rebase", "pull", "reset", "merge", "switch"}
    assert not [argv for argv in commands if set(argv) & forbidden]
    assert git(work, "rev-parse", "HEAD") == head
    assert (work / ".git" / "index").read_bytes() == index
    assert git(work, "status", "--porcelain=v1") == status
    assert git(remote, "show-ref") == f"{official} refs/heads/main"
    assert git(fork, "show-ref") == f"{fork_rev} refs/heads/main"
    assert {path: path.read_bytes() for path in before} == before
    active = expansions(match)
    assert active == {
        ":edited": "Work's edited starter. \n ",
        ":held": "Work's own command.",
        ":new": "Renamed official command.",
        ":old-edit": "Keep my old command.",
        ":preserved": "My selected starter.",
        ":private": "PRIVATE-426. ",
        ":retired_edit": "Keep my retired command.",
        ":stable": "Official stable v2. ",
    }
    assert not (live / "old.json").exists()
    assert not (live / "retired.json").exists()
    catalog = live / "_meta" / "capabilities.json"
    assert not catalog.exists() or b'":private"' not in catalog.read_bytes()


def test_legacy_upgrade_only_replaces_proven_previous_bundle(world, capsys):
    _, _, source, live, match, _ = world
    from espansr.core.capability_catalog import publish_catalog

    # Legacy setup produced a capability receipt, but had no starter ledger.
    for path in source.glob("*.json"):
        (live / path.name).write_bytes(path.read_bytes())
    publish_catalog(source, live)
    changed = write(live, "edited", ":edited", "LOCAL LEGACY STARTER. ")
    unknown = write(live, "feat", ":feat", "Ambiguous old starter I still use. ")
    before = {p: p.read_bytes() for p in (changed, unknown)}
    write(source, "stable", ":stable", "Verified update")
    write(source, "edited", ":edited", "Bundled update")
    assert cli.cmd_setup(None) == 0
    assert {p: p.read_bytes() for p in before} == before
    assert expansions(match)[":stable"] == "Verified update"
    assert expansions(match)[":feat"] == "Ambiguous old starter I still use. "
    assert "Skipped feat.json" in capsys.readouterr().out


def test_legacy_without_evidence_keeps_a_matching_filename_and_applies_other_starters(
    world, capsys
):
    _, _, _, live, match, _ = world
    changed = write(live, "stable", ":stable", "Ambiguous legacy content. ")
    before = changed.read_bytes()
    assert cli.cmd_setup(None) == 0
    assert changed.read_bytes() == before
    assert len(expansions(match)) == 9
    assert "Skipped stable.json" in capsys.readouterr().out


@pytest.mark.parametrize("fault", ["offline", "validation", "write", "reload", "launcher"])
def test_failure_keeps_the_last_expansion_configuration(world, tmp_path, monkeypatch, fault):
    repo, remote, source, live, match, _ = world
    assert cli.cmd_setup(None) == 0
    before = working_files(live, match)
    write(source, "stable", ":stable", "Valid shared change")
    if fault == "validation":
        write(source, "duplicate", ":stable", "Rejected duplicate")
    publish(repo, remote)

    if fault == "offline":
        monkeypatch.setattr(
            shared_sync, "_UPSTREAM", ("ext", fixture_url(tmp_path / "unavailable.git"))
        )
    elif fault == "write":
        actual = shared_sync.atomic_write_bytes

        def fail_yaml(path, data):
            if path == match / "espansr.yml":
                raise OSError("fixture write failure")
            actual(path, data)

        monkeypatch.setattr(shared_sync, "atomic_write_bytes", fail_yaml)
    elif fault == "reload":
        reloads = iter([False, True])
        monkeypatch.setattr(espanso, "reload_managed_matches", lambda: next(reloads))
    elif fault == "launcher":
        monkeypatch.setattr(cli, "generate_sync_file", lambda **kwargs: False)
        assert cli.cmd_setup(None) == 1
    if fault != "launcher":
        assert cli.cmd_sync(None) == 1
    assert working_files(live, match) == before


def test_sync_button_pulls_from_read_only_remote_and_shows_held_items(
    world, make_window, qtbot, monkeypatch
):
    repo, remote, source, live, match, _ = world
    assert cli.cmd_setup(None) == 0
    write(live, "edited", ":edited", "Local editor text")
    write(source, "edited", ":edited", "Shared editor update")
    write(source, "stable", ":stable", "Shared UI update")
    revision = publish(repo, remote)
    monkeypatch.setattr(shared_sync, "_UPSTREAM", ("ext", fixture_url(remote, read_only=True)))
    record_install_meta(repo)

    window = make_window()
    window._sync_repo_btn.click()
    qtbot.waitUntil(window._sync_repo_btn.isEnabled, timeout=15000)
    assert "Skipped edited.json" in window.statusBar().currentMessage()
    assert revision in window._sync_repo_btn.toolTip()
    assert expansions(match)[":stable"] == "Shared UI update"
    assert expansions(match)[":edited"] == "Local editor text"
    assert git(remote, "rev-parse", "main") == revision


def test_local_publish_and_setup_keep_the_latest_pulled_bundle(world):
    repo, remote, source, live, match, _ = world
    assert cli.cmd_setup(None) == 0
    old = source / "stable.json"
    original = old.read_bytes()
    write(source, "stable", ":stable", "Pulled update")
    publish(repo, remote)
    assert cli.cmd_sync(None) == 0
    old.write_bytes(original)  # the recorded app checkout still has the older bundle
    assert cli.cmd_publish(None) == 0
    assert cli.cmd_setup(None) == 0
    assert expansions(match)[":stable"] == "Pulled update"
