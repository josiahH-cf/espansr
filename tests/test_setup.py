"""Tests for espansr setup command.

Covers: cmd_setup() — bundled template copy, no-overwrite, Espanso
detection fallback, initial sync, and post-setup listing.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _no_real_shim_mutation(monkeypatch):
    """Prevent cmd_setup tests from mutating the user's real ~/.local/bin.

    cmd_setup now calls ensure_command_shim(); tests should not write to a
    real path on the developer's machine. Individual tests that exercise
    shim behavior patch it explicitly.
    """
    from espansr.core.platform import ShimResult

    monkeypatch.setattr(
        "espansr.core.platform.ensure_command_shim",
        lambda *a, **kw: ShimResult(
            path=Path("/tmp/fake-shim/espansr"),
            target=Path("/tmp/fake-target"),
            status="unchanged",
            message="patched in test",
        ),
    )
    monkeypatch.setattr(
        "espansr.core.platform.is_user_bin_on_path",
        lambda *a, **kw: True,
    )


def _make_bundled_dir(tmp_path: Path) -> Path:
    """Create a fake bundled templates directory with espansr_help.json."""
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    (bundled / "espansr_help.json").write_text(
        json.dumps(
            {
                "name": "Espansr Quick Help",
                "description": "Quick reference for espansr CLI commands.",
                "trigger": ":espansr",
                "content": "espansr commands: list, publish, status",
            }
        )
    )
    return bundled


# ─── cmd_setup — template copying ────────────────────────────────────────────


def test_setup_copies_bundled_template(tmp_path):
    """cmd_setup copies the bundled template into an empty templates dir."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    assert result == 0
    assert (templates_dir / "espansr_help.json").exists()
    data = json.loads((templates_dir / "espansr_help.json").read_text())
    assert data["name"] == "Espansr Quick Help"


def test_setup_does_not_overwrite_existing(tmp_path):
    """cmd_setup skips bundled templates whose filename already exists."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    templates_dir.mkdir(parents=True)
    bundled_dir = _make_bundled_dir(tmp_path)

    # Pre-create the target file with different content
    existing = templates_dir / "espansr_help.json"
    existing.write_text(json.dumps({"name": "User Customized"}))

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    assert result == 0
    # Content must be preserved — NOT overwritten
    data = json.loads(existing.read_text())
    assert data["name"] == "User Customized"


def test_setup_succeeds_without_espanso(tmp_path):
    """cmd_setup succeeds even when Espanso config is not found."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    assert result == 0


def test_setup_wsl2_missing_espanso_prints_actionable_remediation(tmp_path, capsys):
    """cmd_setup on WSL2 prints explicit dependency note and next-step commands."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
        patch("espansr.__main__.get_platform", return_value="wsl2"),
    ):
        result = cmd_setup(None)

    output = capsys.readouterr().out
    assert result == 0
    assert "does not install Espanso automatically" in output
    assert "winget install --id Espanso.Espanso -e" in output
    assert "espanso start" in output
    assert "espansr doctor" in output


def test_setup_then_list_shows_template(tmp_path):
    """After cmd_setup, the template manager finds the copied template."""
    from espansr.__main__ import cmd_setup
    from espansr.core.templates import TemplateManager

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        cmd_setup(None)

    mgr = TemplateManager(templates_dir=templates_dir)
    triggered = list(mgr.iter_with_triggers())
    assert len(triggered) >= 1
    names = [t.name for t in triggered]
    assert "Espansr Quick Help" in names


def test_setup_fails_when_bundled_dir_missing(tmp_path, capsys):
    """cmd_setup fails clearly when bundled starter templates are unavailable."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    nonexistent = tmp_path / "does_not_exist"

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=nonexistent),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    output = capsys.readouterr().out
    assert result == 1
    assert "Bundled templates: not found" in output
    assert "starter templates could not be located" in output


def test_setup_fails_when_bundled_dir_empty(tmp_path, capsys):
    """cmd_setup fails clearly when the bundled directory has no JSON templates."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = tmp_path / "bundled"
    bundled_dir.mkdir()

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    output = capsys.readouterr().out
    assert result == 1
    assert "no JSON templates found" in output
    assert "starter templates could not be located" in output


def test_setup_bootstraps_real_bundled_templates(tmp_path):
    """cmd_setup seeds live templates from the repository bundled starter set."""
    from espansr.__main__ import cmd_setup
    from espansr.core.templates import TemplateManager

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    assert result == 0
    assert (templates_dir / "espansr_help.json").exists()
    assert (templates_dir / "verify.json").exists()
    triggers = {
        template.trigger for template in TemplateManager(templates_dir).iter_with_triggers()
    }
    assert ":espansr" in triggers
    assert ":verify" in triggers


@pytest.mark.parametrize("force_wsl2", [False, True], ids=["host", "wsl2"])
def test_setup_with_espanso_config(tmp_path, monkeypatch, force_wsl2):
    """cmd_setup calls cleanup, launcher, and sync when Espanso config is found."""
    from espansr.__main__ import cmd_setup

    # Exercise WSL's reload result on CI hosts that never identify as WSL.
    if force_wsl2:
        monkeypatch.setattr("espansr.integrations.espanso.is_wsl2", lambda: True)

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)
    espanso_dir = tmp_path / "espanso"
    espanso_dir.mkdir()

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch(
            "espansr.__main__.get_espanso_config_dir",
            return_value=espanso_dir,
        ),
        patch("espansr.__main__.clean_stale_espanso_files") as mock_clean,
        patch("espansr.__main__.generate_launcher_file", return_value=True) as mock_launcher,
        patch("espansr.__main__.generate_commands_popup_file", return_value=True) as mock_popup,
        patch("espansr.__main__.generate_sync_file", return_value=True) as mock_sync_file,
    ):
        result = cmd_setup(None)

    assert result == 0
    mock_clean.assert_called_once()
    mock_launcher.assert_called_once()
    mock_popup.assert_called_once()
    mock_sync_file.assert_called_once()
    assert (espanso_dir / "match" / "espansr.yml").is_file()


def test_setup_warns_when_initial_sync_fails(tmp_path, capsys):
    """cmd_setup prints a follow-up hint and fails (exit 1) if the initial sync fails."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)
    espanso_dir = tmp_path / "espanso"
    espanso_dir.mkdir()

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch(
            "espansr.__main__.get_espanso_config_dir",
            return_value=espanso_dir,
        ),
        patch("espansr.__main__.clean_stale_espanso_files"),
        patch("espansr.__main__.generate_launcher_file", return_value=True),
        patch("espansr.__main__.generate_commands_popup_file", return_value=True),
        patch("espansr.__main__.generate_sync_file", return_value=True),
        patch("espansr.integrations.espanso.reload_managed_matches", side_effect=[False, True]),
    ):
        result = cmd_setup(None)

    output = capsys.readouterr().out
    assert result == 1
    assert "Espanso could not reload" in output
    assert not (espanso_dir / "match" / "espansr.yml").exists()


def test_setup_generates_commands_popup_when_espanso_found(tmp_path):
    """cmd_setup generates the commands popup file when Espanso is detected."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)
    espanso_dir = tmp_path / "espanso"
    espanso_dir.mkdir()

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch(
            "espansr.__main__.get_espanso_config_dir",
            return_value=espanso_dir,
        ),
        patch("espansr.__main__.clean_stale_espanso_files"),
        patch("espansr.__main__.generate_launcher_file", return_value=True),
        patch("espansr.__main__.generate_commands_popup_file", return_value=True) as mock_popup,
        patch("espansr.__main__.generate_sync_file", return_value=True),
        patch("espansr.integrations.espanso.sync_to_espanso", return_value=True),
    ):
        result = cmd_setup(None)

    assert result == 0
    mock_popup.assert_called_once()


def test_setup_prints_summary(tmp_path, capsys):
    """cmd_setup prints a summary of actions taken."""
    from espansr.__main__ import cmd_setup

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        cmd_setup(None)

    output = capsys.readouterr().out
    assert "Templates:" in output
    assert "Espanso config:" in output
    assert "Launcher:" in output


def test_setup_retires_zombie_bundled_templates(tmp_path):
    """Bundled sync retires old template files superseded by a renamed replacement.

    Regression for: install.ps1 re-run left feature_init.json etc. in the live
    dir because cmd_setup called sync_to_espanso() without update_bundled=True.
    This test exercises sync_bundled_templates_to_live() directly with the same
    pattern (canonical file present, zombie old file present).
    """
    import json

    from espansr.core.templates import (
        _RENAMED_BUNDLED_TEMPLATE_FILES,
        sync_bundled_templates_to_live,
    )

    # Pick the old filename for the project-init split command.
    old_name = _RENAMED_BUNDLED_TEMPLATE_FILES["project_init_llm.json"][0]

    live_dir = tmp_path / "live"
    live_dir.mkdir()
    bundled_dir = tmp_path / "bundled"
    bundled_dir.mkdir()

    project_init = {
        "name": "Project Init LLM",
        "trigger": ":project-init-llm",
        "content": "project init content",
    }
    (bundled_dir / "project_init_llm.json").write_text(json.dumps(project_init))
    (live_dir / "project_init_llm.json").write_text(json.dumps(project_init))

    # Zombie old file — should be retired once sync runs
    zombie = live_dir / old_name
    zombie.write_text(json.dumps({"name": "Old", "trigger": ":old", "content": "old"}))

    report, result = sync_bundled_templates_to_live(
        templates_dir=live_dir,
        bundled_dir=bundled_dir,
    )

    assert not zombie.exists(), f"{old_name} should have been retired by sync"
    assert (live_dir / "project_init_llm.json").exists(), "new split template should be kept"
    assert result.retired >= 1


# ─── cmd_status — platform-specific guidance ─────────────────────────────────


def test_status_wsl2_guidance(capsys):
    """cmd_status shows WSL2-specific guidance when Espanso config is missing."""
    from espansr.__main__ import cmd_status

    with (
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
        patch("espansr.__main__.get_platform", return_value="wsl2"),
        patch("shutil.which", return_value=None),
    ):
        cmd_status(None)

    output = capsys.readouterr().out
    assert "on Windows" in output
    assert "PowerShell" in output
    assert "https://espanso.org" in output


def test_status_linux_guidance(capsys):
    """cmd_status shows generic guidance on Linux when Espanso config is missing."""
    from espansr.__main__ import cmd_status

    with (
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
        patch("espansr.__main__.get_platform", return_value="linux"),
        patch("shutil.which", return_value=None),
    ):
        cmd_status(None)

    output = capsys.readouterr().out
    assert "https://espanso.org" in output
    assert "on Windows" not in output


def test_status_macos_guidance(capsys):
    """cmd_status shows generic guidance on macOS when Espanso config is missing."""
    from espansr.__main__ import cmd_status

    with (
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
        patch("espansr.__main__.get_platform", return_value="macos"),
        patch("shutil.which", return_value=None),
    ):
        cmd_status(None)

    output = capsys.readouterr().out
    assert "https://espanso.org" in output
    assert "on Windows" not in output


# ─── cmd_setup — command shim wiring ────────────────────────────────────────


def test_setup_invokes_command_shim_and_prints_status(tmp_path, capsys, monkeypatch):
    """cmd_setup calls ensure_command_shim() and prints a 'Command shim:' line."""
    from espansr.__main__ import cmd_setup
    from espansr.core.platform import ShimResult

    calls = []

    def fake_shim(*args, **kwargs):
        calls.append(kwargs)
        return ShimResult(
            path=tmp_path / "bin" / "espansr",
            target=tmp_path / "venv" / "bin" / "espansr",
            status="created",
            message=f"symlink {tmp_path}/bin/espansr -> {tmp_path}/venv/bin/espansr",
        )

    monkeypatch.setattr("espansr.core.platform.ensure_command_shim", fake_shim)
    monkeypatch.setattr("espansr.core.platform.is_user_bin_on_path", lambda *a, **k: True)

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        result = cmd_setup(None)

    output = capsys.readouterr().out
    assert result == 0
    assert calls, "ensure_command_shim should have been invoked"
    assert "Command shim:" in output
    assert "created" in output


def test_setup_force_shim_flag_propagates(tmp_path, monkeypatch):
    """--force-shim is plumbed into ensure_command_shim(force=True)."""
    import argparse

    from espansr.__main__ import cmd_setup
    from espansr.core.platform import ShimResult

    seen = {}

    def fake_shim(*args, **kwargs):
        seen.update(kwargs)
        return ShimResult(
            path=tmp_path / "bin" / "espansr",
            target=None,
            status="unchanged",
            message="ok",
        )

    monkeypatch.setattr("espansr.core.platform.ensure_command_shim", fake_shim)
    monkeypatch.setattr("espansr.core.platform.is_user_bin_on_path", lambda *a, **k: True)

    config_dir = tmp_path / "config" / "espansr"
    templates_dir = config_dir / "templates"
    bundled_dir = _make_bundled_dir(tmp_path)
    args = argparse.Namespace(strict=False, dry_run=False, verbose=False, force_shim=True)

    with (
        patch("espansr.__main__.get_config_dir", return_value=config_dir),
        patch("espansr.__main__.get_templates_dir", return_value=templates_dir),
        patch("espansr.__main__._get_bundled_dir", return_value=bundled_dir),
        patch("espansr.__main__.get_espanso_config_dir", return_value=None),
    ):
        cmd_setup(args)

    assert seen.get("force") is True


def test_setup_parser_registers_force_shim_flag():
    """argparse exposes --force-shim on the setup subcommand."""
    from espansr.__main__ import _build_parser

    parser = _build_parser()
    args = parser.parse_args(["setup", "--force-shim"])
    assert getattr(args, "force_shim", False) is True
