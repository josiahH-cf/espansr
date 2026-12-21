# espansr

[![CI](https://github.com/josiahH-cf/espansr/actions/workflows/ci.yml/badge.svg)](https://github.com/josiahH-cf/espansr/actions/workflows/ci.yml)

`espansr` is a local-first GUI and CLI manager for [Espanso](https://espanso.org/) text expansion templates. It stores editable templates as JSON, validates them, and publishes the Espanso YAML files it manages.

With Espanso running, type `:coms` and search for “edit my email” to find the `:revise` prompt. Next time, type `:revise` above your draft to expand it directly.

![Searching for “edit my email” in espansr, selecting :revise, and using Copy prompt to paste the full instructions above a draft email.](docs/assets/espansr-demo.gif)

This project installs from this repository with the OS-specific scripts below. A PyPI or pipx install path is not documented because this repository currently provides script-based source installs.

## Before You Install

You need:

- Python 3.11 or newer.
- Git, so you can get this repository.
- Espanso installed and started if you want text expansion triggers to work immediately.

`espansr` can install without Espanso, but triggers such as `:aopen`, `:coms`, `:sync`, and bundled template triggers only expand after Espanso is installed, started, and detected.

Windows PowerShell and WSL are separate environments. On a Windows host, use the Windows PowerShell installer unless you intentionally want a WSL-side `espansr` install.

## Get The Repo

```bash
git clone https://github.com/josiahH-cf/espansr.git
cd espansr
```

## Install

Run one command from the repository folder.

| Your environment | Command |
|------------------|---------|
| Windows PowerShell | `.\install.ps1` |
| Linux | `./install.sh` |
| macOS | `./install.sh` |
| Intentional WSL2 install | `./install.sh` |

Use PowerShell for the Windows command, not Command Prompt. If PowerShell blocks local scripts, run this in the same terminal first:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

The installer creates a local `.venv`, installs `espansr` in editable mode, runs `espansr setup`, copies bundled starter templates, validates them, records the install location for `espansr refresh`, and smoke-tests the CLI. When Espanso is already available, setup also generates the managed Espanso files for `:aopen`, `:coms`, `:sync`, and template expansion, and it creates a PATH-visible `espansr` command shim so the command works in non-interactive shells. On Windows that shim is an `espansr.cmd` launcher in `%LOCALAPPDATA%\espansr\bin`, which the installer places first on your user PATH; the virtual environment's `Scripts` folder is not added to PATH (a legacy entry from an older install is removed), so `python` and `pip` in new shells keep resolving to your own Python.

Installers check for Espanso **2.4.1+**, install it when missing, and upgrade older standard installations so local counters work. Supported versions skip the download. Windows uses Espanso's official per-user installer with a verified SHA-256 checksum and no WinGet dependency; Linux uses verified `.deb` or AppImage downloads, preserving an existing X11/Wayland Debian package; macOS uses Homebrew. Custom/system installations that cannot be safely updated get guidance, while espansr remains usable. Pass `-NoEspanso` on Windows, `--no-espanso` on Linux/macOS, or set `ESPANSR_NO_ESPANSO=1` to keep your runtime unchanged. On WSL2, Espanso runs on Windows; `espansr wsl-install-espanso` uses the same Windows upgrade helper.

Windows registers and starts Espanso before setup and runs `espansr configure-remote-desktop --auto` to tune it for the machine's role (`-RemoteDesktop` and `-LocalOnly` force host or workstation mode; see [What It Manages](#what-it-manages)). Linux/macOS start Espanso and seed its default config; on GNOME/Wayland the installer offers XWayland overrides for Chrome, VS Code, Obsidian, and gnome-terminal. Pass `--no-xwayland-apps` to skip those overrides. See [docs/VERIFY.md](docs/VERIFY.md) for side effects and the revert command.

## Fresh Reinstall Reset

Only use this when you intentionally want to remove the local espansr install and local espansr data before reinstalling. It does not uninstall Espanso itself.

From Windows PowerShell in the repository folder. For the cleanest reset, use a terminal that is not currently running the `.venv` virtual environment.

```powershell
# Optional: restore Espanso's own config first (removes the espansr-managed block).
espansr configure-remote-desktop --revert
$launcherDir = Join-Path -Path $env:LOCALAPPDATA -ChildPath "espansr\bin"
Remove-Item -Recurse -Force .\.venv -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$env:APPDATA\espansr" -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\espansr" -ErrorAction SilentlyContinue
Remove-Item -Force "$env:APPDATA\espanso\match\espansr.yml" -ErrorAction SilentlyContinue
Remove-Item -Force "$env:APPDATA\espanso\match\espansr-launcher.yml" -ErrorAction SilentlyContinue
Remove-Item -Force "$env:APPDATA\espanso\match\espansr-commands.yml" -ErrorAction SilentlyContinue
Remove-Item -Force "$env:APPDATA\espanso\match\espansr-sync.yml" -ErrorAction SilentlyContinue
$env:PATH = (($env:PATH -split ";") | Where-Object { $_ -and ($_ -ine $launcherDir) }) -join ";"
$userPath = (Get-Item HKCU:\Environment).GetValue("Path", "", "DoNotExpandEnvironmentNames")
if ($userPath) {
	$pathEntries = $userPath -split ";" | Where-Object { $_ -and ($_ -ine $launcherDir) }
	Set-ItemProperty -Path HKCU:\Environment -Name Path -Value ($pathEntries -join ";") -Type ExpandString
}
```

## First Use

```bash
espansr doctor
espansr gui
```

After Espanso is installed and running, type `:aopen` anywhere Espanso expands text to open the editor. Type `:coms` to open the command reference. Browse overlapping groups such as **Keep work moving**, **Carry context & hand off**, and **Check & improve work** to remember your options; compact rows explain when to choose each command. Select a row for its full description, preview, and copy actions. Group guides explain optional combinations such as Continue/Unblock/Context and a Context/Litmus handoff. Search, artifact filters, Favorites, Recent, and process diagrams remain available, and **Show all commands** clears every filter. The window remembers its size and **Stay on top** preference locally; **Refresh catalog** reloads commands while it stays open. See [docs/PROCESS.md](docs/PROCESS.md). Type `:sync` or click **Sync** to pull shared starters from official GitHub main. Local edits and shortcuts stay on this device. Older installs need a verified refresh before using Sync. See [Sync and migration](docs/CLI.md#espansr-sync).

Use `espansr publish` after template changes if you want to refresh Espanso output from the CLI. The GUI also publishes from the toolbar and saves edited templates into the same local template store.

Both `:coms` and `:aopen` are resizable desktop windows with native minimize and
maximize controls. Drag the highlighted dividers to resize the sidebar, command
list/detail, scratchpad, editor previews, and workflow areas. Window geometry,
maximization, and pane sizes are remembered locally when you close and reopen
them. The reference can stay open throughout the day; its scratchpad remains
ephemeral and starts empty when reopened.

Both windows include **Remote paste**. Turn it on for remote-desktop paste
compatibility, or leave it off on a machine you sit at. Either way espansr sets
Espanso to bring your copied text back after an expansion: 2 seconds later with
Remote paste on, 1.5 seconds with it off, meant to let large prompts finish
pasting first (an app that pastes later than that pastes your copied text
instead). Espanso restores text only; an image or file on the clipboard is
replaced. `espansr doctor` shows the setting saved on this machine, and
`espansr configure-remote-desktop --auto --restore-delay MS` tunes it (`0`
keeps the prompt on the clipboard). Sync and opening a window leave clipboard
settings alone. On Windows, the installer and
`espansr configure-remote-desktop --auto` upgrade untouched older defaults,
including the 0.7-second restore delay. They preserve settings you customized.
If restore is disabled, `espansr doctor` shows how to turn it on. A failed
restart means the new timing may not be active. RustDesk's own clipboard sharing must
also be enabled for copying between hosts.

Check **Local only** to keep a prompt on this machine. It still expands here
and appears in `:coms`. Espansr excludes it from legacy remote uploads,
maintainer delivery and the capability catalog. Import and version restore
keep the setting. Pull and starter updates protect the local copy.

**Sync** only downloads official starters. It never uploads your templates.
An unreadable installed template stops the update and keeps the previous
matches. A readable template with an ambiguous `local_only` flag stays private
while unrelated updates can proceed. The separate `espansr push` command stops
before staging if it cannot determine privacy. Run `espansr validate` to check
the flags before sharing.

Local-only prompts still appear in the local Espanso match file and pass
through the clipboard during expansion. The setting cannot recall copies
already shared or control other programs that read the template folder.
Those programs must apply the [privacy rules](docs/CAPABILITY_CATALOG.md#local-only-templates-for-consumers) themselves.
Copy trigger, Copy prompt, and packet copying retry briefly when another
application holds the Windows clipboard, without freezing the window. A newer
copy replaces an older pending request; a persistent lock produces a retry hint.

To reinstall `espansr` in place after pulling updates or if an install looks broken, run `espansr refresh`. It reruns the correct OS installer (`install.ps1` on Windows, `install.sh` on Linux/macOS/WSL2), prints `ok` with a short desktop notification when it finishes, and opens the install folder if the reinstall fails.

## Verify From Windows PowerShell

```powershell
espansr --version
espansr list
espansr status
espansr doctor
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m black --check .
```

## If Espanso Is Missing

If the installer or `espansr doctor` cannot find Espanso, `espansr` is still installed, but text expansion triggers will not be active yet.

Install and start Espanso from [espanso.org](https://espanso.org/), then run:

```bash
espansr setup
espansr doctor
```

For an intentional WSL2 install, install/start Windows-side Espanso from WSL with:

```bash
espansr wsl-install-espanso
espansr setup
espansr doctor
```

Run `setup` before `doctor`: `doctor` fails until `setup` has generated the launcher files.

If you meant to install on the Windows host instead, open Windows PowerShell in this repository and run `.\install.ps1`.

## What It Manages

`espansr` manages:

- Live template JSON files in your platform-specific `espansr` config directory.
- Bundled starter templates copied from this repository on setup.
- Managed Espanso files named `espansr.yml`, `espansr-launcher.yml`, `espansr-commands.yml`, and `espansr-sync.yml`.
- One espansr-managed block in Espanso's `config/default.yml`, written by `espansr configure-remote-desktop` (the Windows installer runs it) and removable with `--revert`; the first edit keeps a backup as `default.yml.espansr-orig`. Host mode sets `win32_exclude_orphan_events: false`, `backend: Clipboard`, `preserve_clipboard: true`, `restore_clipboard_delay: 2000`, `show_icon: false`, `show_notifications: false`, `key_delay: 30`, and `backspace_delay: 30`; workstation mode sets `win32_exclude_orphan_events: false`, `preserve_clipboard: true`, and `restore_clipboard_delay: 1500`. Everything outside the block is left byte for byte as you wrote it.
- Explicit legacy Git-backed template remotes through `espansr remote`, `pull`, and `push`.
- Optional workflow manifests describing how bundled prompts relate (`espansr workflows`), user-saved handoff packets in the config directory (`espansr packet`), and structural output-contract checks (`espansr check-output`).

It does not replace Espanso or delete unmanaged Espanso files. It manages its own
match files, the marked backend block, and enables native statistics on Espanso
2.4+. The process layer is optional: every trigger works directly, no workflow
tracks a current step, and nothing runs automatically.

Local expansion counts appear in `:coms` command details and the editor on
Espanso 2.4+. Setup enables native statistics; older Espanso versions show
unavailable. Copying a prompt does not count as an expansion. Totals and trigger
aliases are checkpointed in `usage.json` beside the local `config.json`, outside
template sync. See [verification](docs/VERIFY.md) for platform coverage.

## More Help

| Document | Purpose |
|----------|---------|
| [docs/CLI.md](docs/CLI.md) | Commands, flags, GUI launch notes, and WSL helper details |
| [docs/TEMPLATES.md](docs/TEMPLATES.md) | Template schema, starter templates, publish behavior, and lifecycle details |
| [docs/PROCESS.md](docs/PROCESS.md) | Capability graph, workflow manifests, handoff packets, and output contracts |
| [docs/CAPABILITY_CATALOG.md](docs/CAPABILITY_CATALOG.md) | Versioned definitions, publication drift, executor truth, and frozen selections |
| [docs/VERIFY.md](docs/VERIFY.md) | Practical post-install verification checklist |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Contributor setup, tests, linting, and formatting |
| [CHANGELOG.md](CHANGELOG.md) | Release notes |

License: [MIT](LICENSE)

## Cursor Or VS Code Install Prompt

```text
You are helping me install espansr from Cursor or VS Code with an open folder. Assume I want the full install unless I explicitly say otherwise.

Goal: get or use the espansr repository, run the correct OS-specific installer, verify the install, and leave espansr usable.

First identify the operating system, shell, and current open folder path. Confirm whether the open folder is already the espansr repository by checking for README.md, pyproject.toml, install.sh, install.ps1, and the espansr/ package directory.

If the current folder is the espansr repository, use it. If it is an empty or general projects folder, clone https://github.com/josiahH-cf/espansr.git there and enter the repo. If the folder is not suitable and the right location is unclear, ask one minimal follow-up question for the desired parent folder.

Choose the installer from the actual OS and shell:
- Windows host in PowerShell: run .\install.ps1 from the repo folder. If local scripts are blocked, first run Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned in that terminal.
- Linux: run ./install.sh from the repo folder.
- macOS: run ./install.sh from the repo folder.
- WSL2: explain that Windows PowerShell and WSL are separate. Use ./install.sh only if I intentionally want a WSL-side espansr install; otherwise switch to Windows PowerShell and run .\install.ps1.

Run the installer to completion. Do not invent a PyPI, pipx, Homebrew, apt, winget, or package-manager install path for espansr.

After install, run espansr --version, espansr list, espansr status, and espansr doctor. If Espanso is missing, explain that espansr is installed but triggers will not expand until Espanso is installed and started. For WSL2, prefer espansr wsl-install-espanso for Windows-side Espanso setup; otherwise point me to https://espanso.org/ and rerun espansr setup and espansr doctor after Espanso starts.

Ask only the minimum follow-up questions needed for OS, shell, folder location, or permission prompts. Never ask me to choose among install methods unless the Windows-vs-WSL location is genuinely ambiguous.
```
