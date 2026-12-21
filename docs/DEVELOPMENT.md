# Development Guide

## Setup

```bash
git clone https://github.com/josiahH-cf/espansr.git
cd espansr
python3 -m venv .venv             # Windows: py -m venv .venv
. .venv/bin/activate              # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

This installs espansr in editable mode along with dev dependencies (pytest, pytest-qt, ruff, black). Quote `".[dev]"`: zsh, the macOS default shell, otherwise treats the brackets as a pattern. The virtual environment keeps the install away from system Python, which newer Debian, Ubuntu, and Homebrew Pythons refuse to modify. The installers create the same `.venv` for you.

## Running Tests

```bash
# Run the full test suite
pytest

# Run a single test file
pytest tests/test_espanso.py

# Run a single test
pytest tests/test_espanso.py::test_sync_produces_valid_yaml_v2_match_file
```

Plain `pytest` and `python -m pytest` allocate a separate short directory under
the checkout's ignored `.tmp_pytest/` for each invocation. This keeps startup
and teardown away from shared system pytest folders and preserves concurrent
runs and earlier scratch files. Test scratch is retained for inspection;
an explicit `--basetemp` still takes precedence. No environment override is
needed for the normal repository checks.

GUI tests run against Qt's offscreen platform by default (set in
`tests/conftest.py`, matching CI), so `pytest` never pops real windows or
steals focus locally. To deliberately watch the widgets render on a real
display, override the platform for one run:

```bash
QT_QPA_PLATFORM=windows pytest tests/test_commands_popup.py   # Windows
QT_QPA_PLATFORM=xcb pytest tests/test_commands_popup.py       # Linux/X11
```

## Linting & Formatting

```bash
# Lint
ruff check .

# Format check
black --check .

# Auto-format
black .

# Discovery surfaces (the :espansr quick help and the docs note list)
python scripts/sync_discovery.py --check
```

## Project Structure

```
espansr/                    Main Python package
├── __main__.py             CLI entry point and command dispatcher
├── core/
│   ├── atomic.py           Crash-safe file replacement helpers
│   ├── capabilities.py     Capability identity and artifact-type helpers
│   ├── capability_catalog.py  Capability publication and verification
│   ├── catalog_update.py    Apply validated starter and workflow changes
│   ├── cli_color.py        ANSI color helpers for CLI output
│   ├── command_catalog.py  Shared trigger catalog for the commands popup
│   ├── command_groups.py   Popup groups and command descriptions
│   ├── completions.py      Shell completion script generators
│   ├── config.py           Configuration management
│   ├── discovery.py        Single source for the :espansr quick help and docs note list
│   ├── install_meta.py     Recorded installation and checkout for refresh
│   ├── output_contract.py  Structural output contracts for model-generated responses
│   ├── packets.py          Handoff packets: explicit, user-controlled context transport
│   ├── platform.py         Platform detection, per-platform paths, command shim
│   ├── recommend.py        Deterministic, local capability recommendations
│   ├── remote.py           Optional legacy template remote
│   ├── shared_sync.py      Pull official starters and protect local edits
│   ├── templates.py        Template management, version history, bundled reconciliation
│   └── workflows.py        Workflow manifests: the home for process topology
├── integrations/
│   ├── espanso.py          Espanso YAML output, generated triggers, remote-desktop config
│   ├── orchestratr.py      orchestratr manifest and status
│   └── validate.py         Espanso config validation rules
└── ui/
    ├── commands_popup.py   Lightweight commands popup launched by :coms
    ├── main_window.py      Main GUI window and layout
    ├── packet_dialog.py    Handoff-packet dialog: preview, explicit save, reopen
    ├── template_browser.py Template browser widget
    ├── template_editor.py  Inline template editor with YAML/output preview
    ├── theme.py            PyQt6 theme configuration (dark/light)
    ├── variable_editor.py  Inline variable editor widget
    └── workflow_diagram.py Workflow diagrams for :coms and the editor window
scripts/
├── deliver.py              Check, publish, merge and reinstall a tested revision
├── sync_discovery.py       Regenerate the :espansr quick help and docs note list
└── verify_prompt_receiver.py  Maintainer-only isolated receiving-model sample and verdicts
templates/                  Bundled starter templates (prompt notes)
└── _meta/workflows/        Bundled workflow manifests
tests/                      pytest suite; conftest.py defaults Qt to offscreen
```

## Conventions

- Python `snake_case` for functions and variables, `PascalCase` for classes
- Line length: 100 characters (configured in `pyproject.toml`)
- Every public function has a docstring
- No dead code — remove unused imports, variables, and functions
- Explicit error handling over silent failures

## Test Isolation

Autouse fixtures in `tests/conftest.py` keep the suite away from the developer's
machine: the config directory (`APPDATA` and `XDG_CONFIG_HOME`) points at a
per-test temporary directory, the command shim helpers and Espanso restarts
are stubbed. Template remotes are only used in explicit legacy operations. A test that must
exercise the real shim helpers opts out with the `real_command_shim` marker.
`templates/_versions/` is created only when a version is written and is
gitignored. Dedicated files cover bundled-note invariants
(`tests/test_bundled_invariants.py`), CLI error paths
(`tests/test_cli_paths.py`), GUI paths (`tests/test_gui_coverage.py`), and an
Espanso YAML round-trip of every bundled note
(`tests/test_espanso_roundtrip.py`).

## Testing Conventions

- Tests live in `/tests/` using `test_*.py` naming
- Write tests before implementation (TDD)
- Each acceptance criterion gets at least one test
- For UI tests, use `pytest-qt` with deterministic widget-level assertions
- Tests must be deterministic — no flaky tests

## CI Pipeline

The CI pipeline (GitHub Actions) runs on pushes to `main` and on pull requests
targeting `main`:

- **Ruff** lint check
- **Black** format check
- **pytest** across Python 3.11, 3.12, 3.13 on Linux
- **Windows job** (`ci-windows`) and **macOS job** (`ci-macos`, Apple Silicon) — the same checks with Python 3.12
- **Discovery and workflow checks** — `python scripts/sync_discovery.py --check` and `espansr workflows validate` in every job
- **Installer and runtime canaries** — `scripts/verify_install.py` and `scripts/verify_espanso_runtime.py` on Linux (Python 3.12), Windows, and macOS; see [VERIFY.md](VERIFY.md) for what they do and do not prove

The Linux matrix runs with `fail-fast: false`, so one Python version's failure
still reports the others. Qt runs offscreen in CI, so no job types into a real
desktop, opens a real window, or connects over RDP or RustDesk.
