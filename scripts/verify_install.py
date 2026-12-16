"""Native CI canary: fresh install, pull-only Git Sync, refresh and copy.

Run on disposable GitHub Linux/macOS/Windows runners. All app data and the
repository are temporary; Espanso installation, services, and typing into
desktop applications are outside this canary. The installed Qt clipboard is
exercised with its offscreen backend. No production remote is contacted.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]


def run(argv: list[str], *, cwd: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=300
    )
    if result.returncode:
        raise RuntimeError(f"{argv!r} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def probe(repo: Path) -> dict:
    """Executed by the newly installed interpreter, without pytest mocks."""
    import yaml
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    import espansr
    from espansr.core.command_catalog import build_command_catalog
    from espansr.core.command_groups import COMMAND_GROUPS, groups_for
    from espansr.core.config import get_config, get_templates_dir
    from espansr.core.install_meta import load_install_meta
    from espansr.core.templates import get_bundled_templates_dir
    from espansr.core.workflows import load_workflow_catalog
    from espansr.integrations.espanso import get_match_dir
    from espansr.ui.commands_popup import CommandsPopupDialog
    from espansr.ui.main_window import MainWindow

    assert Path(espansr.__file__).resolve().is_relative_to(repo), "Wrong installation imported"
    assert get_bundled_templates_dir().resolve() == repo / "templates"
    live = get_templates_dir()
    bundled = {
        p.name: json.loads(p.read_text(encoding="utf-8"))
        for p in (repo / "templates").glob("*.json")
    }
    for name, expected in bundled.items():
        assert json.loads((live / name).read_text(encoding="utf-8")) == expected, name
    assert {":clarify-features", ":rec", ":acc", ":litmus", ":unblock"} <= {
        t["trigger"] for t in bundled.values()
    }
    workflows = load_workflow_catalog()
    assert not workflows.errors, workflows.errors
    assert {"session-continuity", "fresh-model-verification"} <= {w.id for w in workflows.workflows}
    entries = build_command_catalog(workflow_catalog=workflows)
    assert len({entry.trigger for entry in entries}) == len(entries)
    assert all(groups_for(entry) for entry in entries)
    assert len(COMMAND_GROUPS) == 9
    match_dir = get_match_dir()
    matches = yaml.safe_load((match_dir / "espansr.yml").read_text(encoding="utf-8"))["matches"]
    by_trigger = {m["trigger"]: m for m in matches}
    assert len(by_trigger) == len(matches)
    for expected in bundled.values():
        match = by_trigger[expected["trigger"]]
        if not expected.get("variables"):
            assert match["replace"] == expected["content"], expected["trigger"]
        else:
            assert match["vars"], expected["trigger"]
    for filename in ("espansr-launcher.yml", "espansr-commands.yml", "espansr-sync.yml"):
        assert (match_dir / filename).is_file(), filename
    sync_yaml = (match_dir / "espansr-sync.yml").read_text(encoding="utf-8")
    assert "--official" in sync_yaml and "-I" in sync_yaml
    meta = load_install_meta()
    assert Path(meta.repo_dir).resolve() == repo
    app = QApplication([])
    dialog = CommandsPopupDialog(entries=entries, workflow_catalog=workflows)
    copied = 0
    for entry in entries:
        if not entry.content:
            continue
        dialog._show_capability_command(entry.capability_id)
        app.processEvents()
        assert dialog._selected_entry.trigger == entry.trigger
        dialog._detail_widget._copy_trigger_btn.click()
        assert app.clipboard().text() == entry.trigger
        dialog._detail_widget._copy_prompt_btn.click()
        assert app.clipboard().text() == entry.content, entry.trigger
        copied += 1
    # A user can navigate the guides and Processes repeatedly and continue
    # copying normally. Nothing is executed by either reference surface.
    for _ in range(2):
        dialog._view_combo.setCurrentText("Processes")
        app.processEvents()
        dialog._view_combo.setCurrentText("Browse")
        app.processEvents()
    dialog._show_capability_command("use_recommendation")
    dialog._detail_widget._copy_prompt_btn.click()
    assert app.clipboard().text() == bundled["use_recommendation.json"]["content"]
    assert app.clipboard().text().endswith(" ")
    assert dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint == (
        Qt.WindowType.WindowStaysOnTopHint if get_config().discovery.stay_on_top else 0
    )
    assert dialog.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint
    dialog.show()
    dialog.showNormal()
    dialog.resize(1280, 1100)
    app.processEvents()
    dialog._body.setSizes([420, 760])
    dialog._reference_splitter.setSizes([500, 350])
    app.processEvents()
    assert dialog._groups.width() > 300
    assert dialog._scratchpad.height() > 110
    dialog._scratchpad.setPlainText("ephemeral installer canary")
    dialog.showMaximized()
    app.processEvents()
    assert dialog.isMaximized()
    original_pin = dialog._pin_check.isChecked()
    dialog._pin_check.setChecked(not original_pin)
    app.processEvents()
    assert dialog.isMaximized() and dialog.isVisible()
    dialog._pin_check.setChecked(original_pin)
    app.processEvents()
    dialog.reject()
    reopened = CommandsPopupDialog(entries=entries, workflow_catalog=workflows)
    reopened.show()
    app.processEvents()
    assert reopened.isMaximized()
    assert reopened._scratchpad.toPlainText() == ""
    assert get_config().discovery.panel_sizes.get("sidebar")
    reopened.close()
    reopened.deleteLater()

    editor = MainWindow()
    editor.show()
    editor._editor.set_previews_visible(True)
    editor._browser.select_template_by_name(bundled["clarify_features.json"]["name"])
    editor.showMaximized()
    app.processEvents()
    assert editor.isMaximized()
    assert editor._editor._content_edit.toPlainText() == bundled["clarify_features.json"]["content"]
    editor.showNormal()
    app.processEvents()
    assert not editor.isMaximized()
    editor.close()
    editor.deleteLater()
    dialog.deleteLater()
    return {
        "bundled_templates": len(bundled),
        "copied_prompts": copied,
        "groups": len(COMMAND_GROUPS),
        "workflows": len(workflows.workflows),
        "desktop_windows": 2,
        "config_dir": str(live.parent),
    }


def probe_preserved_reinstall(repo: Path) -> dict:
    """Read the resulting native-Windows install via its own interpreter."""
    import yaml

    import espansr
    from espansr.core.command_catalog import build_command_catalog
    from espansr.core.config import get_templates_dir
    from espansr.core.install_meta import load_install_meta
    from espansr.integrations.espanso import get_match_dir

    assert Path(espansr.__file__).resolve().is_relative_to(repo)
    assert Path(load_install_meta().repo_dir).resolve() == repo
    live = get_templates_dir()
    matches = yaml.safe_load((get_match_dir() / "espansr.yml").read_text(encoding="utf-8"))[
        "matches"
    ]
    entries = build_command_catalog()
    return {
        name: {
            "expansions": [m["replace"] for m in matches if m.get("trigger") == data["trigger"]],
            "discovery": [
                [e.content, e.local_only] for e in entries if e.trigger == data["trigger"]
            ],
        }
        for name in (
            "litmus.json",
            "unblock.json",
            "clarify_features.json",
            "user-note.json",
            "native_reinstall_canary.json",
        )
        for data in [json.loads((live / name).read_text(encoding="utf-8"))]
    }


def verify_windows_preserved_reinstall(
    task: Path, repo: Path, live: Path, env: dict[str, str]
) -> None:
    """Reinstall twice from a clean checkout other than the recorded one."""
    selected = ("litmus.json", "unblock.json")
    for number, name in enumerate(selected, 1):
        data = json.loads((live / name).read_text(encoding="utf-8"))
        data["content"] = f"Synthetic retained starter {number}.\nTrailing space stays. "
        (live / name).write_bytes(json.dumps(data, indent=2).encode() + b"\r\n")
    (live.parent / "preserved-starters.json").write_text(
        json.dumps(list(selected)), encoding="utf-8"
    )
    preserved = {name: (live / name).read_bytes() for name in (*selected, "user-note.json")}

    untouched = "clarify_features.json"
    starter = repo / "templates" / untouched
    assert json.loads((live / untouched).read_bytes()) == json.loads(starter.read_bytes())
    data = json.loads(starter.read_bytes())
    data["content"] += "Synthetic release update."
    starter.write_text(json.dumps(data, indent=2), encoding="utf-8")
    new_template = {
        "name": "Reinstall canary",
        "trigger": ":native-reinstall-canary",
        "content": "Synthetic new release trigger.",
    }
    (repo / "templates" / "native_reinstall_canary.json").write_text(
        json.dumps(new_template, indent=2), encoding="utf-8"
    )
    run(["git", "add", "templates"], cwd=repo, env=env)
    run(["git", "commit", "-m", "synthetic starter update"], cwd=repo, env=env)
    revision = run(["git", "rev-parse", "HEAD"], cwd=repo, env=env).strip()
    assert run(["git", "status", "--porcelain"], cwd=repo, env=env) == ""

    refresh = [sys.executable, "-m", "espansr", "refresh", "--from-checkout", revision]
    interpreter = repo / ".venv" / "Scripts" / "python.exe"
    probe_command = [
        str(interpreter),
        str(Path(__file__).resolve()),
        "--probe-preservation",
        str(repo),
    ]
    initial = None
    for _ in range(2):
        run(refresh, cwd=repo, env=env)
        assert {name: (live / name).read_bytes() for name in preserved} == preserved
        assert json.loads((live / untouched).read_bytes()) == data
        assert json.loads((live / "native_reinstall_canary.json").read_bytes()) == new_template
        actual = json.loads(run(probe_command, cwd=task, env=env))
        for name, state in actual.items():
            expected = json.loads((live / name).read_bytes())["content"]
            assert state == {"expansions": [expected], "discovery": [[expected, False]]}, name
        if initial is not None:
            assert actual == initial
        initial = actual
    print(
        "Explicit Windows reinstall: both selected starters and the user note preserved, "
        "ordinary starter updated, new trigger discoverable once, second reinstall stable."
    )


def verify(task: Path) -> None:
    repo = task / "checkout with spaces"
    repo.mkdir()
    for name in ("espansr", "templates"):
        shutil.copytree(SOURCE / name, repo / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "README.md", "LICENSE", "install.sh", "install.ps1"):
        shutil.copy2(SOURCE / name, repo / name)
    (repo / ".gitignore").write_text(".venv/\n*.egg-info/\n__pycache__/\n", encoding="utf-8")
    user_dir = task / "user with spaces"
    user_dir.mkdir()
    env = {
        **os.environ,
        "HOME": str(user_dir),
        "USERPROFILE": str(user_dir),
        "APPDATA": str(task / "appdata"),
        "LOCALAPPDATA": str(task / "localappdata"),
        "XDG_CONFIG_HOME": str(task / "xdg-config"),
        "QT_QPA_PLATFORM": "offscreen",
        "ESPANSR_NO_ESPANSO": "1",
        "ESPANSR_XWAYLAND_APPS": "no",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "0",
        "GIT_CONFIG_GLOBAL": str(task / "gitconfig"),
    }
    env.pop("PYTHONPATH", None)
    config_root = (
        task / "appdata" / "espansr"
        if os.name == "nt"
        else (
            user_dir / "Library" / "Application Support" / "espansr"
            if sys.platform == "darwin"
            else task / "xdg-config" / "espansr"
        )
    )
    config_root.mkdir(parents=True)
    espanso_dir = task / "espanso-fixture"
    (espanso_dir / "config").mkdir(parents=True)
    (espanso_dir / "config" / "default.yml").write_text("show_icon: false\n", encoding="utf-8")
    config_file = config_root / "config.json"
    config_file.write_text(
        json.dumps({"espanso": {"config_path": str(espanso_dir)}}), encoding="utf-8"
    )
    remote = task / "remote.git"
    local_path = remote.as_posix().replace("%", "%%").replace(" ", "% ")
    push_url = f"ext::git %s {local_path}"
    read_url = f"ext::git upload-pack {local_path}"
    sync_source = repo / "espansr" / "core" / "shared_sync.py"
    text = sync_source.read_text(encoding="utf-8")
    production = '("https", "https://github.com/josiahH-cf/espansr.git")'
    assert text.count(production) == 1
    sync_source.write_text(text.replace(production, repr(("ext", read_url))), encoding="utf-8")
    run(["git", "init", "--bare", "-b", "main", str(remote)], cwd=task, env=env)
    run(["git", "init", "-b", "main"], cwd=repo, env=env)
    for key, value in (("user.name", "Install Canary"), ("user.email", "canary@example.invalid")):
        run(["git", "config", key, value], cwd=repo, env=env)
    run(["git", "add", "."], cwd=repo, env=env)
    run(["git", "commit", "-m", "canary baseline"], cwd=repo, env=env)
    run(["git", "remote", "add", "origin", str(remote)], cwd=repo, env=env)

    def push(source: Path) -> None:
        run(
            ["git", "-c", "protocol.ext.allow=always", "push", push_url, "HEAD:refs/heads/main"],
            cwd=source,
            env=env,
        )

    push(repo)
    installer = (
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo / "install.ps1"),
            "-LocalOnly",
        ]
        if os.name == "nt"
        else ["bash", str(repo / "install.sh"), "--no-espanso", "--no-xwayland-apps"]
    )
    run(installer, cwd=repo, env=env)
    python = repo / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    probe_command = [str(python), str(Path(__file__).resolve()), "--probe", str(repo)]
    initial = json.loads(run(probe_command, cwd=task, env=env))
    print(
        f"Fresh install: {initial['bundled_templates']} templates; "
        "copy, discovery, and desktop window checks passed."
    )
    live = config_root / "templates"
    custom = {
        "name": "User note",
        "trigger": ":user-canary",
        "content": "Résumé 👋\nKeep this note. ",
    }
    (live / "user-note.json").write_text(json.dumps(custom), encoding="utf-8")
    edited = live / "litmus.json"
    template = json.loads(edited.read_bytes())
    template["content"] = "Synthetic local edit. "
    edited.write_bytes(json.dumps(template, indent=2).encode() + b"\r\n")
    kept = edited.read_bytes()
    config = json.loads(config_file.read_text(encoding="utf-8"))
    config["discovery"]["stay_on_top"] = False
    config["discovery"]["favorite_triggers"] = [":rec"]
    config_file.write_text(json.dumps(config), encoding="utf-8")
    command = repo / ".venv" / ("Scripts/espansr.exe" if os.name == "nt" else "bin/espansr")
    run([str(command), "configure-remote-desktop"], cwd=repo, env=env)
    clipboard_file = espanso_dir / "config" / "default.yml"
    clipboard_file.write_text(
        clipboard_file.read_text(encoding="utf-8").replace("key_delay: 30", "key_delay: 65"),
        encoding="utf-8",
    )
    host_settings = clipboard_file.read_bytes()
    # Publish an explicitly selected update from a separate maintainer checkout.
    peer = task / "peer"
    run(
        ["git", "-c", "protocol.ext.allow=always", "clone", "-b", "main", read_url, str(peer)],
        cwd=task,
        env=env,
    )
    for key, value in (("user.name", "Install Canary"), ("user.email", "canary@example.invalid")):
        run(["git", "config", key, value], cwd=peer, env=env)
    unchanged = peer / "templates" / "clarify_features.json"
    data = json.loads(unchanged.read_bytes())
    data["content"] += " Synthetic shared update."
    unchanged.write_text(json.dumps(data, indent=2), encoding="utf-8")
    update = peer / "templates" / "litmus.json"
    new_litmus = json.loads(update.read_bytes())
    new_litmus["content"] += " Synthetic update to a locally edited starter."
    update.write_text(json.dumps(new_litmus, indent=2), encoding="utf-8")
    added = {
        "name": "Shared pull canary",
        "trigger": ":shared-pull-canary",
        "content": "A synthetic shared addition.",
    }
    (peer / "templates" / "shared_pull_canary.json").write_text(json.dumps(added), encoding="utf-8")
    run(["git", "add", "--", "templates"], cwd=peer, env=env)
    run(["git", "commit", "-m", "incoming shared starter update"], cwd=peer, env=env)
    push(peer)
    remote_head = run(["git", "rev-parse", "main"], cwd=remote, env=env)
    with (repo / "README.md").open("a", encoding="utf-8") as handle:
        handle.write("\nLocal sync canary.\n")
    git_state = {
        "head": run(["git", "rev-parse", "HEAD"], cwd=repo, env=env),
        "status": run(["git", "status", "--porcelain"], cwd=repo, env=env),
        "index": (repo / ".git" / "index").read_bytes(),
    }
    output = run([str(command), "sync"], cwd=repo, env=env)
    assert "Skipped litmus.json" in output and remote_head.strip() in output
    assert "Development checkout skipped" in output
    assert run(["git", "rev-parse", "main"], cwd=remote, env=env) == remote_head
    assert run(["git", "rev-parse", "HEAD"], cwd=repo, env=env) == git_state["head"]
    assert run(["git", "status", "--porcelain"], cwd=repo, env=env) == git_state["status"]
    assert (repo / ".git" / "index").read_bytes() == git_state["index"]
    assert clipboard_file.read_bytes() == host_settings, "Sync changed remote clipboard tuning"
    assert edited.read_bytes() == kept
    assert json.loads((live / "user-note.json").read_text(encoding="utf-8")) == custom
    assert json.loads((live / unchanged.name).read_bytes()) == data
    assert json.loads((live / "shared_pull_canary.json").read_bytes()) == added
    import yaml

    output_file = espanso_dir / "match" / "espansr.yml"
    first_yaml = output_file.read_bytes()
    matches = yaml.safe_load(first_yaml)["matches"]
    assert len({m["trigger"] for m in matches}) == len(matches)
    for expected in (template, custom, added):
        replacements = [m["replace"] for m in matches if m["trigger"] == expected["trigger"]]
        assert replacements == [expected["content"]]
    # Replay the same isolated invocation used by the generated :sync command.
    run([str(python), "-I", "-m", "espansr", "sync", "--official"], cwd=task, env=env)
    assert output_file.read_bytes() == first_yaml
    config = json.loads(config_file.read_text(encoding="utf-8"))
    assert config["discovery"]["stay_on_top"] is False
    assert config["discovery"]["favorite_triggers"] == [":rec"]
    run([str(command), "configure-remote-desktop", "--local"], cwd=repo, env=env)
    clipboard_file.write_text(
        clipboard_file.read_text(encoding="utf-8").replace(
            "restore_clipboard_delay: 1500", "restore_clipboard_delay: 3500"
        ),
        encoding="utf-8",
    )
    workstation_settings = clipboard_file.read_bytes()
    run([str(command), "refresh"], cwd=repo, env=env)
    assert clipboard_file.read_bytes() == workstation_settings, "Refresh changed clipboard tuning"
    print(
        "Sync/refresh: pulled shared starters; dirty checkout, local note, edited starter, "
        "preferences, and both clipboard modes preserved."
    )

    if os.name == "nt":
        verify_windows_preserved_reinstall(task, peer, live, env)


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        print(json.dumps(probe(Path(sys.argv[2]).resolve())))
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--probe-preservation":
        print(json.dumps(probe_preserved_reinstall(Path(sys.argv[2]).resolve())))
        return
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Run this installer canary on disposable GitHub Actions runners only.")
    # install.ps1 intentionally persists its command shim to HKCU. Restore the
    # runner's previous value before the temporary installation is removed.
    registry = None
    original_path = None
    if os.name == "nt":
        import winreg

        registry = winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_ALL_ACCESS)
        try:
            original_path = winreg.QueryValueEx(registry, "Path")
        except FileNotFoundError:
            pass
    temporary = tempfile.TemporaryDirectory(prefix="espansr-install-")
    try:
        verify(Path(temporary.name).resolve())
    finally:
        if registry is not None:
            if original_path is None:
                try:
                    winreg.DeleteValue(registry, "Path")
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(registry, "Path", 0, original_path[1], original_path[0])
            winreg.CloseKey(registry)
        # Windows console launchers can retain a directory handle briefly
        # after the installer exits. Retry cleanup, but never hide a leak.
        for attempt in range(10):
            try:
                temporary.cleanup()
                break
            except PermissionError:
                if os.name != "nt" or attempt == 9:
                    raise
                time.sleep(0.5)
    assert not Path(temporary.name).exists(), "Canary data was not cleaned up"
    print("Temporary installation and local remote removed.")


if __name__ == "__main__":
    main()
