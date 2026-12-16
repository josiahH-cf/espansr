"""Public parser compatibility and the explicit reinstall entry point."""

from unittest.mock import patch

import espansr.__main__ as cli


def _args(**kw):
    return type("A", (), kw)()


def test_sync_parses_no_push():
    parser = cli._build_parser()
    assert parser.parse_args(["sync"]).no_push is False
    assert parser.parse_args(["sync", "--no-push"]).no_push is True


def test_configure_remote_desktop_parses_revert():
    parser = cli._build_parser()
    args = parser.parse_args(["configure-remote-desktop", "--revert"])
    assert args.command == "configure-remote-desktop"
    assert args.revert is True


# ─── run_installer refactor ──────────────────────────────────────────────────


def test_cmd_refresh_delegates_to_run_installer(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    with (
        patch.object(cli, "_resolve_install_target", return_value=(repo, "install.sh", "linux")),
        patch.object(cli, "run_installer", return_value=0) as installer,
    ):
        rc = cli.cmd_refresh(_args())
    assert rc == 0
    installer.assert_called_once_with(repo, "install.sh", "linux")


# ─── configure-remote-desktop command ────────────────────────────────────────


def test_cmd_configure_remote_desktop_applies():
    with patch("espansr.integrations.espanso.apply_remote_desktop_config", return_value=True) as ap:
        rc = cli.cmd_configure_remote_desktop(_args(revert=False))
    assert rc == 0
    ap.assert_called_once_with(revert=False)


def test_cmd_configure_remote_desktop_revert_passes_flag():
    with patch("espansr.integrations.espanso.apply_remote_desktop_config", return_value=True) as ap:
        rc = cli.cmd_configure_remote_desktop(_args(revert=True))
    assert rc == 0
    ap.assert_called_once_with(revert=True)


def test_cmd_configure_remote_desktop_reports_failure():
    with patch("espansr.integrations.espanso.apply_remote_desktop_config", return_value=False):
        rc = cli.cmd_configure_remote_desktop(_args(revert=False))
    assert rc == 1
