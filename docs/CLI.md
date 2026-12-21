# CLI Reference

espansr provides a full command-line interface for managing Espanso templates.

Windows PowerShell and WSL are separate environments. PATH changes, shell
aliases, and virtual environments created in one do not automatically apply to
the other.

## Commands

The daily command lanes are:

| Lane | Command | Source of truth | Result |
|------|---------|-----------------|--------|
| Publish | `espansr publish` | Local live templates | Writes Espanso YAML output |
| Legacy remote pull | `espansr pull` | Configured Git remote | Pulls remote templates, then writes Espanso YAML output |
| Legacy remote push | `espansr push` | Local live templates | Commits and pushes template JSON to the remote |
| Starters | `espansr starters` | Bundled starter templates | Checks or applies bundled starter updates |
| Retire | `espansr retire TARGET` | Local live templates | Backs up, deletes, then refreshes Espanso YAML output |
| Remote | `espansr remote ...` | Remote configuration | Sets, reports, or removes the Git remote |
| Sync | `espansr sync` | Official GitHub main | Pulls shared starters into local Espanso |

### `espansr publish`

Publish your live templates to Espanso. The editor's **Publish** button and
Auto-publish perform this same local operation.

```bash
espansr publish              # publish local templates to Espanso
espansr publish --dry-run    # preview what would be written (no changes)
```

### `espansr starters`

Check whether the live espansr template store has drifted from the bundled starter templates, or apply bundled updates back into the live store.

Use `starters` to review differences against the active bundle. An explicit
`--apply` authorizes the reported replacements after backup. Use `sync`
for routine shared updates that preserve local edits.

```bash
espansr starters                     # check for bundled drift
espansr starters --verbose           # show per-template drift details
espansr starters --apply             # copy/update bundled templates into the live store
espansr starters --apply --dry-run   # preview bundled updates without writing
espansr starters --apply --force     # back up and replace invalid bundled-matching local JSON
espansr starters --adopt FILE        # apply a skipped update to a preserved starter you choose
```

Behavior:

- Uses the latest synced official bundle or the installed bundled set.
- Your own templates (not bundled) are reported but preserved.
- Changed bundled-matching local templates are backed up into `_versions/` before replacement.
- Old renamed starter files are migrated to the new bundled filename when safe.
- Trigger collisions are reported before files are changed or Espanso YAML is written.
- Invalid local JSON files are reported and skipped by default.
- `--apply --force` backs up invalid bundled-matching local JSON into `_versions/` and then replaces it.

To preserve selected customized starter files across refreshes, create
`preserved-starters.json` beside the live `templates/` directory in the
espansr config directory. Use a JSON array of exact top-level JSON filenames,
for example `["my_starter.json"]`. Existing selected files stay active and
byte-for-byte intact, including if a later release renames or retires a starter.
A starter previously installed and then removed locally stays removed during Sync.
Remove a filename from the policy when you no longer want the explicit protection. This setting affects starter reconciliation only. Sharing preferences,
Espanso expansions, and local command discovery keep their existing behavior.

A release never rewrites a preserved starter: setup, refresh, Sync and
`starters --apply` skip it and report the bundled update they skipped. The
report names the file, the bundled and installed SHA-256 prefixes, the
top-level fields that differ, the skipped bundled file and the command that
applies it. It never prints either copy's text. `espansr starters` lists the
same report at any time and does not count it as drift. When you decide to
take the update, run `espansr starters --adopt FILE`. It first copies your file
byte for byte to `_versions/<name>/preserved-before-adopting-bundled-*.json`,
then applies the bundled version. This is an explicit bundled apply and can also apply other pending starter updates. The
file stays in `preserved-starters.json`, so later releases skip it and report
again. Run `espansr publish` afterwards to update Espanso. A copy you marked
Local only is never adopted. The capability catalog still qualifies and records
a preserved copy that differs from its bundled version as installed
`preserved`.

### `espansr pull`

Pull from a separately configured legacy template remote, then refresh Espanso
output. The GUI shows **Pull Template Remote** only when this remote is
configured. The separate **Sync** button always uses official starters.

```bash
espansr remote set git@github.com:USER/REPO.git
espansr pull
espansr pull --template sig.json
```

`pull` reports whether files were updated, templates were already up to
date, the remote was empty, Git was unavailable, or the remote could not be
reached. It uses the existing Git credentials on the machine and does not store
or prompt for authentication.

### `espansr push`

Push local template JSON changes to the configured legacy template remote.
This is a separate publishing feature for users who set up that remote.

```bash
espansr push
espansr push --template sig.json
espansr push --message "Update signature template"
```

Use `push` when the local template store is the source of truth and you want to share those template JSON files with other machines through Git.

`push` never sends a template marked **Local only**. Its path is listed in
espansr's block of the store's `info/exclude`, which Git keeps on this machine
(only that block changes, byte for byte; a linked worktree works), and before
committing `push` checks every staged version, however it was staged. A
template that was pushed before you marked it local only is removed from the
remote by the next `push`; your copy here is kept, and earlier commits in the
remote's history still contain the version that was shared. Other machines drop
their copy at their next pull (Git history keeps it); to keep it on one of
them, mark it Local only there and push before pulling. `push --template`
skips local-only files, commits only the files it names (other staged work
stays staged), and counts only what it sent. If commits that were never pushed
(for example after an offline `push`) hold a version that is local only now,
was marked local only, or is an earlier version of a local-only template under
another name, merges included, `push` sends nothing and says how to take it out
of them: `git reset --soft origin/<branch>` (which keeps every file) when the
push URL still has that branch, otherwise by taking those versions out of the
commits. Commits never pushed means commits the push URL lacks. After fetching
`origin`, `push` asks each push URL what it has (`git ls-remote`), because
origin's remote-tracking refs can describe another repository, such as the one
before `espansr remote set`. If that URL cannot be read, nothing is sent.

When espansr cannot tell whether a template is local only (it cannot be read,
does not parse, or its `local_only` is not `true` or `false`), `push` and
`push --template` stop before staging anything and name the file; a template
kept out of Git stays out until a valid change makes it shareable.

`pull` never replaces a local-only template. It stops before changing anything
when the remote has its own file at that path, so you can rename yours or turn
off Local only. A local-only file that Git rewrites while rebasing your unpushed
commits is put back byte for byte. While Git still tracks a template you marked
local only (it was shared and you have not pushed since), Git stops the pull;
the message says so and that your copy is unchanged.

`pull --template` takes each name as one file in the store, relative to it or
as an absolute path inside it, after resolving `.` and `..`. A folder or a path
outside the store is refused before anything changes. So is a Git pattern or
pathspec, such as `personal/*.json` or `:(glob)personal/*.json`, unless it is
the exact name of a file. Names are never expanded. A local-only template, or
one whose privacy espansr cannot tell, is skipped and named. The command lists
what it pulled and what it did not, with the reason.

### `espansr retire`

Back up and delete one local template, then publish the remaining templates to
Espanso with bundled-template updates disabled for that run.

`TARGET` resolves by exact trigger, exact template name, exact filename, or exact
relative path under the live template directory. Ambiguous targets are rejected;
use a relative path when two folders contain the same filename.

```bash
espansr retire :sig
espansr retire sig.json
espansr retire snippets/sig.json
espansr retire "Email Signature"
espansr retire :sig --dry-run
```

Retirement preserves a local backup under `_versions/` where possible. It only
updates espansr-managed Espanso output; unmanaged Espanso YAML files are left
alone. If the retired template was the last triggered template, stale
`espansr.yml` output is removed.

### `espansr remote`

Configure or inspect the Git remote used by `pull` and `push`.

```bash
espansr remote set git@github.com:USER/REPO.git
espansr remote status
espansr remote remove
```

### `espansr status`

Show the detected Espanso config path and binary location.

```bash
espansr status            # human-readable output
espansr status --json     # machine-readable JSON (for orchestratr or scripting)
```

Exit code 0 when the Espanso config directory is found; a missing Espanso binary is reported as a warning and still exits 0. Exit code 1 when no Espanso config directory is detected.

### `espansr list`

List all templates with their trigger strings. Local-only templates end with
`(local only)`.

```bash
espansr list
```

### `espansr setup`

Run post-install setup: copies missing bundled templates into the live store, validates them, detects Espanso, generates the `:aopen` launcher, the `:coms` commands popup trigger, and the `:sync` trigger (`espansr-launcher.yml`, `espansr-commands.yml`, and `espansr-sync.yml`), performs an initial publish, writes the orchestratr manifest when orchestratr is found, and ensures the PATH-visible `espansr` command shim.

Setup applies the installed bundle using the same starter ownership checks as
Sync. It validates the prospective expansion set before writing matches and
generated shortcuts. Use `starters` to inspect the active bundle.

On native Windows, the generated `:aopen` launcher prefers `pythonw.exe` when
available so the GUI opens without an extra console window.

The generated `:coms` popup trigger opens a command reference with overlapping
task groups, compact "Choose it when" cues, and optional combination guides.
Select a command for its full details and copy actions. Search and artifact
filters narrow the selected group; **Show all commands** clears every filter.
Favorites, Recent, Recommended, and Processes remain available. **Refresh
catalog** reads the live template files again while the window stays open.
Window geometry and **Stay on top** are local preferences that survive restart
and reinstall. The window opens in unfiltered Browse mode. It also includes an
ephemeral scratchpad pinned at the bottom of the popup where you can type or
paste any command, add context, and copy it back out. The scratchpad is
throwaway and never saved.

The generated `:sync` trigger runs `espansr sync` through the console entry
point, so its progress shows in a window; see [`espansr sync`](#espansr-sync).

The command shim is a real `espansr` executable in the user bin directory, so
the command resolves in non-interactive shells such as subprocess calls,
`.desktop` launchers, systemd user units, IDE terminals, and RustDesk/RDP
session shells, where a shell alias never does. On Linux, macOS, and WSL2 it
is a symlink at `~/.local/bin/espansr` to the venv's executable (a small
wrapper script where symlinks are unsupported); on Windows it is an
`espansr.cmd` launcher in `%LOCALAPPDATA%\espansr\bin` that forwards to the
venv's `espansr.exe`. `install.ps1` writes that launcher on every install and
appends its directory to the Windows user PATH; the venv `Scripts` folder is no
longer placed on PATH, and a legacy entry from an older install is removed. When a stray non-symlink file blocks the shim path, setup reports a
conflict and `--force-shim` overwrites it. On POSIX, setup warns when the bin
directory is not on PATH.

Setup reports each generated file truthfully: `Launcher`, `Commands popup`, and
`Sync trigger` each print `generated`, `skipped (no Espanso config)`, or
`failed (...)`. When Espanso is detected and the publish or any generation
fails, setup exits 1 and the installers stop with a clear message instead of
reporting success.

On WSL2, rerun `espansr setup` after changing install paths or launcher behavior if you need to refresh the generated Windows-side `espansr-launcher.yml` trigger file.

```bash
espansr setup                     # standard setup
espansr setup --verbose           # show per-file detail
espansr setup --strict            # return exit code 1 if Espanso not found
espansr setup --dry-run           # preview without writing
espansr setup --force-shim        # overwrite a file blocking the command shim path
espansr setup --verbose --strict  # flags are combinable
```

### `espansr validate`

Validate templates for common Espanso issues (empty triggers, short triggers, bad prefixes, unmatched placeholders, unused variables, duplicate triggers) warning-only collisions with the generated system triggers `:aopen`, `:coms`, and `:sync`, and warning-only collisions with triggers defined in any other Espanso match file under `match/` (for example `base.yml`; unreadable files are skipped). Exit code 1 when any error is found; warnings alone exit 0.

```bash
espansr validate
```

### `espansr import`

Import an external template JSON file or directory of template files.

```bash
espansr import /path/to/template.json
espansr import /path/to/templates/
```

### `espansr doctor`

Run diagnostic health checks: Python version, config directory, templates, Espanso config and binary, the generated `espansr-launcher.yml` and `espansr-commands.yml` files, the PATH-visible `espansr` command shim, WSL candidate-path conflicts, and template validation. The shim check creates the shim when it is missing; a blocked shim path (fix with `espansr setup --force-shim`) or a bin directory that is not on PATH is reported as a warning. On Windows the check looks for the `espansr.cmd` launcher that `install.ps1` writes and warns when its directory is not on the current process PATH (open a new shell after installing). On Windows it also warns when Espanso is not running, or is running inside another program's process group (job object), where it stops with every trigger when that program closes; `espansr publish` restarts it independently. When Espanso's configuration is present it reports the clipboard restore saved in `default.yml`: whether Espanso is set to bring your copied text back after an expansion and after how long, which mode set it (**Remote paste** on or off, or Espanso's own default), and that only text is restored. It then names what it cannot observe: whether the running Espanso loaded that file, an app-specific config that overrides it, and what an actual expansion does; the Windows `Espanso process` line is a separate check. It warns when the saved setting leaves the expanded prompt on the clipboard and prints the command that brings the restore back.

Doctor checks local state even when a legacy template remote is configured.

```bash
espansr doctor
```

Exit code 0 if no check fails, 1 if any check is `[FAIL]`. Shim and PATH warnings do not change the exit code.

### `espansr wsl-install-espanso`

Install and start Windows-side Espanso from WSL2 via PowerShell.

```bash
espansr wsl-install-espanso
```

Use this only when you are intentionally running `espansr` inside WSL2. It
does not install `espansr` into Windows PowerShell, and it does not merge WSL
PATH or shell setup with Windows.

When it succeeds, run `espansr setup` and then `espansr doctor` from WSL:
`doctor` reports failures until `setup` has generated the launcher files.

### `espansr refresh`

Reinstall `espansr` in place by rerunning the OS-appropriate installer. This is
useful after pulling repository updates or when an install looks broken.

```bash
espansr refresh
```

`refresh` identifies the operating system and the recorded install location,
then reruns `install.ps1` through PowerShell on Windows or `install.sh` through
Bash on Linux, macOS, and WSL2. On success it prints `ok` and shows a short
desktop notification: a balloon on Windows, a notification through `osascript`
on macOS, and `notify-send` on Linux when it is installed.
If the reinstall fails, it opens the install folder so you can rerun the
installer manually.

The install location is recorded by `install.sh` / `install.ps1` (which call
`espansr record-install` after setup) and stored as `install.json` in the
espansr config directory. When that metadata is missing, `refresh` falls back to
auto-detecting the repository folder from the installed package.

`espansr record-install` is an installer helper that writes this metadata; you
do not normally run it by hand.

To switch to a verified release checkout, run
`python -m espansr refresh --from-checkout FULL_COMMIT_ID` from that checkout.
It requires the exact commit and a clean Git working tree. A successful
reinstall records that checkout for future refreshes. Use
`python scripts/deliver.py --install-from-release ...` to select the pull
request's exact squash-merge commit in the documented delivery loop. When
that pull request was merged somewhere else, rerunning the same command
fast-forwards `main` without pushing and reinstalls from `main`'s full
commit, which contains the merge. Keep the checkout available while it is
the recorded install root.

### `espansr sync`

Click **Sync**, type `:sync`, or run `espansr sync`. All three pull shared
starter templates and workflow definitions from `main` in the public
[josiahH-cf/espansr repository](https://github.com/josiahH-cf/espansr).

```bash
espansr sync
espansr sync --no-push   # compatibility spelling for the same pull-only command
```

Sync reads the official revision into temporary storage and applies validated
definitions on this device. It uses the same public source for fresh installs,
fork checkouts, and machines that have a template remote configured. Dirty or
different development checkouts are skipped. Update application code separately
with [a verified refresh](#migrate-an-existing-install).

The local store keeps user-created templates, edited starters, previously
removed starters, and **Local only** items. Sync uses the recorded prior bundle
or a verified legacy capability receipt to identify unchanged starters.
Unknown older copies stay in place. If a filename or shortcut is already
owned locally, Sync names the skipped shared item and applies unrelated
changes. A shared rename moves only a verified unchanged predecessor.
Retirement removes only the verified unchanged bundled copy. A failed fetch,
validation, or apply stops the update. A local name, body, or credential is
never sent to the official Git source.

The GUI requires saving or discarding unfinished edits before Sync. Skipped
items appear in the status and the Sync button's tooltip. The shortcut opens
a PowerShell window on Windows and Terminal on macOS. On Linux it uses a
terminal emulator or the local `sync.log` when no terminal is available.

### Migrate an existing install

The old GUI, generated `:sync`, and CLI keep their old behavior until the
application is upgraded. A first run of the legacy Sync can upload local
changes. Its `--no-push` form still uses the configured Git checkout and can
stash, rebase, and run the old installer. Bootstrap from the verified release
checkout directly.

1. Close the old Espansr editor. Back up the entire live Espansr config and
   the active Espanso config locally. Keep the existing checkout, including
   local edits and its virtual environment. On macOS the usual locations are
   `~/Library/Application Support/espansr` and `~/Library/Application Support/espanso`.
   `espanso path` shows the active Espanso location.
2. Clone the official public repository into a new directory. In that
   directory, switch to the full, published squash-merge commit confirmed on
   GitHub. This is a read-only Git operation on the release source.

   ```bash
   git clone --single-branch --branch main https://github.com/josiahH-cf/espansr.git espansr-release
   cd espansr-release
   git switch --detach FULL_VERIFIED_RELEASE_COMMIT
   git status --short
   python3 -m espansr refresh --from-checkout FULL_VERIFIED_RELEASE_COMMIT
   ```

   Use `python` in native Windows PowerShell. On WSL, use `python3` from the
   intended WSL distro and confirm the Windows-side Espanso path before setup.
   Keep the release checkout because the installer links its virtual environment
   to it. Leave a dirty existing Codex project in its original directory.
3. Open a new shell and verify the command resolves to the release. Run
   `.venv/bin/espansr sync --help` and `.venv/bin/espansr doctor` on macOS,
   Linux, or WSL. On Windows use `.\.venv\Scripts\espansr.exe` and confirm
   doctor says `Espanso process: running independently`. If the bare command
   still resolves to an older executable, use the explicit new path.
4. Review any skipped filenames and test a known personal shortcut and a known
   shared shortcut. Each should expand once. A missing or duplicate shortcut
   or a failed setup is a stop condition. Keep the backup and the original
   checkout while resolving the conflict, and keep both copies of any competing
   template. The old editor and trigger can use their earlier files if you
   restore the backed-up configuration. Use the release's new `:aopen` and
   `:sync` once the checks pass.

### Maintainer publishing

Use the repository's reviewed `scripts/deliver.py` workflow on the authorized
Personal device with an explicit list of files. A shared change arrives on
consumer machines after it reaches official `main`. Use GitHub repository
permissions, credential placement, and protected pull requests to enforce
that policy. Consumers can fetch this public repository anonymously.

GitHub's owner and any other write-capable collaborators, credentials,
installed apps, deploy keys, or Actions workflows can still have publishing
authority. Review those grants and protected-branch/ruleset bypasses in
GitHub, including whether automation can write repository contents. Keep the
write credential on Personal and grant Work no repository write access.
The Espansr Sync flags describe its behavior. GitHub enforces who can publish.

### `espansr configure-remote-desktop`

Tune Espanso for the machine's role so espansr expansions fire and paste
reliably, including over RustDesk/RDP.

```bash
espansr configure-remote-desktop           # remote-desktop host mode
espansr configure-remote-desktop --local   # local workstation mode (clipboard preserved)
espansr configure-remote-desktop --auto    # keep existing settings; seed a new workstation
espansr configure-remote-desktop --revert  # remove the espansr-managed remote-desktop settings
espansr configure-remote-desktop --auto --restore-delay 2500  # tune this machine's restore
```

- With no flag: remote-desktop host mode, for a machine you reach over
  RustDesk/RDP.
- `--local`: workstation mode, for a machine you sit at physically;
  expansions paste correctly while your clipboard is preserved.
- `--auto`: keeps existing managed settings byte for byte, including clipboard
  timing tuned for this workstation. It seeds workstation mode only when no
  managed mode exists. The Windows installer uses this behavior. Sync leaves clipboard settings alone. Settings
  that still hold exactly what an earlier release wrote are brought up to
  today's defaults: a host block that never restored the clipboard, and the
  older single-marker files (a host that restored after Espanso's 0.3 s or never,
  a workstation that restored after 0.7 s). Settings tuned on this machine, a
  restore delay chosen with `--restore-delay`, a top-level line the new
  defaults would take over, and any block this release wrote are left alone.
  Blocks this release writes carry a `# espansr-defaults:` line, so a hand edit
  such as `preserve_clipboard: false` survives Sync and reinstall. An untouched
  earlier block is brought up to date once, and the command then prints how to
  keep the prompt on the clipboard instead (`--auto --restore-delay 0`).
- `--revert`: removes the espansr-managed remote-desktop settings.
- `--restore-delay MS`: sets how long after an expansion Espanso waits before
  bringing your copied text back, from 0 to 10000 ms; `0` keeps the expanded
  prompt on the clipboard instead. It combines with the mode flags (plain for
  host mode, `--local`, or `--auto` for the current mode) and cannot be combined
  with `--revert`. For settings already in that mode it changes only the
  restore lines: the mode, the other values, comments, and everything outside
  the block stay byte for byte, and an older single-marker file keeps its own
  values. The block records the choice (`# espansr-restore-delay:`), so Sync and
  reinstall keep it, `0` included. Raise it if a slow app or remote session ever
  pastes your previous clipboard instead of the prompt.

espansr edits `config/default.yml` as text and owns exactly one block between
`# espansr-managed BEGIN (host|workstation) - reapply: ...; revert: ...` and
`# espansr-managed END`. Everything outside the block is preserved byte for
byte, including comments, key order, and values such as `toggle_key: OFF`. A
managed key you had already set at top level is moved into the block as a
`# espansr-prev: <original line>` comment and put back by `--revert`, which
works for both modes, also removes the workstation keys, and deletes
`default.yml` only when espansr created it. Before the first edit of a file
that has no managed block, a one-time backup is written next to it as
`default.yml.espansr-orig`. Files written by the older layout (a first-line
`# espansr-remote-desktop` or `# espansr-workstation` marker) migrate on the
next explicit mode selection. `--auto` preserves those older settings too.
Explicit host/workstation selection resets that mode's managed settings to the
defaults below; `--revert` removes the managed settings. Keep unrelated settings
outside the block.

Host mode sets `win32_exclude_orphan_events: false`, `backend: Clipboard`,
`preserve_clipboard: true`, `restore_clipboard_delay: 2000`, `show_icon: false`,
`show_notifications: false`, `key_delay: 30`, and `backspace_delay: 30`.
Workstation mode sets `win32_exclude_orphan_events: false`,
`preserve_clipboard: true`, and `restore_clipboard_delay: 1500`. In both modes
Espanso is set to bring your copied text back after the delay, which is meant to
come after large prompts finish pasting; it has not been measured over a real
remote session, and an app that pastes later than the delay pastes your copied
text instead. Espanso restores text only: an image or file on the clipboard is
replaced by the expansion. `espansr doctor` reports the setting saved on this
machine, not what the running Espanso does.

The **Remote paste** switch in `:coms` and `:aopen` selects these same modes:
on selects host mode; off selects workstation mode. It leaves copy-trigger and
copy-prompt text unchanged. The choice is local to each workstation, not shared
through the template repository. Opening or activating either window reads the
current choice without rewriting it. RustDesk clipboard sharing is configured
in RustDesk itself.

`install.ps1` runs this on every Windows install: `--auto` by default, host
mode with `.\install.ps1 -RemoteDesktop`, and workstation mode with
`.\install.ps1 -LocalOnly`. The command reports what it saved in `default.yml`
and, separately, whether Espanso restarted and reports running afterwards; it
never reports what an expansion does. It exits 0 when the file holds the
requested settings or was kept on purpose (a failed restart is a warning, since
the file is saved), and 1 when no Espanso config directory is detected or
`default.yml` cannot be read or written; espansr then leaves the file as it was. The three mode flags are
mutually exclusive (exit code 2 when combined), and `install.ps1` refuses
`-RemoteDesktop` together with `-LocalOnly`.

### `espansr completions`

Generate shell tab completion scripts.

```bash
eval "$(espansr completions bash)"   # bash
eval "$(espansr completions zsh)"    # zsh
```

Add the appropriate line to your shell profile (`~/.bashrc`, `~/.zshrc`) for persistent completion.

### `espansr gui`

Launch the graphical interface.

```bash
espansr gui
espansr gui --view commands
```

Use `--view commands` to open the lightweight commands popup directly instead of
the full editor. This is the same popup launched by the generated `:coms`
Espanso trigger.

The full GUI includes template browsing, editing, variable editing, previews,
import, Sync and publishing. Configuring a legacy template remote also shows
**Pull Template Remote**. `Ctrl+S` publishes, `Ctrl+N` creates a new
template, `Ctrl+I` imports, `Ctrl+F` searches, and `Delete` starts the
delete-with-undo flow. `Ctrl+Shift+W` (or the "Show Workflows" toolbar
button) opens the workflow diagram panel: the bundled process graphs drawn
from the manifests, where clicking a node selects that template in the
browser and editor. See [PROCESS.md](PROCESS.md#diagrams).

The toolbar theme selector (Auto/Dark/Light) defaults to Dark. The GUI and the
`:coms` popup start in dark mode; choose Light or Auto from the selector to
switch.

Deleting a template from the GUI backs it up locally, removes the JSON file
after the undo window, and publishes the remaining templates so managed Espanso
output no longer contains the retired trigger.

### `espansr check-output`

Validate a model-generated output file against a template's structural output
contract (for templates that declare one, such as `:adversary-review` and
`:reality-max`). Adaptive handoffs such as `:feature` follow the target project's
format and do not declare a universal structural contract.
Validation is read-only, reports every unmet obligation rather than only the
first, and proves structural conformance only — it never claims semantic
correctness.

```bash
espansr check-output --template :adversary-review review.md
espansr check-output --template :adversary-review review.md --json
```

Exit codes: `0` contract passed, `1` contract failed, `2` the template
declares no output contract, `3` template not found or the output file cannot
be read. The template is resolved by trigger, name, or capability ID, first in
the live store and then among the bundled templates.

### `espansr workflows`

Inspect the optional workflow manifests that describe how capabilities relate.
Workflows are informational: every capability stays directly invocable, no
current step is tracked, and nothing ever runs automatically.

```bash
espansr workflows list                          # list manifests
espansr workflows show evidence-research-cycle  # entry points, nodes, edges
espansr workflows validate                      # exit 1 on any manifest error
```

Bundled manifests live beside the bundled templates in
`templates/_meta/workflows/`; user manifests may be added under the live
store's `_meta/workflows/` directory (which stays local-only — `_meta/` is
gitignored by remote template sync).

### `espansr packet`

Inspect saved handoff packets — explicit, user-controlled context transports
created from the `:coms` popup. Packets live in the local config directory
(`<config>/packets/`), outside the git-synced template store, and are never
created, synced, or deleted automatically.

```bash
espansr packet list                 # saved packets with artifact types
espansr packet show my_packet       # print one packet (ID or path)
espansr packet validate packet.md   # exit 1 with every validation error
espansr packet delete my_packet     # explicitly delete one packet
```

### `espansr --version`

Print the installed version.

```bash
espansr --version
```

## Global Behavior

- **`--dry-run`** — Available on `publish`, `retire`, `starters`, and `setup`. Previews changes without writing files.
- **`--verbose`** — Available on `starters` and `setup`. Shows per-file detail.
- **`--strict`** — Available on `setup`. Returns exit code 1 if Espanso is not detected.
- **`--force-shim`** — Available on `setup`. Overwrites a non-symlink file that blocks the command shim path.
- **`--no-push`** — Compatibility option. Sync always pulls only.
- **Exit codes** — `starters` exits 1 when it finds drift (without `--apply`) or when `--apply` skipped invalid local JSON, and 2 when the report has errors (including an `--adopt` file that is not a live preserved starter with a bundled version), `--force` is given without `--apply`, or `--adopt` is combined with `--check`. `import DIR` exits 0 whenever at least one file imported, 1 only when every file failed or the path does not exist. `validate` exits 1 on errors, `doctor` exits 1 on any failed check, `status` exits 1 when no Espanso config directory is found, `setup` exits 1 when Espanso is present and the publish or a generated file failed, `sync` exits 1 on fetch, validation, or apply failure, `configure-remote-desktop` exits 1 when `default.yml` cannot be read or written and 2 when two mode flags are combined or `--restore-delay` is invalid, and `check-output` uses 0/1/2/3 as described above.
- **Console encoding** — output never crashes on characters the console cannot encode; they print as replacement characters instead.
- **Credential masking** — remote URLs that embed credentials are printed as `scheme://user:***@host`; the stored URL is unchanged.
- **Colored output** — CLI output uses colors when connected to a TTY. Respects the `NO_COLOR` environment variable.
