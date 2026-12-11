"""Selected starter overrides keep their local identity through reconciliation."""

import argparse
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from espansr.__main__ import cmd_setup, cmd_sync_bundled, main
from espansr.core.capability_catalog import publish_catalog, read_publication
from espansr.core.templates import TemplateManager, sync_bundled_templates_to_live
from espansr.integrations.espanso import sync_to_espanso


def write_template(path: Path, trigger: str, content: str) -> bytes:
    data = {"name": trigger[1:], "trigger": trigger, "content": content}
    raw = json.dumps(data, indent=2).encode() + b"\r\n"
    path.write_bytes(raw)
    return raw


def test_selected_starters_keep_bytes_and_owner_across_rename_and_retirement(tmp_path):
    live = tmp_path / "live"
    bundled = tmp_path / "bundled"
    live.mkdir()
    bundled.mkdir()
    selected = {
        "current.json": (":current", "Local current text"),
        "project_init.json": (":renamed-fixture", "Local old-name text"),
        "feat.json": (":feat", "Local retired text"),
    }
    policy = tmp_path / "preserved-starters.json"
    policy.write_text(json.dumps(list(selected)), encoding="utf-8")
    before = {
        name: write_template(live / name, trigger, content)
        for name, (trigger, content) in selected.items()
    }
    write_template(bundled / "current.json", ":current", "Bundled default")
    write_template(bundled / "project_init_llm.json", ":renamed-fixture", "New bundled filename")
    write_template(live / "regular.json", ":regular", "Previous default")
    write_template(bundled / "regular.json", ":regular", "New default")
    unbundled = write_template(live / "custom.json", ":sole-user-choice", "User-created content")

    report, result = sync_bundled_templates_to_live(live, bundled)
    assert not report.errors and report.preserved == sorted(selected)
    assert result.updated == 1 and result.copied == result.retired == result.migrated == 0
    [skipped] = report.skipped_preserved  # the one selected file with a bundled update
    assert (skipped.filename, skipped.fields) == ("current.json", ["content"])
    assert (
        skipped.bundled_sha256
        == hashlib.sha256((bundled / "current.json").read_bytes()).hexdigest()
    )
    assert skipped.local_sha256 == hashlib.sha256(before["current.json"]).hexdigest()
    assert (live / "regular.json").read_bytes() == (bundled / "regular.json").read_bytes()
    assert not (live / "project_init_llm.json").exists()
    assert {name: (live / name).read_bytes() for name in before} == before
    assert (live / "custom.json").read_bytes() == unbundled
    assert all("local_only" not in json.loads(raw) for raw in before.values())

    policy.unlink()
    _, result = sync_bundled_templates_to_live(live, bundled)
    assert result.updated == result.migrated == result.retired == 1


@pytest.mark.parametrize("policy", ["{", "[1]", '["../outside.json"]'])
def test_unreadable_preservation_policy_stops_setup_before_seeding(tmp_path, monkeypatch, policy):
    live = tmp_path / "live"
    bundled = tmp_path / "bundled"
    live.mkdir()
    bundled.mkdir()
    write_template(bundled / "fixture.json", ":fixture", "Should not be installed")
    (tmp_path / "preserved-starters.json").write_text(policy, encoding="utf-8")
    monkeypatch.setattr("espansr.__main__.get_templates_dir", lambda: live)
    monkeypatch.setattr("espansr.__main__.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr("espansr.__main__._get_bundled_dir", lambda: bundled)

    assert cmd_setup(None) == 1
    report, result = sync_bundled_templates_to_live(live, bundled)
    assert report.errors and result.copied == 0
    assert not list(live.iterdir())


def _starters(**options):
    defaults = {"apply": False, "check": False, "dry_run": False, "force": False}
    defaults.update({"verbose": False, "adopt": None, **options})
    return argparse.Namespace(**defaults)


@pytest.fixture()
def release(tmp_path):
    """A live store with a qualified publication, one preserved starter, and a new release."""
    live, bundled, match = tmp_path / "live", tmp_path / "bundled", tmp_path / "match"
    for directory in (live, bundled, match):
        directory.mkdir()
    write_template(bundled / "finance_review.json", ":finance-review", "Review v1")
    write_template(bundled / "regular.json", ":regular", "Regular v1")
    for name in ("finance_review.json", "regular.json"):
        (live / name).write_bytes((bundled / name).read_bytes())
    publish_catalog(bundled, live)
    (tmp_path / "preserved-starters.json").write_text('["finance_review.json"]', encoding="utf-8")
    mine = write_template(live / "finance_review.json", ":finance-review", "My own review")
    write_template(bundled / "finance_review.json", ":finance-review", "Review v2")
    write_template(bundled / "regular.json", ":regular", "Regular v2")
    return live, bundled, match, mine


def test_a_release_keeps_a_preserved_starter_in_use_and_reports_what_it_skipped(release, capsys):
    live, bundled, match, mine = release
    with (
        patch("espansr.integrations.espanso.get_match_dir", return_value=match),
        patch(
            "espansr.integrations.espanso.get_template_manager",
            return_value=TemplateManager(templates_dir=live),
        ),
        patch("espansr.integrations.espanso.validate_all", return_value=[]),
        patch("espansr.integrations.espanso.clean_stale_espanso_files"),
    ):
        assert sync_to_espanso(update_bundled=True, templates_dir=live, bundled_dir=bundled)

    assert (live / "finance_review.json").read_bytes() == mine
    assert (live / "regular.json").read_bytes() == (bundled / "regular.json").read_bytes()
    output = yaml.safe_load((match / "espansr.yml").read_text(encoding="utf-8"))
    matches = {entry["trigger"]: entry["replace"] for entry in output["matches"]}
    assert matches == {":finance-review": "My own review", ":regular": "Regular v2"}
    out = capsys.readouterr().out
    assert "Kept 1 preserved starter(s) as they are" in out
    assert "finance_review.json: bundled " in out and "in: content" in out
    assert f"skipped bundled version: {bundled / 'finance_review.json'}" in out
    assert "espansr starters --adopt finance_review.json" in out
    assert "Capability catalog drift" not in out and "Review v2" not in out
    published = read_publication(live)
    assert published["publication"] == "qualified"
    assert {e["path"]: e["installed"]["status"] for e in published["entries"]} == {
        "finance_review.json": "preserved",
        "regular.json": "equal",
    }


def test_starters_reports_the_skipped_change_and_adopts_it_when_asked(release, capsys):
    live, bundled, _, mine = release
    policy = live.parent / "preserved-starters.json"
    with (
        patch("espansr.__main__.get_templates_dir", return_value=live),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled),
    ):
        assert cmd_sync_bundled(_starters(apply=True)) == 0  # the release itself
        assert cmd_sync_bundled(_starters()) == 0  # a skipped preserved update is not drift
        out = capsys.readouterr().out
        assert out.count("espansr starters --adopt finance_review.json") == 2
        assert (live / "finance_review.json").read_bytes() == mine

        assert cmd_sync_bundled(_starters(check=True, adopt=["finance_review.json"])) == 2
        assert cmd_sync_bundled(_starters(adopt=["regular.json"])) == 2
        assert "Cannot adopt regular.json" in capsys.readouterr().out
        assert cmd_sync_bundled(_starters(adopt=["finance_review.json"], dry_run=True)) == 0
        assert (live / "finance_review.json").read_bytes() == mine

        assert cmd_sync_bundled(_starters(adopt=["finance_review.json"])) == 0
        out = capsys.readouterr().out
        assert "Adopted the bundled finance_review.json" in out
        assert "Run espansr publish to update Espanso with it." in out
        assert (live / "finance_review.json").read_bytes() == (
            bundled / "finance_review.json"
        ).read_bytes()
        backups = list((live / "_versions" / "finance_review").glob("preserved-before-*"))
        assert [backup.read_bytes() for backup in backups] == [mine]
        assert policy.read_text(encoding="utf-8") == '["finance_review.json"]'
        assert read_publication(live)["publication"] == "qualified"

        assert cmd_sync_bundled(_starters()) == 0
        assert "--adopt" not in capsys.readouterr().out
        assert cmd_sync_bundled(_starters(adopt=["finance_review.json"])) == 0
        out = capsys.readouterr().out
        assert "finance_review.json already matches the bundled version" in out
        assert "Adopted" not in out
        assert len(list((live / "_versions" / "finance_review").glob("preserved-before-*"))) == 1


def test_starters_help_lists_adopt(capsys):
    with patch("sys.argv", ["espansr", "starters", "--help"]), pytest.raises(SystemExit):
        main()
    assert "--adopt FILE" in capsys.readouterr().out


def test_setup_after_a_release_keeps_a_preserved_starter_and_reports_it(release, capsys):
    """install.ps1 / install.sh run setup: the managed update path of every release."""
    live, bundled, _, mine = release
    espanso_dir = live.parent / "espanso"
    espanso_dir.mkdir()
    with (
        patch("espansr.__main__.get_config_dir", return_value=live.parent),
        patch("espansr.__main__.get_templates_dir", return_value=live),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled),
        patch("espansr.__main__.get_espanso_config_dir", return_value=espanso_dir),
        patch("espansr.__main__.clean_stale_espanso_files"),
        patch("espansr.__main__.generate_launcher_file", return_value=True),
        patch("espansr.__main__.generate_commands_popup_file", return_value=True),
        patch("espansr.__main__.generate_sync_file", return_value=True),
        patch("espansr.integrations.espanso.sync_to_espanso", return_value=True) as sync,
    ):
        assert cmd_setup(None) == 0

    sync.assert_called_once_with(update_bundled=False, bundled_dir=bundled)  # projected
    assert (live / "finance_review.json").read_bytes() == mine
    assert (live / "regular.json").read_bytes() == (bundled / "regular.json").read_bytes()
    out = capsys.readouterr().out
    assert "Kept 1 preserved starter(s) as they are" in out
    assert "espansr starters --adopt finance_review.json" in out
    assert read_publication(live)["publication"] == "qualified"
