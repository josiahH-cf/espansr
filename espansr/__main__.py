"""CLI entry point for espansr.

Commands:
    publish  — Publish local templates to Espanso output
    pull     — Pull remote templates and refresh Espanso output
    push     — Push local templates to the configured remote
    starters — Check or apply bundled starter templates
    retire   — Back up and delete a local template, then refresh Espanso output
    remote   — Manage remote configuration
    refresh  — Reinstall espansr in place via the OS-appropriate installer
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Optional

from espansr.core.atomic import atomic_copy
from espansr.core.cli_color import fail, ok, warn
from espansr.core.config import get_config_dir, get_templates_dir
from espansr.core.packets import get_packets_dir
from espansr.core.platform import get_platform
from espansr.integrations.espanso import (
    _get_candidate_paths,
    clean_stale_espanso_files,
    generate_commands_popup_file,
    generate_launcher_file,
    generate_sync_file,
    get_espanso_config_dir,
)

if TYPE_CHECKING:
    from espansr.core.remote import OutgoingPrivacy

_URL_CREDENTIALS_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://[^\s/@:]+):([^\s/@]+)@")


def _mask_url_credentials(text: str) -> str:
    """Mask the secret in ``scheme://user:secret@host/...`` wherever it appears in ``text``.

    Only printed output is masked; stored URLs are untouched.
    """
    return _URL_CREDENTIALS_RE.sub(r"\1:***@", text or "")


def _harden_console_streams() -> None:
    """Never let an unencodable character crash a command on a legacy console.

    Windows consoles often run with a cp1252/cp437 stdout; ``errors="replace"``
    prints ``?`` for a character the code page lacks instead of raising
    UnicodeEncodeError. The encoding itself is left alone.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError, TypeError, AttributeError):
            pass


def _print_wsl_espanso_remediation() -> None:
    """Print copy/paste-ready WSL steps for missing Espanso dependency."""
    print("WSL2 note: Windows PowerShell and WSL are separate environments.")
    print(
        "If you want a native Windows-hosted espansr install, "
        "run .\\install.ps1 in Windows PowerShell."
    )
    print("WSL2 note: espansr does not install Espanso automatically.")
    print("Recommended: run the wrapper from WSL:")
    print("  espansr wsl-install-espanso")
    print("Or run manually in Windows PowerShell:")
    print(
        "  winget install --id Espanso.Espanso -e "
        "--accept-package-agreements --accept-source-agreements"
    )
    print("  espanso start")
    print("Then re-check from WSL:")
    print("  espansr doctor")


def _print_wsl_install_action_required() -> None:
    """Print minimal checklist when wrapper cannot verify a complete install."""
    print("Action required in Windows:")
    print("  1. If installer UI opened, complete the Espanso .exe wizard")
    print("  2. Open a new PowerShell window")
    print("  3. Run: espanso start")
    print("  4. Return to WSL and run: espansr doctor")


def cmd_wsl_install_espanso(args) -> int:
    """Install and start Espanso on Windows host from WSL.

    This command is WSL2-only. It uses the shared Windows runtime installer,
    then attempts to start Espanso using known executable locations to handle
    PATH/session lag after install. It manages Windows-side Espanso only;
    Windows PowerShell and WSL remain separate espansr environments.
    """
    if get_platform() != "wsl2":
        print(fail("wsl-install-espanso is only supported when running inside WSL2"))
        return 1

    from importlib.resources import files

    runtime_script = files("espansr").joinpath("resources/espanso_runtime.ps1").read_text("utf-8")
    script = runtime_script + r"""
$ErrorActionPreference = 'Continue'

$espansoExe = Ensure-EspansoRuntime
$version = Get-EspansoRuntimeVersion -Executable $espansoExe

if (-not $version -or $version -lt $EspansoMinimumVersion) {
    Write-Host "ACTION_REQUIRED: Espanso 2.4.1+ installation/upgrade could not be verified."
    exit 2
}

$startOk = $true
try {
    & $espansoExe start
    if ($LASTEXITCODE -ne 0) { $startOk = $false }
} catch {
    $startOk = $false
}

$configCandidates = @(
    "$Env:APPDATA\espanso",
    "$Env:USERPROFILE\.config\espanso"
)
$configDetected = $false
foreach ($cfg in $configCandidates) {
    if (Test-Path $cfg) {
        $configDetected = $true
        break
    }
}

if (-not $startOk -or -not $configDetected) {
    Write-Host "ACTION_REQUIRED: Install may be partial; startup/config verification did not pass."
    if (-not $configDetected) {
        Write-Host "Espanso config directory was not detected yet."
    }
    exit 2
}

& $espansoExe status
if ($LASTEXITCODE -ne 0) { exit 2 }
exit 0
"""

    print("Running Windows-side Espanso install/start from WSL...")
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        text=True,
        check=False,
    )

    if completed.returncode == 0:
        print(ok("Espanso install/start wrapper completed with verification"))
        print("Next: run `espansr setup`, then `espansr doctor` from WSL")
        return 0

    if completed.returncode == 2:
        print(warn("Espanso install wrapper finished with ACTION REQUIRED."))
        _print_wsl_install_action_required()
        return 1

    print(fail(f"PowerShell wrapper failed with exit code {completed.returncode}"))
    return 1


def _auto_pull_if_configured() -> None:
    """Run auto-pull silently if a remote is configured."""
    try:
        from espansr.core.remote import RemoteManager

        rm = RemoteManager()
        rm.auto_pull()
    except Exception:
        pass  # auto-pull failures are non-blocking


def cmd_publish(args) -> int:
    """Publish local triggered templates to Espanso output."""
    from espansr.integrations.espanso import sync_to_espanso

    dry_run = getattr(args, "dry_run", False) if args else False
    success = sync_to_espanso(
        dry_run=dry_run,
        update_bundled=True,
        bundled_dir=_get_bundled_dir(),
    )
    return 0 if success else 1


def _get_bundled_dir() -> Path:
    """Return the path to the bundled templates directory.

    Prefers the repo-level ``templates/`` directory (editable installs).
    Falls back to ``importlib.resources`` for non-editable installs.
    """
    from espansr.core.templates import get_bundled_templates_dir

    return get_bundled_templates_dir(__file__)


def cmd_setup(args) -> int:
    """Run post-install setup: copy templates, detect Espanso, sync, and generate launcher.

    With ``--strict``, returns 1 if Espanso config is not detected.
    With ``--dry-run``, previews actions without making changes.
    With ``--verbose``, prints per-file detail during template copy.
    After copying templates, validates each one and prints any issues.
    When Espanso is detected, also performs an initial sync so bundled
    triggers become available without a separate manual sync step.
    """
    from espansr.core.templates import (
        TemplateManager,
        describe_skipped_preserved,
        preserved_starters,
        private_template_triggers,
        starter_trigger_is_kept,
    )
    from espansr.integrations.validate import validate_template

    strict = getattr(args, "strict", False) if args else False
    dry_run = getattr(args, "dry_run", False) if args else False
    verbose = getattr(args, "verbose", False) if args else False

    get_config_dir()  # ensure config dir exists
    templates_dir = get_templates_dir()

    # ── Copy bundled templates (no-overwrite) ─────────────────────────────
    bundled_dir = _get_bundled_dir()
    if not bundled_dir.is_dir():
        print(fail(f"Bundled templates: not found at {bundled_dir}"))
        print("Setup cannot continue because starter templates could not be located.")
        return 1

    bundled_templates = sorted(bundled_dir.glob("*.json"))
    if not bundled_templates:
        print(fail(f"Bundled templates: no JSON templates found at {bundled_dir}"))
        print("Setup cannot continue because starter templates could not be located.")
        return 1

    espanso_dir = get_espanso_config_dir()
    projected = False
    if not dry_run and espanso_dir and (templates_dir / "_meta/capabilities.json").exists():
        # Qualify the complete prospective catalog before even seeding new
        # starters in an installed generation or regenerating command menus.
        from espansr.core.catalog_update import project_catalog

        report, result = project_catalog(bundled_dir, templates_dir)
        if report.errors or result.skipped_invalid:
            for error in report.errors:
                print(fail(error))
            if result.skipped_invalid:
                print(fail("Invalid local starter. Check espansr starters before refreshing."))
            return 1
        for line in describe_skipped_preserved(report):
            print(line)
        projected = True

    copied = 0
    existing = 0
    if not dry_run:
        templates_dir.mkdir(parents=True, exist_ok=True)
    # Existing private or preserved trigger owners must not get a bundled twin.
    try:
        preserved = preserved_starters(templates_dir)
    except ValueError as exc:
        print(fail(str(exc)))
        return 1
    private_triggers = set(private_template_triggers(templates_dir))
    kept_triggers = private_triggers | {trigger for trigger in preserved.values() if trigger}
    for src in bundled_templates:
        dest = templates_dir / src.name
        if dest.exists():
            existing += 1
            if verbose or dry_run:
                print(f"  {src.name}: skipped (already exists)")
        elif starter_trigger_is_kept(src, kept_triggers):
            existing += 1
            if verbose or dry_run:
                owner = (
                    "your local-only template"
                    if starter_trigger_is_kept(src, private_triggers)
                    else "a preserved live template"
                )
                print(f"  {src.name}: skipped (its trigger belongs to {owner})")
        else:
            if dry_run:
                if verbose:
                    print(f"  {src.name}: would copy")
                copied += 1
            else:
                atomic_copy(src, dest)
                copied += 1
                if verbose:
                    print(f"  {src.name}: copied")

    prefix = "[dry-run] " if dry_run else ""
    if dry_run:
        if copied:
            print(f"{prefix}Would copy {copied} bundled template(s) to {templates_dir}")
        else:
            print(f"{prefix}Templates: {templates_dir} ({existing} existing, no changes)")
    elif copied:
        print(f"Templates: copied {copied} bundled template(s) to {templates_dir}")
    else:
        print(f"Templates: {templates_dir} ({existing} existing, no changes)")

    # ── Validate copied templates ─────────────────────────────────────────
    if not dry_run:
        mgr = TemplateManager(templates_dir=templates_dir)
        all_warnings = []
        for template in mgr.iter_with_triggers():
            all_warnings.extend(validate_template(template))

        errors = [w for w in all_warnings if w.severity == "error"]
        non_errors = [w for w in all_warnings if w.severity != "error"]

        for w in non_errors:
            print(f"Validation: Warning [{w.template_name}]: {w.message}")
        for w in errors:
            print(f"Validation: Error [{w.template_name}]: {w.message}")
        if not all_warnings:
            print("Validation: all templates valid")

    # ── Espanso detection and launcher ────────────────────────────────────
    espanso_found = bool(espanso_dir)
    espanso_setup_failed = False
    if espanso_dir:
        if dry_run:
            print(f"[dry-run] Would detect Espanso config: {espanso_dir}")
            print("[dry-run] Would generate launcher")
            print("[dry-run] Would generate commands popup")
            print("[dry-run] Would generate sync trigger")
            print("[dry-run] Would publish templates to Espanso")
        else:
            from espansr.core.usage import enable_native_stats
            from espansr.integrations.espanso import sync_to_espanso

            if enable_native_stats(espanso_dir):
                print("Local usage: enabled native Espanso statistics")

            clean_stale_espanso_files()
            generated = {
                "Launcher": generate_launcher_file(),
                "Commands popup": generate_commands_popup_file(),
                "Sync trigger": generate_sync_file(),
            }
            print(f"Espanso config: {espanso_dir}")
            for label, written in generated.items():
                if written:
                    print(f"{label}: generated")
                else:
                    print(
                        f"{label}: failed (could not write the Espanso match file; "
                        "check permissions on the match directory and rerun 'espansr setup')"
                    )
            if not all(generated.values()):
                espanso_setup_failed = True
            if not sync_to_espanso(update_bundled=not projected, bundled_dir=bundled_dir):
                print("Publish: failed — run 'espansr publish' after resolving the issues above")
                espanso_setup_failed = True
    else:
        plat = get_platform()
        if plat == "wsl2":
            print(
                "Espanso config: not found — install Espanso on Windows "
                "(https://espanso.org), then run 'espanso start' from PowerShell"
            )
            _print_wsl_espanso_remediation()
        else:
            print(
                "Espanso config: not found — install Espanso "
                "(https://espanso.org), then run 'espanso start' to initialize"
            )
        print("Launcher: skipped (no Espanso config)")
        print("Commands popup: skipped (no Espanso config)")
        print("Sync trigger: skipped (no Espanso config)")

    # ── orchestratr manifest ──────────────────────────────────────────────
    from espansr.integrations.orchestratr import (
        generate_manifest,
        manifest_needs_update,
        resolve_orchestratr_apps_dir,
    )

    apps_dir = resolve_orchestratr_apps_dir()

    if dry_run:
        if apps_dir is not None:
            manifest_path = apps_dir / "espansr.yml"
            print(f"[dry-run] Would write orchestratr manifest to {manifest_path}")
        else:
            print("[dry-run] orchestratr not found — would skip app registration")
    elif apps_dir is not None:
        if manifest_needs_update(apps_dir):
            manifest_path = generate_manifest(apps_dir)
            print(f"Registered with orchestratr at {manifest_path}")
        else:
            print("orchestratr manifest: up to date")

        # Clean up old manifest in espansr config dir (legacy location)
        config_dir_path = get_config_dir()
        old_manifest = config_dir_path / "orchestratr.yml"
        if old_manifest.exists():
            old_manifest.unlink()
            print(f"  Cleaned up old manifest at {old_manifest}")
    else:
        print("orchestratr not found — skipping app registration")

    # ── Command shim (PATH-visible `espansr` for all shells/sessions) ─────
    from espansr.core.platform import (
        ensure_command_shim,
        get_user_bin_dir,
        is_user_bin_on_path,
    )

    force_shim = getattr(args, "force_shim", False) if args else False
    if dry_run:
        user_bin = get_user_bin_dir()
        print(f"[dry-run] Would ensure command shim under {user_bin}")
    else:
        shim = ensure_command_shim(force=force_shim)
        if shim.status in ("created", "updated"):
            print(f"Command shim: {shim.status} ({shim.message})")
        elif shim.status == "unchanged":
            print(f"Command shim: up to date ({shim.path})")
        elif shim.status == "conflict":
            print(warn(f"Command shim: {shim.message}"))
        elif shim.status == "skipped":
            print(f"Command shim: {shim.message}")
        else:
            print(warn(f"Command shim: {shim.message}"))

        # PATH visibility hint (POSIX only; on Windows install.ps1 manages PATH).
        if get_platform() != "windows" and shim.status not in ("unavailable",):
            user_bin = get_user_bin_dir()
            if not is_user_bin_on_path(user_bin):
                print(
                    f"Command shim: note — {user_bin} is not on PATH; "
                    "add it in your shell profile (Debian/Ubuntu/Fedora "
                    "include it from ~/.profile by default) and open a "
                    "new login shell"
                )

    if strict and not espanso_found:
        return 1
    if espanso_setup_failed:
        # Espanso is present but its files could not be generated or published:
        # the install is not usable yet, so the installer must not report success.
        return 1
    return 0


def _print_bundled_report(report, verbose: bool = False) -> None:
    """Print a human-readable bundled-template drift report."""
    from espansr.core.templates import describe_skipped_preserved

    status_lines = {
        "up_to_date": "up to date",
        "missing_local": "missing locally",
        "changed_local": "local copy differs from bundled",
        "renamed_local": "old bundled starter will be migrated",
        "retired_local": "old bundled starter will be retired",
        "invalid_local": "local copy is invalid JSON",
    }

    for entry in report.entries:
        if entry.status == "up_to_date" and not verbose:
            continue
        line = status_lines.get(entry.status, entry.status)
        if entry.detail:
            print(f"  {entry.filename}: {line} ({entry.detail})")
        else:
            print(f"  {entry.filename}: {line}")

    if report.preserved:
        print(f"Bundled starters selected for preservation: {len(report.preserved)}")
    for line in describe_skipped_preserved(report):
        print(line)
    if report.unbundled:
        print("Your own templates (not bundled), preserved:")
        for path in report.unbundled:
            print(f"  {path.name}")


def cmd_sync_bundled(args) -> int:
    """Check or apply bundled template updates to the live template store."""
    from espansr.core.templates import (
        TemplateManager,
        apply_bundled_template_report,
        build_bundled_template_report,
    )

    adopt = list(getattr(args, "adopt", None) or []) if args else []
    if adopt and getattr(args, "check", False):
        print(fail("--adopt applies the bundled version; it cannot be combined with --check"))
        return 2
    # Adopting a preserved starter's skipped update is an apply the user asked for by name.
    apply = (getattr(args, "apply", False) if args else False) or bool(adopt)
    dry_run = getattr(args, "dry_run", False) if args else False
    force = getattr(args, "force", False) if args else False
    verbose = getattr(args, "verbose", False) if args else False

    if force and not apply:
        print(fail("--force requires --apply"))
        return 2

    templates_dir = get_templates_dir()
    report = build_bundled_template_report(
        templates_dir=templates_dir,
        bundled_dir=_get_bundled_dir(),
        adopt=adopt,
    )

    if report.errors:
        for error in report.errors:
            print(fail(error))
        return 2

    missing = sum(1 for entry in report.entries if entry.status == "missing_local")
    changed = sum(1 for entry in report.entries if entry.status == "changed_local")
    renamed = sum(1 for entry in report.entries if entry.status == "renamed_local")
    retired = sum(1 for entry in report.entries if entry.status == "retired_local")
    invalid = sum(1 for entry in report.entries if entry.status == "invalid_local")
    up_to_date = sum(1 for entry in report.entries if entry.status == "up_to_date")

    print(
        "Bundled templates: "
        f"{up_to_date} up to date, {missing} missing locally, "
        f"{changed} changed locally, {renamed} renamed starter(s), "
        f"{retired} retired starter(s), "
        f"{invalid} invalid locally"
    )
    _print_bundled_report(report, verbose=verbose)

    if not apply:
        if report.has_drift():
            return 1
        print(ok("Bundled templates are already in sync."))
        return 0

    adopting = {
        entry.filename
        for entry in report.entries
        if entry.filename in report.adopted and entry.status == "changed_local"
    }

    if not dry_run and (templates_dir / "_meta/capabilities.json").exists():
        from espansr.core.catalog_update import project_catalog

        report, result = project_catalog(
            _get_bundled_dir(), templates_dir, force=force, adopt=adopt
        )
        if report.errors:
            for error in report.errors:
                print(fail(error))
            return 2
    else:
        result = apply_bundled_template_report(
            report,
            manager=TemplateManager(templates_dir=templates_dir),
            dry_run=dry_run,
            force_invalid_local=force,
        )

    if result.copied or result.updated or result.migrated or result.retired or result.forced:
        prefix = "[dry-run] " if dry_run else ""
        print(
            f"{prefix}Bundled sync: "
            f"{result.copied} copied, {result.updated} updated, "
            f"{result.migrated} migrated, {result.retired} retired, "
            f"{result.forced} forced"
        )
    else:
        if dry_run:
            print("[dry-run] Bundled sync: no bundled changes to apply")
        else:
            print("Bundled sync: no bundled changes to apply")

    if result.skipped_invalid:
        if force:
            print(warn("Some invalid local template(s) could not be backed up and were skipped:"))
        else:
            print(warn("Skipped invalid local template(s); use --apply --force to replace them:"))
        for entry in result.skipped_invalid:
            print(f"  {entry.filename}")
        return 1

    if adopt and not dry_run:
        for name in sorted(set(adopt)):
            if name not in adopting:
                print(f"{name} already matches the bundled version; nothing to adopt.")
                continue
            print(
                ok(
                    f"Adopted the bundled {name}. Your previous copy is in "
                    f"{templates_dir / '_versions' / Path(name).stem}. It stays in "
                    "preserved-starters.json, so later bundled updates to it are skipped "
                    "and reported again."
                )
            )
        if adopting:
            print("Run espansr publish to update Espanso with it.")

    return 0


def cmd_status(args) -> int:
    """Show the Espanso config path and binary location.

    Exit code 1 when no Espanso config directory can be found; a missing
    binary alone is only a warning (exit 0). With ``--json``, outputs
    machine-readable JSON status for orchestratr health checks instead of
    human-readable text.
    """
    if getattr(args, "json", False):
        from espansr.integrations.orchestratr import get_status_json

        print(get_status_json())
        return 0

    exit_code = 0
    config_dir = get_espanso_config_dir()
    if config_dir:
        print(ok(f"Espanso config: {config_dir}"))
    else:
        exit_code = 1
        platform = get_platform()
        if platform == "wsl2":
            print(
                fail(
                    "Espanso config: not found \u2014 install Espanso on Windows"
                    " (https://espanso.org), then run 'espanso start' from PowerShell"
                )
            )
            _print_wsl_espanso_remediation()
        else:
            print(
                fail(
                    "Espanso config: not found \u2014 install Espanso"
                    " (https://espanso.org), then run 'espanso start' to initialize"
                )
            )

    # Check for native binary
    espanso_bin = shutil.which("espanso")
    if espanso_bin:
        print(ok(f"Espanso binary: {espanso_bin}"))
        return exit_code

    # WSL2: Espanso runs on the Windows side
    if get_platform() == "wsl2":
        print(warn("Espanso binary: Windows host (WSL2 — use PowerShell to manage)"))
    else:
        print(warn("Espanso binary: not found"))

    return exit_code


def cmd_list(args) -> int:
    """List templates that have triggers defined."""
    from espansr.core.templates import get_template_manager

    _auto_pull_if_configured()
    manager = get_template_manager()
    triggered = list(manager.iter_with_triggers())

    if not triggered:
        print("No templates with triggers found.")
        print("Add a 'trigger' field (e.g. ':foo') to a template JSON to include it in sync.")
        return 0

    print(f"{'TRIGGER':<22} TEMPLATE NAME")
    print("-" * 60)
    for t in triggered:
        print(f"  {t.trigger:<20} {t.name}{'  (local only)' if t.local_only else ''}")

    return 0


def cmd_validate(args) -> int:
    """Validate templates for Espanso compatibility."""
    from espansr.integrations.validate import validate_all

    _auto_pull_if_configured()
    warnings = validate_all()
    errors = [w for w in warnings if w.severity == "error"]
    non_errors = [w for w in warnings if w.severity != "error"]

    for w in non_errors:
        print(warn(f"[{w.template_name}]: {w.message}"))
    for w in errors:
        print(fail(f"[{w.template_name}]: {w.message}"))

    if not warnings:
        print(ok("All templates valid."))

    return 1 if errors else 0


def cmd_import(args) -> int:
    """Import template JSON file(s) from an external path."""
    from pathlib import Path

    from espansr.core.templates import import_template, import_templates

    target = Path(args.path)

    if target.is_dir():
        summary = import_templates(target)
        if summary.error:
            print(f"Error: {summary.error}")
            return 1
        print(f"Imported {summary.succeeded} template(s), {summary.failed} failed.")
        for r in summary.results:
            if r.template:
                suffix = " (renamed)" if r.renamed else ""
                print(f"  + {r.template.name}{suffix}")
            elif r.error:
                print(f"  ! {r.error}")
        return 1 if summary.failed and summary.succeeded == 0 else 0

    if target.is_file():
        result = import_template(target)
        if result.template:
            suffix = " (renamed)" if result.renamed else ""
            print(f"Imported 1 template: {result.template.name}{suffix}")
            return 0
        else:
            print(f"Error: {result.error}")
            return 1

    print(f"Error: path not found: {target}")
    return 1


@dataclass(frozen=True)
class _RetireMatch:
    """A resolved retire target."""

    path: Path
    template: object | None
    matched_by: str


def _iter_live_template_paths(templates_dir: Path) -> list[Path]:
    """Return live template JSON paths, excluding version/history metadata."""
    if not templates_dir.exists():
        return []
    return [
        path
        for path in sorted(templates_dir.glob("**/*.json"))
        if "_versions" not in path.parts and "_meta" not in path.parts
    ]


def _relative_template_path(path: Path, templates_dir: Path) -> str:
    """Return a user-facing template path relative to the live template root."""
    try:
        return path.relative_to(templates_dir).as_posix()
    except ValueError:
        return path.name


def _resolve_retire_target(manager, target: str) -> list[_RetireMatch]:
    """Resolve a retire target by exact trigger, filename/path, or template name."""
    normalized = target.strip()
    normalized_path = normalized.replace("\\", "/")
    templates_dir = manager.templates_dir
    matches: list[_RetireMatch] = []
    seen_paths: set[Path] = set()

    def add(path: Path, template: object | None, matched_by: str) -> None:
        resolved = path.resolve()
        if resolved in seen_paths:
            return
        seen_paths.add(resolved)
        matches.append(_RetireMatch(path=path, template=template, matched_by=matched_by))

    for path in _iter_live_template_paths(templates_dir):
        relative = _relative_template_path(path, templates_dir)
        if path.name == normalized or relative == normalized_path:
            add(path, manager.load(path), "filename")

    for template in manager.list_all():
        path = getattr(template, "_path", None)
        if path is None:
            continue
        if getattr(template, "trigger", "") == normalized:
            add(path, template, "trigger")
        elif getattr(template, "name", "") == normalized:
            add(path, template, "name")

    return matches


def _describe_retire_match(match: _RetireMatch, templates_dir: Path) -> str:
    """Return concise detail for retire command output."""
    path = _relative_template_path(match.path, templates_dir)
    template = match.template
    if template is None:
        return f"{path} (matched by {match.matched_by})"

    name = getattr(template, "name", path)
    trigger = getattr(template, "trigger", "")
    if trigger:
        return f"{name} [{trigger}] at {path} (matched by {match.matched_by})"
    return f"{name} at {path} (matched by {match.matched_by})"


def cmd_retire(args) -> int:
    """Back up and delete a live template, then refresh Espanso output."""
    from espansr.core.templates import TemplateManager
    from espansr.integrations.espanso import sync_to_espanso

    target = getattr(args, "target", "").strip()
    dry_run = getattr(args, "dry_run", False)
    if not target:
        print(fail("retire requires a trigger, filename, path, or template name"))
        return 2

    templates_dir = get_templates_dir()
    manager = TemplateManager(templates_dir=templates_dir)
    matches = _resolve_retire_target(manager, target)

    if not matches:
        print(fail(f"No template found for retire target: {target}"))
        return 1

    if len(matches) > 1:
        print(fail(f"Retire target is ambiguous: {target}"))
        for match in matches:
            print(f"  {_describe_retire_match(match, templates_dir)}")
        print("Use an exact relative path or filename.")
        return 2

    match = matches[0]
    description = _describe_retire_match(match, templates_dir)

    if dry_run:
        print(f"[dry-run] Would back up and delete {description}")
        print("[dry-run] Would publish templates to Espanso")
        return 0

    if match.template is not None:
        if not manager.delete(match.template, note="Backup before retire"):
            print(fail(f"Could not retire {description}"))
            return 1
    else:
        backup_path = manager.backup_raw_file(match.path, label="retire-backup")
        if backup_path is None:
            print(fail(f"Could not back up {description}"))
            return 1
        try:
            match.path.unlink()
        except OSError as exc:
            print(fail(f"Could not delete {description}: {exc}"))
            return 1

    print(ok(f"Retired {description}"))
    if sync_to_espanso(update_bundled=False):
        print(ok("Espanso output refreshed."))
        return 0

    print(fail("Template retired, but Espanso output refresh failed. Run 'espansr publish'."))
    return 1


def cmd_doctor(args) -> int:
    """Run diagnostic health checks and print a consolidated report.

    Checks Python version, config dir, templates, Espanso config,
    Espanso binary, launcher file, and template validation.
    Returns 0 if no checks fail, 1 if any check is [FAIL].
    """
    _auto_pull_if_configured()
    from espansr.core.templates import get_template_manager
    from espansr.integrations.espanso import get_match_dir
    from espansr.integrations.validate import validate_all

    has_fail = False

    def _ok(msg: str) -> None:
        print(ok(msg))

    def _warn(msg: str) -> None:
        print(warn(msg))

    def _fail(msg: str) -> None:
        nonlocal has_fail
        has_fail = True
        print(fail(msg))

    # 1. Python version
    ver = sys.version_info
    if ver >= (3, 11):
        _ok(f"Python {ver.major}.{ver.minor}.{ver.micro}")
    else:
        _fail(f"Python {ver.major}.{ver.minor}.{ver.micro} (3.11+ required)")

    # 2. espansr config dir
    config_dir = get_config_dir()
    if config_dir.is_dir():
        _ok(f"Config dir: {config_dir}")
    else:
        _fail(f"Config dir not found: {config_dir}")

    # 3. Templates found
    manager = get_template_manager()
    triggered = list(manager.iter_with_triggers())
    if triggered:
        _ok(f"Templates: {len(triggered)} with triggers")
    else:
        _fail("No templates with triggers found")

    # 4. Espanso config detected
    espanso_dir = get_espanso_config_dir()
    if espanso_dir:
        _ok(f"Espanso config: {espanso_dir}")
    else:
        _fail("Espanso config: not found")
        if get_platform() == "wsl2":
            _warn("WSL2 dependency: Espanso must be installed and started on Windows")

    # 5. Espanso binary
    espanso_bin = shutil.which("espanso")
    platform = get_platform()
    if espanso_bin:
        _ok(f"Espanso binary: {espanso_bin}")
    elif platform == "wsl2":
        _ok("Espanso binary: Windows host (WSL2)")
        # Only suggest remediation when Windows-side Espanso config is not detected.
        if not espanso_dir:
            _warn("WSL2 remediation: run 'espanso start' in PowerShell, then 'espansr doctor'")
    else:
        _fail("Espanso binary: not found")

    # 5b. WSL candidate conflict visibility
    if platform == "wsl2":
        existing_candidates = []
        for p in _get_candidate_paths():
            try:
                if p.exists():
                    existing_candidates.append(p)
            except PermissionError:
                _warn(f"Skipping unreadable candidate path: {p}")
            except OSError as exc:
                _warn(f"Skipping candidate path due to OS error ({exc}): {p}")
        if espanso_dir:
            _ok(f"Canonical Espanso path: {espanso_dir}")
        if len(existing_candidates) > 1:
            _warn("Conflict risk: multiple Espanso candidate paths detected")
            for candidate in existing_candidates:
                if candidate != espanso_dir:
                    _warn(f"  Non-canonical candidate: {candidate}")
            _warn("Recommendation: keep one active config path and rerun 'espansr doctor'")

    # 6. Launcher file
    match_dir = get_match_dir()
    if match_dir and (match_dir / "espansr-launcher.yml").exists():
        _ok("Launcher: espansr-launcher.yml present")
    else:
        _fail("Launcher: espansr-launcher.yml not found")

    # 6b. Commands popup file
    if match_dir and (match_dir / "espansr-commands.yml").exists():
        _ok("Commands popup: espansr-commands.yml present")
    else:
        _fail("Commands popup: espansr-commands.yml not found")

    # 6c. Command availability — PATH-visible `espansr` shim. Non-blocking:
    # always warn-only so doctor exit-code semantics for existing checks are
    # preserved. Surfaces the same failure mode that RDP/RustDesk-spawned
    # non-interactive shells hit when only a shell alias exists.
    from espansr.core.platform import (
        ensure_command_shim,
        get_user_bin_dir,
        is_user_bin_on_path,
    )

    user_bin = get_user_bin_dir()
    # Probe without mutating: re-check current state via a dry inspect. On
    # Windows install.ps1 writes an `espansr.cmd` launcher into the user bin dir.
    shim_path = user_bin / ("espansr.cmd" if platform == "windows" else "espansr")
    if shim_path.exists() or shim_path.is_symlink():
        _ok(f"Command availability: shim present at {shim_path}")
    else:
        # Try to create it if missing — repairs the common case where the
        # user installed before the shim existed.
        result = ensure_command_shim()
        if result.status in ("created", "updated", "unchanged"):
            _ok(f"Command availability: {result.message}")
        elif result.status == "conflict":
            _warn(f"Command availability: {result.message}")
            _warn("Run 'espansr setup --force-shim' to repair")
        else:
            _warn(f"Command availability: {result.message}")

    if not is_user_bin_on_path(user_bin):
        _warn(
            f"Command availability: {user_bin} is not on PATH for this process; "
            "open a new login shell or add it to your shell profile"
        )

    # 6d. Espanso independence (native Windows). Warn-only: a daemon inside
    # another program's job object stops, with every trigger, when that program
    # closes; one that is not running expands nothing.
    if platform == "windows":
        from espansr.integrations.espanso import espanso_job_membership

        membership = espanso_job_membership()
        if membership == {}:
            _warn("Espanso process: not running; run 'espansr publish' to start it")
        elif membership and any(membership.values()):
            _warn(
                "Espanso process: running inside another program's process group and "
                "will stop when that program closes; run 'espansr publish' to restart "
                "it independently"
            )
        elif membership and all(in_job is False for in_job in membership.values()):
            _ok("Espanso process: running independently")

    # 6e. The clipboard restore saved in default.yml. Warn-only: prompts paste
    # through the clipboard. This is the configured default, not observed
    # behavior: doctor cannot see whether the running Espanso loaded it (6d only
    # says whether a process runs), an app-specific config that overrides it,
    # or what an actual expansion does.
    if espanso_dir:
        from espansr.integrations.espanso import (
            describe_saved_restore,
            get_clipboard_restore_behavior,
        )

        clipboard = get_clipboard_restore_behavior(espanso_dir)
        if clipboard is not None:
            source = {"host": "Remote paste on", "workstation": "Remote paste off"}.get(
                clipboard["mode"], "Espanso default"
            )
            saved = f"Clipboard restore saved in default.yml: {describe_saved_restore(clipboard)}"
            if not clipboard["restored"] and clipboard["chosen"]:
                _ok(f"{saved} ({source}; chosen on this machine with --restore-delay 0)")
            elif not clipboard["restored"]:
                _warn(
                    f"{saved} ({source}); to have it come back, run "
                    "'espansr configure-remote-desktop --auto --restore-delay 2000'"
                )
            else:
                hint = (
                    "; if prompts paste old clipboard text, run "
                    "'espansr configure-remote-desktop --local'"
                    if clipboard["mode"] is None
                    else ""
                )
                _ok(f"{saved} ({source}; text only, images and files are replaced){hint}")
            print(
                "       Not observed: whether the running Espanso loaded it, app-specific "
                "configs that override it, or what an expansion does."
            )

    # 7. Template validation
    warnings = validate_all()
    errors = [w for w in warnings if w.severity == "error"]
    non_errors = [w for w in warnings if w.severity != "error"]
    if errors:
        _fail(f"Validation: {len(errors)} error(s)")
    elif non_errors:
        _warn(f"Validation: {len(non_errors)} warning(s)")
    else:
        _ok("Validation: all templates valid")

    return 1 if has_fail else 0


def cmd_completions(args) -> int:
    """Print a shell completion script to stdout."""
    from espansr.core.completions import build_bash_completion, build_zsh_completion

    # Build a parser identical to the real one so the script reflects all commands.
    parser = _build_parser()
    if args.shell == "bash":
        print(build_bash_completion(parser))
    elif args.shell == "zsh":
        print(build_zsh_completion(parser))
    return 0


def cmd_gui(args) -> int:
    """Launch the PyQt6 GUI."""
    if getattr(args, "view", "main") == "commands":
        activation = None
        if sys.platform == "win32" and getattr(args, "from_espanso", False):
            from espansr.ui.windows_activation import PopupActivation

            activation = PopupActivation()

        _auto_pull_if_configured()
        from espansr.ui.commands_popup import launch_commands_popup

        if activation is None:
            launch_commands_popup()
        else:
            launch_commands_popup(activation=activation.activate)
        return 0

    _auto_pull_if_configured()
    from espansr.ui.main_window import launch

    launch()
    return 0


def cmd_remote(args) -> int:
    """Manage remote template repository."""
    from espansr.core.remote import GitNotFoundError, RemoteError, RemoteManager

    action = getattr(args, "remote_action", None)
    if not action:
        print("Usage: espansr remote {set,status,remove}")
        return 1

    try:
        rm = RemoteManager()

        if action == "set":
            url = args.url
            rm.set_remote(url)
            print(ok(f"Remote set to {_mask_url_credentials(url)}"))
            return 0

        if action == "status":
            status = rm.status()
            if not status["url"]:
                print("No remote configured. Run: espansr remote set <git-url>")
                return 0
            print(f"Remote URL:  {_mask_url_credentials(status['url'])}")
            if status["last_pull"]:
                print(f"Last pull:   {status['last_pull']}")
            if status["last_push"]:
                print(f"Last push:   {status['last_push']}")
            if status["dirty"]:
                print(f"Modified:    {', '.join(status['dirty'])}")
            else:
                print("Modified:    (clean)")
            return 0

        if action == "remove":
            rm.remove_remote()
            print(ok("Remote removed. Local templates preserved."))
            return 0

    except GitNotFoundError as exc:
        print(fail(str(exc)))
        return 1
    except RemoteError as exc:
        print(fail(_mask_url_credentials(str(exc))))
        return 1

    return 1


def cmd_pull(args) -> int:
    """Pull remote templates and refresh Espanso output."""
    from espansr.core.remote import (
        GitNotFoundError,
        RemoteConflictError,
        RemoteError,
        RemoteManager,
    )
    from espansr.integrations.espanso import sync_to_espanso

    try:
        rm = RemoteManager()
        templates = getattr(args, "template", None)
        if templates:
            rm.pull_templates(templates)
            if rm.pulled:
                names = ", ".join(rm.pulled)
                print(ok(f"Pulled {len(rm.pulled)} template(s) from remote: {names}"))
            for path in rm.skipped_local_only:
                print(
                    warn(
                        f"Not pulled: {path} is local only here (or espansr cannot tell); your "
                        "copy is unchanged."
                    )
                )
            for path, reason in rm.not_pulled:
                print(warn(f"Not pulled: {path} ({reason})."))
            if not rm.pulled:
                print(warn("No templates were pulled."))
        else:
            outcome = rm.pull_with_result()
            _print_pull_outcome(outcome)

        if sync_to_espanso(update_bundled=False):
            print(ok("Espanso output refreshed."))
            return 0

        print(fail("Pulled remote templates, but Espanso sync failed."))
        return 1
    except RemoteConflictError as exc:
        print(fail(f"Conflict: {exc}"))
        return 1
    except GitNotFoundError as exc:
        print(fail(str(exc)))
        return 1
    except RemoteError as exc:
        print(fail(_mask_url_credentials(str(exc))))
        return 1


def _print_pull_outcome(outcome) -> None:
    """Print a human-readable summary for a pull outcome."""
    if outcome.status == "changed":
        count = len(outcome.changed_files)
        suffix = "file" if count == 1 else "files"
        print(ok(f"Pulled latest templates from remote ({count} {suffix} updated)."))
        if outcome.changed_files:
            changed = ", ".join(outcome.changed_files[:5])
            extra = len(outcome.changed_files) - 5
            if extra > 0:
                changed = f"{changed}, +{extra} more"
            print(f"Updated: {changed}")
        return

    if outcome.status == "up_to_date":
        print(ok("Templates are already up to date."))
        return

    if outcome.status == "empty_remote":
        print(warn("Remote is empty; nothing to pull."))
        return

    print(warn(f"Pull completed with status: {outcome.status}"))


def cmd_push(args) -> int:
    """Push templates to remote."""
    from espansr.core.remote import GitNotFoundError, RemoteError, RemoteManager

    try:
        rm = RemoteManager()
        message = getattr(args, "message", None)
        templates = getattr(args, "template", None)
        if templates:
            rm.push_templates(templates, message=message)
            for name in rm.skipped_local_only:
                print(warn(f"Not pushed: {name} is local only."))
            pushed = len(templates) - len(rm.skipped_local_only)
            print(ok(f"Pushed {pushed} template(s) to remote."))
        else:
            rm.push(message=message)
            print(ok("Pushed templates to remote."))
        return 0
    except GitNotFoundError as exc:
        print(fail(str(exc)))
        return 1
    except RemoteError as exc:
        print(fail(_mask_url_credentials(str(exc))))
        return 1


def cmd_record_install(args) -> int:
    """Record install metadata used by ``espansr refresh``.

    Invoked by ``install.sh`` / ``install.ps1`` after a successful install so
    the ``refresh`` command knows the platform, repository folder, and which
    installer to rerun. Falls back to inferring the repository folder when the
    installer does not pass one.
    """
    from espansr.core.install_meta import (
        get_install_meta_path,
        infer_repo_dir,
        record_install_meta,
    )

    repo_dir = getattr(args, "repo_dir", None) or infer_repo_dir()
    if repo_dir is None:
        print(fail("Could not determine the install directory to record."))
        return 1

    record_install_meta(
        repo_dir,
        installer=getattr(args, "installer", None),
        venv_dir=getattr(args, "venv_dir", None) or "",
    )
    print(ok(f"Recorded install metadata at {get_install_meta_path()}"))
    return 0


def cmd_configure_remote_desktop(args) -> int:
    """Configure Espanso's backend for a machine's role.

    ``--auto`` (used by the default install) keeps existing managed settings,
    including local clipboard tuning, or seeds workstation mode on first use;
    an untouched block from an earlier release gets today's defaults.
    ``--local`` forces workstation mode; plain applies
    remote-desktop host mode; ``--revert`` removes the espansr-managed keys.
    ``--restore-delay MS`` sets when the copied text comes back (0 = never);
    for a file already in that mode it changes only the restore.
    Invoked by ``install.ps1``.

    Exit 0 when default.yml holds the requested settings or was kept on
    purpose, 1 when it could not be read or written (espansr left it as it
    was), 2 for invalid flags. What was saved and whether Espanso restarted are
    reported separately; neither shows what an expansion does.
    """
    from espansr.integrations import espanso

    delay = getattr(args, "restore_delay", None)
    revert = getattr(args, "revert", False)
    if delay is not None and (revert or not 0 <= delay <= espanso.MAX_RESTORE_DELAY_MS):
        reason = "with --revert" if revert else f"outside 0-{espanso.MAX_RESTORE_DELAY_MS} ms"
        print(fail(f"--restore-delay cannot be used {reason}."))
        return 2
    labels = {"host": "remote-desktop host", "workstation": "workstation"}
    tuning = {} if delay is None else {"restore_delay": delay}

    def applied(apply, mode: str, **kwargs):
        espanso.take_config_change()  # report only what this call does
        saved = apply(**kwargs)
        change = espanso.take_config_change()
        if change is None:  # a replacement helper that reports only a bool
            outcome = "saved" if saved else "failed"
            change = espanso.DefaultConfigChange(outcome, mode=mode, changed=bool(saved))
        return change

    def report(change, done: str) -> int:
        if not change.ok:
            if change.path is None:
                reason = change.error or "is Espanso installed and detected?"
                print(fail(f"Could not update Espanso config ({reason})."))
                return 1
            reason = f": {change.error}" if change.error else ""
            print(fail(f"Could not update {change.path}{reason}."))
            print(warn("espansr left the file as it was; no setting changed."))
            return 1
        if revert:
            message = (
                "Reverted espansr's Espanso settings in default.yml"
                if change.changed
                else "No espansr settings to revert in default.yml"
            )
        else:
            settings = f"Espanso {labels.get(change.mode, '')} settings in default.yml"
            restore = espanso.describe_saved_restore(espanso.get_clipboard_restore_behavior())
            message = (
                f"{done} {settings} ({restore})"
                if change.changed
                else f"{settings} already as requested ({restore})"
            )
        print(ok(message))
        if change.reloaded is True:
            print(ok("Espanso restarted after the change and reports running."))
        elif change.reloaded is False:
            print(
                warn(
                    "Espanso did not restart, so espansr cannot confirm it uses the saved "
                    "settings; run 'espanso restart' (from Windows PowerShell on WSL)."
                )
            )
        return 0

    if getattr(args, "auto", False):
        mode = espanso.get_managed_default_config_mode()
        if mode is not None and delay is None:
            change = espanso.upgrade_previous_default_config()
            if change.outcome == "skipped":
                print(ok(f"Kept existing Espanso {labels[mode]} settings (nothing changed)"))
                return 0
            code = report(change, "Updated untouched earlier")
            if code == 0 and change.changed:
                print(
                    "       To keep the prompt on the clipboard instead, run "
                    "'espansr configure-remote-desktop --auto --restore-delay 0'."
                )
            return code
        if mode == "host":
            return report(applied(espanso.apply_remote_desktop_config, mode, **tuning), "Saved")
        return report(applied(espanso.apply_workstation_config, "workstation", **tuning), "Saved")

    if getattr(args, "local", False):
        return report(applied(espanso.apply_workstation_config, "workstation", **tuning), "Saved")

    change = applied(espanso.apply_remote_desktop_config, "host", revert=revert, **tuning)
    return report(change, "Saved")


def _refresh_command(platform: str, script_path: Path) -> list[str]:
    """Build the argv that reruns the installer for ``platform``."""
    if platform == "windows":
        return [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ]
    return ["bash", str(script_path)]


def _open_install_folder(folder: Path) -> None:
    """Best-effort open of the install folder in the OS file manager."""
    platform = get_platform()
    if platform == "windows":
        opener = ["explorer", str(folder)]
    elif platform == "macos":
        opener = ["open", str(folder)]
    else:
        opener = ["xdg-open", str(folder)]
    try:
        subprocess.run(opener, check=False)
    except OSError:
        print(warn(f"Could not open the install folder automatically: {folder}"))


# Balloon notification shown for a few seconds from the Windows tray; a
# NotifyIcon never blocks (no modal dialog) and the helper process exits on its own.
_WINDOWS_TOAST_SCRIPT = """
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Visible = $true
$icon.ShowBalloonTip(4000, 'espansr', 'ok', [System.Windows.Forms.ToolTipIcon]::Info)
Start-Sleep -Seconds 5
$icon.Visible = $false
$icon.Dispose()
"""


def _notify_refresh_ok() -> None:
    """Show a small 'ok' notification that the reinstall completed."""
    print(ok("ok"))
    platform = get_platform()
    try:
        if platform == "macos":
            subprocess.run(
                ["osascript", "-e", 'display notification "ok" with title "espansr"'],
                check=False,
            )
        elif platform in ("linux", "wsl2"):
            if shutil.which("notify-send"):
                subprocess.run(["notify-send", "espansr", "ok"], check=False)
        elif platform == "windows":
            # Detached so the CLI returns immediately while the balloon shows.
            subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    _WINDOWS_TOAST_SCRIPT,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except Exception:
        pass  # Desktop notifications are best-effort; the console line is the source of truth.


def _resolve_install_target() -> "tuple[Path, str, str] | None":
    """Resolve ``(repo_dir, installer, platform)`` from recorded install metadata.

    Falls back to inferring the repository folder and the platform-default
    installer. Prints the detected OS / install location, and returns None
    (after printing why) when the install location cannot be determined.
    Shared by ``refresh`` and ``sync``.
    """
    from espansr.core.install_meta import (
        infer_repo_dir,
        installer_for_platform,
        load_install_meta,
    )

    platform = get_platform()
    print(ok(f"Detected OS: {platform}"))

    meta = load_install_meta()
    repo_dir: Path | None = None
    installer: str | None = None
    if meta:
        repo_dir = Path(meta.repo_dir) if meta.repo_dir else None
        installer = meta.installer or None

    if repo_dir is None or not repo_dir.exists():
        repo_dir = infer_repo_dir()
    if installer is None:
        installer = installer_for_platform(platform)

    if repo_dir is None:
        print(
            fail(
                "Could not determine where espansr is installed. Reinstall from the "
                "repository with ./install.sh or .\\install.ps1."
            )
        )
        return None
    print(ok(f"Install location: {repo_dir}"))
    return repo_dir, installer, platform


def run_installer(repo_dir: Path, installer: str, platform: str) -> int:
    """Rerun the OS-appropriate installer in ``repo_dir`` and report the result.

    Reruns ``install.ps1`` (Windows, via PowerShell) or ``install.sh``
    (Linux/macOS/WSL2, via Bash), shows a small ``ok`` notification on success,
    and opens the install folder when the reinstall fails. Shared by the
    ``refresh`` and ``sync`` commands.
    """
    from espansr.core.install_meta import installer_for_platform

    script_path = repo_dir / installer
    if not script_path.exists():
        # Recorded installer is missing; fall back to the platform default.
        installer = installer_for_platform(platform)
        script_path = repo_dir / installer
    if not script_path.exists():
        print(fail(f"Installer script not found at {script_path}."))
        _open_install_folder(repo_dir)
        return 1

    print(ok(f"Reinstalling espansr via {installer}\u2026"))
    try:
        completed = subprocess.run(
            _refresh_command(platform, script_path),
            cwd=str(repo_dir),
            check=False,
        )
    except OSError as exc:
        print(fail(f"Could not launch the installer: {exc}"))
        _open_install_folder(repo_dir)
        return 1

    if completed.returncode == 0:
        _notify_refresh_ok()
        return 0

    print(fail(f"Reinstall failed (exit code {completed.returncode}). Opening the install folder."))
    _open_install_folder(repo_dir)
    return 1


def cmd_refresh(args) -> int:
    """Reinstall espansr in place by rerunning the OS-appropriate installer.

    Identifies the platform and the recorded install location, then reruns the
    installer. Shows a small ``ok`` notification on success and opens the
    install folder when the reinstall fails.
    """
    revision = getattr(args, "from_checkout", None)
    if revision is None:
        target = _resolve_install_target()
        return run_installer(*target) if target else 1

    from espansr.core.install_meta import infer_repo_dir, installer_for_platform, load_install_meta

    repo = infer_repo_dir()
    if repo is None or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", revision):
        print(fail("--from-checkout requires a source checkout and a full Git commit ID."))
        return 1
    root = _git_in(repo, "rev-parse", "--show-toplevel")
    head = _git_in(repo, "rev-parse", "HEAD")
    status = _git_in(repo, "status", "--porcelain", "--untracked-files=all")
    if (
        root.returncode
        or Path(root.stdout.strip()).resolve() != repo.resolve()
        or head.returncode
        or head.stdout.strip() != revision
        or status.returncode
        or status.stdout.strip()
    ):
        print(fail("Reinstall requires a clean source checkout at the requested commit."))
        return 1

    platform = get_platform()
    installer = installer_for_platform(platform)
    if run_installer(repo, installer, platform) != 0:
        return 1
    meta = load_install_meta()
    if (
        meta is None
        or Path(meta.repo_dir).resolve() != repo.resolve()
        or meta.installer != installer
    ):
        print(fail("Reinstall did not record the requested source checkout."))
        return 1
    return 0


def _git_in(repo_dir: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    """Run ``git -C <repo_dir> <args>`` with output captured and prompts disabled."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=timeout,
    )


def _is_git_worktree(repo_dir: Path) -> bool:
    """Return True when ``repo_dir`` is inside a git work tree."""
    try:
        result = _git_in(repo_dir, "rev-parse", "--is-inside-work-tree", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def _worktree_dirty(repo_dir: Path) -> bool:
    """Return True when ``repo_dir`` has uncommitted changes."""
    result = _git_in(repo_dir, "status", "--porcelain", timeout=30)
    return bool(result.stdout.strip())


def _conflicted_files(repo_dir: Path) -> list[str]:
    """Return the list of files with merge conflicts (empty when none)."""
    result = _git_in(repo_dir, "diff", "--name-only", "--diff-filter=U", timeout=30)
    return [line for line in result.stdout.splitlines() if line.strip()]


def _ahead_of_upstream(repo_dir: Path) -> Optional[bool]:
    """Return True when the branch has commits the upstream does not.

    False when the branch is level with its upstream; None when no upstream is
    configured at all (``@{u}`` does not resolve), which callers report
    distinctly instead of pretending there was nothing to push.
    """
    result = _git_in(repo_dir, "rev-list", "--count", "@{u}..HEAD", timeout=30)
    if result.returncode != 0:
        return None
    return result.stdout.strip() not in ("", "0")


def _git_failure_text(result: subprocess.CompletedProcess) -> str:
    """Return the most useful output of a failed git command, credentials masked."""
    text = (result.stderr or "").strip() or (result.stdout or "").strip()
    return _mask_url_credentials(text)


def _print_indented(text: str) -> None:
    for line in text.splitlines():
        if line.strip():
            print(f"  {line.rstrip()}")


def _describe_git_command(exc: subprocess.SubprocessError) -> str:
    """Render the git subcommand from a subprocess exception (``git pull --rebase``)."""
    argv = getattr(exc, "cmd", None)
    if isinstance(argv, (list, tuple)):
        parts = [str(part) for part in argv]
        if len(parts) >= 3 and parts[0] == "git" and parts[1] == "-C":
            parts = ["git", *parts[3:]]
        return " ".join(parts)
    return "git"


def _print_committed_files(repo_dir: Path) -> None:
    """List the files the yolo commit just recorded so nothing lands silently."""
    shown = _git_in(repo_dir, "show", "--name-only", "--format=", "HEAD", timeout=30)
    files = [line.strip() for line in shown.stdout.splitlines() if line.strip()]
    print("Committed:")
    if not files:
        print("  (no files listed)")
    for path in files:
        print(f"  {path}")


def _checkout_privacy(repo_dir: Path) -> tuple[list[str], list[str]]:
    """Private templates in the install checkout, and ones whose privacy is unknown."""
    from espansr.core.templates import scan_template_privacy

    scan = scan_template_privacy(repo_dir / "templates")

    def relative(paths: list[Path]) -> list[str]:
        return [path.relative_to(repo_dir).as_posix() for path in paths]

    return relative(scan.private), relative(scan.unknown)


def _local_only_checkout_paths(repo_dir: Path) -> list[str]:
    """Local-only templates in the install checkout, as repository paths."""
    return _checkout_privacy(repo_dir)[0]


class _PushUpdate(NamedTuple):
    """One ref the configured push updates, frozen to the object checked and sent."""

    source: str  # local ref, such as refs/heads/main
    target: str  # the ref it updates at the destination
    oid: str  # what the source named when the push was planned
    force: bool  # the configured refspec forces this update


class _PushPlan(NamedTuple):
    """What ``git push`` would do here, as Git itself reports it."""

    remote: str
    branch: str  # the checked-out branch
    setting: str  # the configuration that chose the refs, for messages
    urls: list[str]  # Git pushes every update to each
    updates: list[_PushUpdate]
    refused_by_git: list[tuple[str, str, str]]  # (source, target, reason): Git rejects them


class _NoPush(NamedTuple):
    reason: str
    detail: str = ""


def _push_setting(repo_dir: Path, remote: str) -> str:
    """Name the configuration that chose which refs a plain ``git push`` updates."""
    if _git_in(repo_dir, "config", "--get-all", f"remote.{remote}.push", timeout=30).stdout.strip():
        return f"remote.{remote}.push"
    mode = _git_in(repo_dir, "config", "push.default", timeout=30).stdout.strip()
    return f"push.default={mode}" if mode else "Git's default push"


def _plan_push(repo_dir: Path) -> "_PushPlan | _NoPush":
    """Every ref update the configured ``git push`` would make, asked of Git itself.

    A dry run of that push reports the destination and each ref it updates,
    whatever chose them (``remote.<name>.push``, ``push.default``, ``pushRemote``,
    ``push.followTags``). Each source is frozen to the object it names now, so
    what is checked is exactly what is pushed. A push espansr cannot check ref
    by ref (a mirror, a deletion, a ref that names no commit) is refused.
    """
    from espansr.core.remote import push_urls

    branch = _git_in(repo_dir, "symbolic-ref", "-q", "--short", "HEAD", timeout=30).stdout.strip()
    remote = ""
    if branch:
        where = _git_in(
            repo_dir, "for-each-ref", "--format=%(push:remotename)", f"refs/heads/{branch}"
        )
        remote = where.stdout.strip()
    urls = push_urls(repo_dir, remote) if remote else []
    if not urls:
        return _NoPush("Git has no push destination for this branch.")
    mirror = _git_in(repo_dir, "config", "--bool", f"remote.{remote}.mirror", timeout=30)
    if mirror.stdout.strip() == "true":
        return _NoPush(
            f"{remote} is a mirror (remote.{remote}.mirror), which pushes every ref; espansr "
            "pushes only refs it has checked."
        )
    dry = _git_in(repo_dir, "push", "--dry-run", "--porcelain", "--no-verify", remote)
    planned: dict[str, tuple[str, bool]] = {}
    rejected: dict[str, tuple[str, str]] = {}
    deleted: list[str] = []
    for line in dry.stdout.splitlines():  # "<flag>\t<source>:<target>\t<summary>", per URL
        fields = line.split("\t")
        if len(fields) != 3 or len(fields[0]) != 1 or ":" not in fields[1]:
            continue  # "To <url>", "Done"
        flag, (source, _, target), summary = fields[0], fields[1].partition(":"), fields[2]
        source = f"refs/heads/{branch}" if source == "HEAD" else source  # a HEAD refspec
        if flag == "-":
            deleted.append(target)
        elif flag == "!":
            rejected.setdefault(target, (source, summary.removeprefix("[rejected] ")))
        elif flag in " +*":
            forced = flag == "+" or planned.get(target, ("", False))[1]
            planned[target] = (source, forced)
    if not planned and not rejected and not deleted and dry.returncode != 0:
        return _NoPush("Git would not push this branch:", _git_failure_text(dry))
    setting = _push_setting(repo_dir, remote)
    if deleted:
        return _NoPush(
            f"the push {setting} makes would delete {', '.join(deleted)} on {remote}; "
            "espansr leaves deleting remote refs to you."
        )
    updates = []
    for target, (source, forced) in planned.items():
        oid = _git_in(repo_dir, "rev-parse", "--verify", "-q", source, timeout=30).stdout.strip()
        kind = oid and _git_in(repo_dir, "cat-file", "-t", oid, timeout=30).stdout.strip()
        if kind == "tag":
            peeled = _git_in(
                repo_dir, "rev-parse", "--verify", "-q", f"{oid}^{{commit}}", timeout=30
            )
            kind = "commit" if peeled.returncode == 0 else "tag of something other than a commit"
        if kind != "commit":
            return _NoPush(
                f"the push {setting} makes would send {source}, which espansr cannot check "
                f"({kind or 'unreadable'}); push it yourself."
            )
        updates.append(_PushUpdate(source, target, oid, forced))
    refused = [
        (src, target, why) for target, (src, why) in rejected.items() if target not in planned
    ]
    return _PushPlan(remote, branch, setting, urls, updates, refused)


def _outgoing_local_only(
    repo_dir: Path, local_only: list[str], plan: _PushPlan
) -> "dict[str, OutgoingPrivacy] | str":
    """What each planned update would send that it must not (see outgoing_privacy).

    Every version in every commit a destination lacks is read, merges included,
    for each URL the push goes to. Returns the
    updates that would share a private or unclear version, keyed by target, or
    the reason Git cannot say, so nothing is pushed.
    """
    from espansr.core.remote import OutgoingPrivacy, destination_commits, outgoing_privacy

    found: dict[str, tuple[set, set]] = {}
    for url in plan.urls:
        # Read from the URL itself even though sync just fetched: a fetch refspec
        # narrower than the remote's refs leaves deleted or retargeted refs unpruned.
        present = destination_commits(repo_dir, url)
        if present is None:
            shown = _mask_url_credentials(url)
            return f"could not read what {shown} already has, so espansr cannot check this push."
        for update in plan.updates:
            part = outgoing_privacy(
                repo_dir, [update.oid], local_only, root="templates", excluded=present
            )
            if part is None:
                return "could not check unpushed commits for local-only templates."
            if part.private or part.unknown:
                private, unknown = found.setdefault(update.target, (set(), set()))
                private.update(part.private)
                unknown.update(part.unknown)
    return {
        target: OutgoingPrivacy(sorted(private), sorted(unknown - private))
        for target, (private, unknown) in found.items()
    }


def _report_private_push(
    repo_dir: Path, plan: _PushPlan, found: "dict[str, OutgoingPrivacy]"
) -> None:
    """Say which planned updates would share local-only templates, and how to fix it."""
    from espansr.core.remote import destination_commits

    current = f"refs/heads/{plan.branch}"
    sources = {update.target: update.source for update in plan.updates}
    print(fail("Not pushing: unpushed commits include local-only templates:"))
    others = []
    for target, privacy in found.items():
        source = sources[target]
        if source != current:
            others.append(source.removeprefix("refs/heads/"))
        for path in [*privacy.private, *privacy.unknown]:
            notes = []
            if path in privacy.unknown:
                notes.append("a version espansr cannot classify")
            if source != current:
                notes.append(f"in {source}, which {plan.setting} pushes")
            print(f"  {path}" + (f" ({'; '.join(notes)})" if notes else ""))
    if any(sources[target] == current for target in found):
        upstream = _git_in(repo_dir, "rev-parse", "--abbrev-ref", "@{u}", timeout=30).stdout.strip()
        fetched_from = _git_in(
            repo_dir, "for-each-ref", "--format=%(upstream:remotename)", current, timeout=30
        ).stdout.strip()
        fetch_url = _git_in(repo_dir, "remote", "get-url", plan.remote, timeout=30).stdout.strip()
        tip = _git_in(repo_dir, "rev-parse", "@{u}", timeout=30).stdout.strip()
        # Resetting to the upstream helps only when the one destination still has it.
        if (
            upstream
            and fetched_from == plan.remote
            and plan.urls == [fetch_url]
            and tip in (destination_commits(repo_dir, fetch_url) or [])
        ):
            print(
                warn(
                    f'Your files are unchanged. To take them out, run: git -C "{repo_dir}" reset '
                    f"--soft {upstream} (it keeps every change and turns those commits back into "
                    "uncommitted changes), then sync again."
                )
            )
        else:
            shown = _mask_url_credentials(", ".join(plan.urls))
            print(
                warn(
                    f"Nothing was pushed and your files are unchanged. {plan.remote} pushes to "
                    f"{shown}, which lacks those commits; take them out of {plan.branch}, then "
                    "sync again."
                )
            )
    if others:
        print(
            warn(
                f"Nothing was pushed and your files are unchanged. Take those commits out of "
                f"{', '.join(sorted(set(others)))}, or change {plan.setting}, then sync again."
            )
        )
    print(warn("Continuing with reinstall."))


def _sync_repository(repo_dir: Path, *, no_push: bool) -> bool:
    """Fetch, rebase, and (unless ``no_push``) yolo-commit and push ``repo_dir``.

    Returns True when the reinstall should proceed and False when the update
    stopped short (conflict, unrestorable stash, failed commit). Git errors
    that raise (timeouts, missing binary) propagate to the caller.
    """
    try:
        fetched = _git_in(repo_dir, "fetch", "--prune")
    except (OSError, subprocess.SubprocessError) as exc:
        print(warn(f"git fetch failed ({exc}); reinstalling current checkout."))
        return True
    if fetched.returncode != 0:
        print(warn("git fetch failed (offline?); reinstalling current checkout."))
        return True

    stashed = False
    if _worktree_dirty(repo_dir):
        before = _git_in(repo_dir, "rev-parse", "-q", "--verify", "refs/stash").stdout.strip()
        stash = _git_in(repo_dir, "stash", "push", "-u", "-m", "espansr-sync")
        stashed = stash.returncode == 0
        after = _git_in(repo_dir, "rev-parse", "-q", "--verify", "refs/stash").stdout.strip()
        if not stashed and after and after != before:
            # Git saved the changes but could not reset the tree (a skip-worktree or
            # assume-unchanged entry does this), so the tree's state is unclear.
            print(fail("git stash saved your local changes but could not finish:"))
            _print_indented(_git_failure_text(stash))
            print(
                warn(
                    f"They are in 'git stash list' (espansr-sync) in {repo_dir} and may also "
                    "still be in the working tree; check both before syncing again."
                )
            )
            print(warn("Skipping pull, commit, push, and reinstall."))
            return False

    pull = _git_in(repo_dir, "pull", "--rebase")
    if pull.returncode != 0:
        if _conflicted_files(repo_dir) or "CONFLICT" in (pull.stdout + pull.stderr):
            _git_in(repo_dir, "rebase", "--abort")
            if stashed:
                _git_in(repo_dir, "stash", "pop")
            print(fail("Merge conflict during rebase \u2014 resolve it manually, then sync again."))
            for path in _conflicted_files(repo_dir):
                print(f"  conflict: {path}")
            print(warn("Skipping reinstall because the rebase did not complete."))
            return False
        print(warn(f"git pull --rebase reported: {_git_failure_text(pull)}"))
    else:
        print(ok("Pulled latest changes."))

    if stashed:
        pop = _git_in(repo_dir, "stash", "pop")
        if pop.returncode != 0:
            # Any failed pop leaves a partial tree; committing or pushing it
            # would publish half of the user's work, so stop here.
            if _conflicted_files(repo_dir):
                print(fail("Local changes conflicted with the update; resolve them manually."))
            else:
                print(fail("Could not restore your local changes after the update:"))
                _print_indented(_git_failure_text(pop))
            print(
                warn(
                    f"Your changes are saved in 'git stash list' (espansr-sync) in {repo_dir}; "
                    "run 'git stash pop' there once the working tree is clean."
                )
            )
            print(warn("Skipping commit, push, and reinstall until they are restored."))
            return False

    if no_push:
        print(ok("Auto-push disabled (--no-push)."))
        return True

    from espansr.core.remote import staged_privacy

    local_only, unknown = _checkout_privacy(repo_dir)
    for path in local_only:
        # This checkout is the shared bundle; other Git tools here can still commit it.
        print(warn(f"Not committed: {path} is local only. Move it to {get_templates_dir()}."))
    if unknown:
        print(fail("Not committing or pushing: espansr cannot tell whether these are local only:"))
        for path in unknown:
            print(f"  {path}")
        print(
            warn(
                'Each cannot be read, is not valid template JSON, or has a "local_only" that is '
                "not true or false. Fix them, then sync again. Continuing with reinstall."
            )
        )
        return True

    if _worktree_dirty(repo_dir):
        excluded = [f":(exclude,literal){path}" for path in local_only]
        added = _git_in(repo_dir, "add", "-A", "--", ":/", *excluded)
        if added.returncode != 0:
            print(fail("Could not stage local changes:"))
            _print_indented(_git_failure_text(added))
            return False
        # The commit takes the whole index, so check every staged version, however
        # it was staged, and unstage only the ones that would share a private prompt.
        held = staged_privacy(repo_dir, local_only, root="templates")
        if held is None:
            print(fail("Not committing: could not check staged changes for local-only templates."))
            print(warn("Continuing with reinstall."))
            return True
        if held:
            _git_in(repo_dir, "reset", "-q", "--", *[f":(literal){p}" for p in held])
            for path in held:
                if path not in local_only:
                    print(warn(f"Not committed: the staged {path} is private or unclear."))
        staged = _git_in(repo_dir, "diff", "--cached", "--quiet")
        if staged.returncode != 0:
            commit = _git_in(repo_dir, "commit", "-m", "espansr sync: local changes")
            if commit.returncode != 0:
                print(fail("Could not commit local changes (nothing was pushed):"))
                _print_indented(_git_failure_text(commit))
                return False
            print(ok("Committed local changes."))
            _print_committed_files(repo_dir)

    ahead = _ahead_of_upstream(repo_dir)
    if ahead is None:
        print(warn("No upstream configured; push skipped."))
        return True
    if not ahead:
        print(ok("Nothing to push."))
        return True
    # Push what Git is configured to push, and only after checking every ref of it
    # against what each destination URL lacks; the checked objects are the ones sent.
    plan = _plan_push(repo_dir)
    if isinstance(plan, _NoPush):
        print(warn(f"Not pushing: {plan.reason}"))
        _print_indented(plan.detail)
        print(warn("Continuing with reinstall."))
        return True
    found = _outgoing_local_only(repo_dir, local_only, plan)
    if isinstance(found, str):
        print(fail(f"Not pushing: {found}"))
        print(warn("Continuing with reinstall."))
        return True
    if found:
        _report_private_push(repo_dir, plan, found)
        return True
    for _, target, reason in plan.refused_by_git:
        print(warn(f"Not pushed: Git rejects {target} {reason}."))
    current = f"refs/heads/{plan.branch}"
    considered = [u.source for u in plan.updates] + [src for src, _, _ in plan.refused_by_git]
    if current not in considered:
        print(warn(f"Not pushed: {plan.setting} does not push {current} to {plan.remote}."))
    if not plan.updates:
        return True
    refspecs = [f"{'+' if u.force else ''}{u.oid}:{u.target}" for u in plan.updates]
    push = _git_in(repo_dir, "push", "--no-follow-tags", plan.remote, *refspecs)
    if push.returncode != 0:
        print(warn("Could not push local changes (continuing with reinstall)."))
        _print_indented(_git_failure_text(push))
    else:
        tags = [u.target for u in plan.updates if u.target.startswith("refs/tags/")]
        branches = [u for u in plan.updates if u.target not in tags]
        if [u.source for u in branches] == [current]:
            also = (
                f" and tags {', '.join(t.removeprefix('refs/tags/') for t in tags)}" if tags else ""
            )
            print(ok(f"Pushed local changes{also}."))
        else:
            names = ", ".join(u.target.removeprefix("refs/heads/") for u in plan.updates)
            print(ok(f"Pushed to {plan.remote} as {plan.setting} does: {names}."))
    return True


def _run_sync(*, no_push: bool = False) -> int:
    """Pull latest, optionally yolo-push, then reinstall \u2014 the one-button update.

    Resolves the install location/OS from recorded metadata, pulls the project
    repo with ``--rebase``; on a clean pull it commits and pushes any local
    changes ("yolo") unless ``no_push``; then reruns the OS-appropriate
    installer. Stops without reinstalling on a merge conflict, a stash that
    cannot be restored, or a failed commit, so a broken tree is never
    reinstalled and partial work is never pushed.
    """
    target = _resolve_install_target()
    if target is None:
        return 1
    repo_dir, installer, platform = target

    if not shutil.which("git") or not _is_git_worktree(repo_dir):
        print(warn("Not a git checkout; skipping pull/push and reinstalling in place."))
        return run_installer(repo_dir, installer, platform)

    try:
        proceed = _sync_repository(repo_dir, no_push=no_push)
    except subprocess.TimeoutExpired as exc:
        print(
            fail(
                f"{_describe_git_command(exc)} timed out after {int(exc.timeout)} s; "
                "check your network connection and rerun 'espansr sync'."
            )
        )
        print(warn("Skipping reinstall because the update did not complete."))
        return 1
    except (OSError, subprocess.SubprocessError) as exc:
        print(fail(f"git failed: {exc}"))
        print(warn("Skipping reinstall because the update did not complete."))
        return 1

    if not proceed:
        return 1
    return run_installer(repo_dir, installer, platform)


def cmd_sync(args) -> int:
    """Pull latest, push local changes if clean, then reinstall locally.

    The one-button update for a machine that was already installed once: it
    rebases the project repo onto the latest, "yolo" commits and pushes any
    local changes when there is no conflict, and reruns the installer recorded
    at first install. ``--no-push`` performs a pull-only update.
    """
    return _run_sync(no_push=getattr(args, "no_push", False))


# ── Process-layer commands: check-output, workflows, packet ──────────────────


def cmd_check_output(args) -> int:
    """Validate a model output file against a template's output contract.

    Read-only. Exit codes: 0 = contract passed, 1 = contract failed,
    2 = the template declares no output contract, 3 = template not found or
    the output file cannot be read/parsed.
    """
    import json as json_module

    from espansr.core.capabilities import effective_capability_id
    from espansr.core.output_contract import check_output, normalize_contract
    from espansr.core.templates import TemplateManager, get_bundled_template_paths

    target = (getattr(args, "template", "") if args else "") or ""
    path = (getattr(args, "path", "") if args else "") or ""
    as_json = getattr(args, "json", False) if args else False

    template = None
    manager = TemplateManager(templates_dir=get_templates_dir())
    lookup = {target, target.lstrip(":")}
    for candidate in manager.list_all():
        if (
            candidate.trigger in lookup
            or candidate.name in lookup
            or effective_capability_id(candidate) in lookup
        ):
            template = candidate
            break
    if template is None:
        # Fall back to the bundled templates so the checker works before
        # starters have been applied to the live store.
        for bundled_path in get_bundled_template_paths().values():
            try:
                data = json_module.loads(bundled_path.read_text(encoding="utf-8"))
            except (json_module.JSONDecodeError, OSError):
                continue
            if (
                data.get("trigger") in lookup
                or data.get("name") in lookup
                or data.get("capability_id") in lookup
            ):
                from espansr.core.templates import Template

                template = Template.from_dict(data, path=bundled_path)
                break
    if template is None:
        print(fail(f"Template not found: {target}"))
        return 3

    contract = normalize_contract(template.output_contract)
    if contract is None:
        print(warn(f"Template '{template.name}' declares no output contract; nothing to check."))
        return 2

    try:
        output_text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(fail(f"Cannot read output file: {exc}"))
        return 3

    report = check_output(contract, output_text)
    if as_json:
        print(
            json_module.dumps(
                {
                    "template": template.name,
                    "trigger": template.trigger,
                    "passed": report.passed,
                    "failures": [{"kind": f.kind, "message": f.message} for f in report.failures],
                },
                indent=2,
            )
        )
        return 0 if report.passed else 1

    if report.passed:
        print(ok(report.summary()))
        return 0
    print(fail(report.summary()))
    for failure in report.failures:
        print(fail(f"  [{failure.kind}] {failure.message}"))
    return 1


def _workflow_known_capability_ids() -> set:
    """Capability IDs from the live store plus the bundled templates."""
    import json as json_module

    from espansr.core.capabilities import effective_capability_id
    from espansr.core.templates import TemplateManager, get_bundled_template_paths

    known = set()
    manager = TemplateManager(templates_dir=get_templates_dir())
    for template in manager.list_all():
        known.add(effective_capability_id(template))
    for bundled_path in get_bundled_template_paths().values():
        try:
            data = json_module.loads(bundled_path.read_text(encoding="utf-8"))
        except (json_module.JSONDecodeError, OSError):
            continue
        known.add(data.get("capability_id") or bundled_path.stem)
    return known


def cmd_workflows(args) -> int:
    """List, show, or validate workflow manifests. Read-only."""
    from espansr.core.workflows import load_workflow_catalog, validate_catalog

    action = (getattr(args, "workflows_action", "") if args else "") or "list"
    catalog = load_workflow_catalog()

    if action == "list":
        if not catalog.workflows:
            print("No workflow manifests found.")
        for workflow in catalog.workflows:
            print(
                f"{workflow.id}  {workflow.name} "
                f"({len(workflow.nodes)} capabilities, "
                f"{len(workflow.entry_points)} entry points)"
            )
        for error in catalog.errors:
            print(warn(error))
        return 0

    if action == "show":
        workflow_id = getattr(args, "workflow_id", "") or ""
        workflow = catalog.get(workflow_id)
        if workflow is None:
            print(fail(f"Workflow not found: {workflow_id}"))
            return 1
        print(f"{workflow.name} ({workflow.id})")
        if workflow.description:
            print(workflow.description)
        print()
        print("Entry points: every listed capability is directly invocable")
        for entry in workflow.entry_points:
            print(f"  - {entry}")
        print()
        print("Capabilities:")
        for node in workflow.nodes:
            role = f"  ({node.role})" if node.role else ""
            print(f"  - {node.capability}{role}")
        print()
        print("Optional relationships (nothing runs automatically):")
        for edge in workflow.edges:
            label = f"  {edge.label}" if edge.label else ""
            print(f"  {edge.source} -> {edge.target}:{label}")
        if workflow.notes:
            print()
            print(workflow.notes)
        return 0

    if action == "validate":
        errors = list(catalog.errors)
        errors.extend(validate_catalog(catalog, _workflow_known_capability_ids()))
        if errors:
            for error in errors:
                print(fail(error))
            return 1
        print(ok(f"All workflow manifests are valid ({len(catalog.workflows)} loaded)."))
        return 0

    print(fail(f"Unknown workflows action: {action}"))
    return 2


def cmd_packet(args) -> int:
    """List, show, validate, or delete handoff packets.

    Read-only except for the explicit ``delete`` action, which removes exactly
    one packet file and nothing else.
    """
    from espansr.core.packets import delete_packet, list_packets, validate_packet_text

    action = (getattr(args, "packet_action", "") if args else "") or "list"

    if action == "validate":
        target = getattr(args, "target", "") or ""
        try:
            text = Path(target).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(fail(f"Cannot read packet file: {exc}"))
            return 1
        errors = validate_packet_text(text)
        if errors:
            for error in errors:
                print(fail(error))
            return 1
        print(ok("Packet is valid."))
        return 0

    packets_dir = get_packets_dir()

    if action == "list":
        paths = list_packets(packets_dir=packets_dir)
        if not paths:
            print("No saved packets.")
            return 0
        from espansr.core.packets import PacketError, load_packet

        for path in paths:
            try:
                packet = load_packet(path)
            except PacketError as exc:
                print(warn(f"{path.name}: {exc}"))
                continue
            artifact = packet.artifact_type or "unknown"
            print(f"{path.stem}  [{artifact}]  {packet.title}")
        return 0

    target = getattr(args, "target", "") or ""
    # A saved packet ID wins over a same-named file in the working directory;
    # an explicit path is honored only when no saved packet matches.
    path = packets_dir / f"{target}.md"
    if not path.exists():
        path = Path(target)

    if action == "show":
        try:
            print(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            print(fail(f"Packet not found: {target}"))
            return 1
        return 0

    if action == "delete":
        if not path.exists():
            print(fail(f"Packet not found: {target}"))
            return 1
        # Delete only targets a saved packet, never an arbitrary file path.
        try:
            inside_packets_dir = path.resolve().parent == packets_dir.resolve()
        except OSError:
            inside_packets_dir = False
        if not inside_packets_dir:
            print(fail(f"Refusing to delete '{target}': not inside {packets_dir}."))
            return 1
        if delete_packet(path):
            print(ok(f"Deleted packet {path.stem}."))
            return 0
        print(fail(f"Could not delete packet {target}."))
        return 1

    print(fail(f"Unknown packet action: {action}"))
    return 2


def cmd_catalog(args) -> int:
    """Inspect public capability descriptors and current publication drift."""
    import json

    from espansr.core.capability_catalog import inspect_catalog, select_entries, source_revision
    from espansr.core.templates import get_bundled_templates_dir

    source = Path(args.source) if args.source else get_bundled_templates_dir()
    installed = Path(args.installed) if args.installed else get_templates_dir()
    result = inspect_catalog(source, installed, revision=source_revision(source))
    catalog = result["published"] or result["current"]
    result["choices"] = select_entries(
        catalog,
        capability=args.capability,
        host=args.host,
        client=args.client,
        inputs=set(args.input) if args.input is not None else None,
        intent=args.intent,
        selected=args.select,
    )
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=True))
    else:
        print(f"Capability publication: {result['status']}")
        if result["status"] == "withdrawn":
            print(
                "  The last publication described a template now marked local only, so it is not "
                "shown; it returns with the next complete publication."
            )
            if not result["withdrawn_file_removed"]:
                path = installed / "_meta" / "capabilities.json"
                print(
                    warn(
                        f"Could not remove {path}; connected tools can still read it. Delete it to "
                        "stop sharing the template."
                    )
                )
        print(f"Current source validation: {result['current']['validation']}")
        for entry in result["choices"]:
            print(
                f"{entry['id']}  {entry['name']}  "
                f"[{entry['execution']['classification']}; "
                f"installed {entry['installed']['status']}]"
            )
        for entry in result["current"]["entries"]:
            if not entry["usable"]:
                print(f"{entry['id']}  [unusable: {', '.join(entry['errors'])}]")
    return 0 if result["current"]["validation"] == "passed" else 1


def _build_parser() -> argparse.ArgumentParser:
    """Construct and return the full CLI argument parser."""
    from espansr import __version__

    parser = argparse.ArgumentParser(
        prog="espansr",
        description="Espanso text expansion template manager",
    )
    parser.add_argument("--version", action="version", version=f"espansr {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    catalog_parser = subparsers.add_parser(
        "catalog", help="Inspect versioned capability publication"
    )
    catalog_parser.add_argument("--source", help="Canonical templates root")
    catalog_parser.add_argument("--installed", help="Installed projection root")
    catalog_parser.add_argument(
        "--json", action="store_true", help="Return shared descriptors as JSON"
    )
    catalog_parser.add_argument("--capability", help="Required declared capability identity")
    catalog_parser.add_argument("--host", help="Required executor host")
    catalog_parser.add_argument("--client", help="Required executor client")
    catalog_parser.add_argument(
        "--input", action="append", help="Available artifact kind (repeatable)"
    )
    catalog_parser.add_argument("--intent", help="Match declared natural intent")
    catalog_parser.add_argument("--select", help="Keep an explicitly selected usable definition")

    def add_publish_flags(command_parser: argparse.ArgumentParser) -> None:
        command_parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Preview what would be published without writing any files",
        )

    def add_starter_flags(command_parser: argparse.ArgumentParser) -> None:
        starter_mode = command_parser.add_mutually_exclusive_group()
        starter_mode.add_argument(
            "--check",
            action="store_true",
            default=False,
            help="Report bundled starter drift without writing any files (default)",
        )
        starter_mode.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="Apply bundled starter updates to the live template store",
        )
        command_parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Preview what would be updated when used with --apply",
        )
        command_parser.add_argument(
            "--force",
            action="store_true",
            default=False,
            help="With --apply, overwrite bundled-matching invalid local JSON after backup",
        )
        command_parser.add_argument(
            "--verbose",
            action="store_true",
            default=False,
            help="Print per-template bundled starter details",
        )
        command_parser.add_argument(
            "--adopt",
            action="append",
            metavar="FILE",
            help=(
                "Apply the skipped bundled update to this preserved starter (for example "
                "finance_review.json) after backing up your copy; repeatable. It stays preserved."
            ),
        )

    publish_parser = subparsers.add_parser(
        "publish",
        help="Publish local templates to Espanso output",
    )
    add_publish_flags(publish_parser)
    starters_parser = subparsers.add_parser(
        "starters",
        help="Check or apply bundled starter templates",
    )
    add_starter_flags(starters_parser)
    status_parser = subparsers.add_parser(
        "status", help="Show Espanso config path and binary location"
    )
    status_parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Output machine-readable JSON status for orchestratr",
    )
    subparsers.add_parser("list", help="List templates with triggers")
    subparsers.add_parser("validate", help="Validate templates for Espanso compatibility")
    retire_parser = subparsers.add_parser(
        "retire",
        help="Back up and delete a local template, then publish the remaining templates",
    )
    retire_parser.add_argument("target", help="Exact trigger, filename, path, or template name")
    retire_parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview the retirement without deleting or publishing",
    )
    setup_parser = subparsers.add_parser("setup", help="Run post-install setup")
    setup_parser.add_argument(
        "--strict",
        action="store_true",
        default=False,
        help="Return exit code 1 if Espanso config is not detected",
    )
    setup_parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview what setup would do without making changes",
    )
    setup_parser.add_argument(
        "--verbose",
        action="store_true",
        default=False,
        help="Print detailed per-file information during setup",
    )
    setup_parser.add_argument(
        "--force-shim",
        dest="force_shim",
        action="store_true",
        default=False,
        help="Overwrite a non-symlink file blocking the command shim path",
    )
    subparsers.add_parser("doctor", help="Run diagnostic health checks")
    subparsers.add_parser(
        "wsl-install-espanso",
        help="WSL helper: install/start Espanso on Windows via PowerShell",
    )
    refresh_parser = subparsers.add_parser(
        "refresh",
        help="Reinstall espansr in place by rerunning the OS-appropriate installer",
    )
    refresh_parser.add_argument(
        "--from-checkout",
        metavar="COMMIT",
        help="reinstall from the clean source checkout at this full Git commit ID",
    )
    sync_parser = subparsers.add_parser(
        "sync",
        help="Pull latest, push local changes if clean, then reinstall locally",
    )
    sync_parser.add_argument(
        "--no-push",
        dest="no_push",
        action="store_true",
        default=False,
        help="Pull and reinstall only; do not auto-commit/push local changes",
    )
    record_parser = subparsers.add_parser(
        "record-install",
        help="Record install metadata for 'espansr refresh' (used by installers)",
    )
    record_parser.add_argument(
        "--repo-dir",
        dest="repo_dir",
        default=None,
        help="Repository folder containing the installer scripts",
    )
    record_parser.add_argument(
        "--installer",
        dest="installer",
        default=None,
        help="Installer script name (install.sh or install.ps1)",
    )
    record_parser.add_argument(
        "--venv-dir",
        dest="venv_dir",
        default=None,
        help="Virtual environment directory created by the installer",
    )
    rd_parser = subparsers.add_parser(
        "configure-remote-desktop",
        help="Configure Espanso for reliable expansion over RustDesk/RDP (used by installers)",
    )
    rd_mode = rd_parser.add_mutually_exclusive_group()
    rd_mode.add_argument(
        "--revert",
        action="store_true",
        default=False,
        help="Remove the espansr-managed block (host or workstation) from Espanso's default.yml",
    )
    rd_mode.add_argument(
        "--local",
        action="store_true",
        default=False,
        help="Tune Espanso for a local workstation (preserve the clipboard)",
    )
    rd_mode.add_argument(
        "--auto",
        action="store_true",
        default=False,
        help="Keep existing managed clipboard settings, or seed workstation mode",
    )
    rd_parser.add_argument(
        "--restore-delay",
        dest="restore_delay",
        type=int,
        default=None,
        metavar="MS",
        help="Restore your copied text this many ms after an expansion (0 = never)",
    )
    import_parser = subparsers.add_parser(
        "import", help="Import template(s) from a file or directory"
    )
    import_parser.add_argument("path", help="Path to a JSON file or directory of JSON files")
    gui_parser = subparsers.add_parser("gui", help="Launch the GUI")
    gui_parser.add_argument("--from-espanso", action="store_true", help=argparse.SUPPRESS)
    gui_parser.add_argument(
        "--view",
        choices=["main", "commands"],
        default="main",
        help="Choose which GUI surface to launch",
    )
    comp_parser = subparsers.add_parser("completions", help="Print shell completion script")
    comp_parser.add_argument(
        "shell",
        choices=["bash", "zsh"],
        help="Target shell (bash or zsh)",
    )

    # ── Process-layer commands ────────────────────────────────────────────
    check_output_parser = subparsers.add_parser(
        "check-output",
        help="Validate a model output file against a template's output contract",
    )
    check_output_parser.add_argument(
        "--template",
        required=True,
        metavar="TRIGGER",
        help="Template trigger, name, or capability ID owning the contract",
    )
    check_output_parser.add_argument("path", help="Path to the model output file to check")
    check_output_parser.add_argument("--json", action="store_true", help="Print the result as JSON")

    workflows_parser = subparsers.add_parser(
        "workflows", help="Inspect optional workflow manifests"
    )
    workflows_sub = workflows_parser.add_subparsers(dest="workflows_action", metavar="ACTION")
    workflows_sub.add_parser("list", help="List available workflow manifests")
    workflows_show = workflows_sub.add_parser("show", help="Show one workflow's graph")
    workflows_show.add_argument("workflow_id", help="Workflow ID to show")
    workflows_sub.add_parser("validate", help="Validate all workflow manifests")

    packet_parser = subparsers.add_parser("packet", help="Inspect saved handoff packets")
    packet_sub = packet_parser.add_subparsers(dest="packet_action", metavar="ACTION")
    packet_sub.add_parser("list", help="List saved handoff packets")
    packet_show = packet_sub.add_parser("show", help="Print one saved packet")
    packet_show.add_argument("target", help="Packet ID or path")
    packet_validate = packet_sub.add_parser("validate", help="Validate a packet file")
    packet_validate.add_argument("target", help="Path to the packet file")
    packet_delete = packet_sub.add_parser("delete", help="Delete one saved packet")
    packet_delete.add_argument("target", help="Packet ID or path")

    # ── Remote sync commands ──────────────────────────────────────────────
    remote_parser = subparsers.add_parser("remote", help="Manage remote template repository")
    remote_sub = remote_parser.add_subparsers(dest="remote_action", metavar="ACTION")
    set_parser = remote_sub.add_parser("set", help="Set the remote git URL")
    set_parser.add_argument("url", help="Git remote URL (SSH or HTTPS)")
    remote_sub.add_parser("status", help="Show remote sync status")
    remote_sub.add_parser("remove", help="Disconnect from remote (keeps local templates)")

    pull_parser = subparsers.add_parser(
        "pull",
        help="Pull remote templates and publish them to Espanso output",
    )
    pull_parser.add_argument(
        "--template",
        action="append",
        metavar="NAME",
        help="Pull only these template files, each by its exact name (repeatable)",
    )

    push_parser = subparsers.add_parser("push", help="Push local templates to remote")
    push_parser.add_argument(
        "--template",
        action="append",
        metavar="NAME",
        help="Push only specific template file(s) (repeatable)",
    )
    push_parser.add_argument(
        "--message",
        "-m",
        help="Custom commit message",
    )

    return parser


def main(argv: Optional[list[str]] = None) -> None:
    """Entry point for the espansr CLI (``argv`` defaults to ``sys.argv[1:]``)."""
    _harden_console_streams()
    parser = _build_parser()
    args = parser.parse_args(argv)

    handlers = {
        "catalog": cmd_catalog,
        "publish": cmd_publish,
        "starters": cmd_sync_bundled,
        "status": cmd_status,
        "list": cmd_list,
        "validate": cmd_validate,
        "retire": cmd_retire,
        "import": cmd_import,
        "setup": cmd_setup,
        "doctor": cmd_doctor,
        "wsl-install-espanso": cmd_wsl_install_espanso,
        "refresh": cmd_refresh,
        "sync": cmd_sync,
        "configure-remote-desktop": cmd_configure_remote_desktop,
        "record-install": cmd_record_install,
        "gui": cmd_gui,
        "completions": cmd_completions,
        "remote": cmd_remote,
        "pull": cmd_pull,
        "push": cmd_push,
        "check-output": cmd_check_output,
        "workflows": cmd_workflows,
        "packet": cmd_packet,
    }

    if args.command in handlers:
        sys.exit(handlers[args.command](args))
    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()
