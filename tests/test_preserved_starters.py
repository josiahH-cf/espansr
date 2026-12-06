"""Selected starter overrides keep their local identity through reconciliation."""

import json
from pathlib import Path

import pytest

from espansr.__main__ import cmd_setup
from espansr.core.templates import sync_bundled_templates_to_live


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
