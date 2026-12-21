# AGENTS

This file is the lightweight agent entrypoint for `espansr`.

## Project

`espansr` is a Python 3.11+ CLI and GUI manager for Espanso text expansion templates. It stores editable templates as JSON, validates them, publishes managed Espanso YAML, and supports pull-only shared starters and optional legacy template remotes.

## Product Surface

`espansr` exists to manage reusable prompt "notes" (bundled templates) and to
surface them everywhere they can be discovered. The `:coms` popup is generated
from the live templates at runtime; the static `:espansr` quick help and the
`docs/TEMPLATES.md` note list are rendered from a single source,
`espansr/core/discovery.py`. When you add or rename a bundled prompt note, add
its template JSON in `templates/`, register it once in
`espansr/core/discovery.py`, and run `python scripts/sync_discovery.py` to
regenerate the two static surfaces. `tests/test_discovery_sync.py` fails if any
bundled note is not surfaced everywhere, so keeping notes in sync is automatic,
not a special request that needs asking.

Change these areas only when the request calls for it, and keep edits scoped and
behavior-preserving:

- `espansr/` application code, UI behavior, styles, and generated `:aopen` / `:coms` / `:sync` behavior
- `install.ps1`, `install.sh`, WSL/PowerShell install or setup behavior
- `README.md`, packaging metadata, product tests, and docs unrelated to the prompt-note set

## Normal Maintenance Flow

For focused repository maintenance:

1. Inspect the relevant files and the current git state.
2. Keep edits tightly scoped to the user request.
3. Preserve existing product behavior unless the request explicitly changes it.
4. Run the relevant checks: `pytest`, `ruff check .`, and `black --check .`.
5. Report changed files, verification, and any skipped checks.

Routine work in this repository only needs clear scope, focused edits, normal tests, and normal CI.

## Install and Reinstall

- "Reinstall" means `espansr refresh`, which reruns `install.ps1` on Windows or `install.sh` on Linux, macOS, and WSL2. `espansr sync` pulls shared starters from official GitHub main and applies them locally. Use `espansr publish` to render live templates to Espanso. Maintainer publishing uses the explicit delivery flow below.
- When asked to reinstall, run `espansr refresh`, never a lighter step, and name the exact command you ran in your report.
- After any step that restarts Espanso, run `espansr doctor` and confirm it reports `Espanso process: running independently`. A Windows daemon left inside the calling program's process group stops, with every trigger, when that program closes.

## Template Delivery Loop

Running `:template-builder`, or any request to add or change a prompt note, follows one repeatable loop in this repository, whichever model or client runs it:

1. **Ask.** When no change is named yet, ask what to change and wait.
2. **Resolve the idea.** Inspect the current notes, git state and any existing command that already covers the idea. Follow direct instructions and use the best available evidence for unspecified details. Look up missing facts first. Only if a consequential choice cannot reasonably be inferred, ask one consolidated batch of questions with a recommended answer for each. Answers may be dictated, partial, or out of order.
3. **Deliver by default.** An actionable template idea or edit request authorizes the full loop. Unless the user limits the stage, proceed without asking for confirmation or waiting for a separate "go". "Go", "do it", or "approve" authorizes everything below without further questions or approval rounds. Honor a narrower request such as "draft only", "plan only" or "edit locally". If an existing note fully covers the idea, show how to use it and skip an empty delivery.
4. **Implement.** Write the template JSON, register it in `espansr/core/discovery.py`, run `python scripts/sync_discovery.py`, add a command group and cue when one fits, and add a docs paragraph, an Unreleased `CHANGELOG.md` entry, and a contract test.
5. **Deliver with one command**, never step by step:

   ```bash
   python scripts/deliver.py --branch agent/<type>-<short-name> --message-file <message.txt> --path <file> [--path <file> ...]
   ```

   List every file you changed. The script commits only those paths, runs `ruff`, `black`, the discovery check, and `pytest` in a clean worktree with the repository's `.venv`, pushes, opens a pull request, waits for CI, squash-merges as `<subject> (#N)`, reinstalls with `espansr refresh`, and verifies with `espansr doctor` and installed-copy parity. End the commit message with your client's attribution lines.
6. **Recover.** When it stops, it prints the stage and exit code (2 preflight, 3 local checks, 4 push or pull request, 5 CI, 6 merge, 7 reinstall, 8 verification). Fix the cause and rerun the same command; it resumes on the branch. When the pull request was already merged somewhere else (another machine pushed and merged it, or an earlier run merged and then stopped), the same command resumes after the merge: it fetches, fast-forwards `main`, reinstalls and verifies, and pushes nothing. After two failed attempts at the same stage, report the blocker with the output.
7. **Report and continue.** Say briefly what changed, then give the pull request, the merge commit, the exact commands, the delivery summary's evidence, and anything unverified. Then ask for the next change.

House rules for this loop:

- Number plans and review findings so the user can select a subset, for example "approve: 1, 4". No numbered approval is required for a template request.
- This repository is public. Personal notes keep their structure and standing rules but never actual values such as amounts, account digits, dates, or private names.
- Other sessions may edit this checkout. Never revert, stash, or commit changes you did not make; the path list keeps them out of your delivery, and when the branch must catch up with `origin/main` while such changes are uncommitted, preflight stops before committing instead of stashing them. When local edits overlap your work or prevent a clean update, start from an isolated checkout of current `origin/main` with its own `.venv` and dev dependencies. Keep that checkout available if you use `--install-from-release` to reinstall the exact merge.
- Use prompts the user supplies verbatim, and flag stale passages instead of editing them.
- A live starter listed in `preserved-starters.json` is the user's own. Releases skip it and report the bundled update they skipped, and `deliver.py` reports it instead of failing verification. Never overwrite it, by script or by hand, to make a check pass. Apply the reported update only when the user says so, with `espansr starters --adopt <file>`.
- Before building a new note, check whether an existing command or note already covers the idea.
- `main` requires the five CI checks (`ci (3.11)`, `ci (3.12)`, `ci (3.13)`, `ci-windows`, `ci-macos`) before a pull request merges; never merge with `--admin` or otherwise bypass them.

Running the loop unattended:

- `gh` must be authenticated with push access to the repository.
- Claude Code: `.claude/settings.json` allows the commands the loop needs; see `CLAUDE.md` for its delivery rules.
- Codex inherits the host's permissions and approval policy. Delivery needs GitHub access and writes outside the repository to the installed templates and Espanso configuration. For a trusted maintainer checkout, `codex -s danger-full-access -a never` or `codex -s danger-full-access -a never exec "<request>"` runs with unrestricted access and no approval prompts. Keep these settings local to the maintainer. If credentials or a host restriction prevent delivery, report the blocked step and preserve the candidate for resumption.

## Branches

Use short descriptive branches when needed, such as `agent/type-short-description` or `user/type-short-description`, where `type` is usually `feat`, `bug`, `refactor`, `chore`, or `docs`.
