"""Pull the official starter bundle without running its code or changing a checkout."""

from __future__ import annotations

import io
import json
import os
import re
import stat
import subprocess
import tempfile
import zipfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from espansr.core.atomic import atomic_write_bytes, exclusive_file_lock
from espansr.core.capability_catalog import (
    _definition_path,
    _read,
    build_catalog,
    digest,
    read_publication,
    source_revision,
    withdraw_private_publication,
)
from espansr.core.templates import (
    _RENAMED_BUNDLED_TEMPLATE_FILES,
    _RETIRED_BUNDLED_TEMPLATE_FILES,
    Template,
    TemplateManager,
    describe_skipped_preserved,
    local_only_state_bytes,
    preserved_starters,
)
from espansr.core.workflows import WORKFLOWS_SUBDIR
from espansr.integrations.validate import (
    _collect_external_triggers,
    _system_triggers,
    validate_triggered_templates,
)

_UPSTREAM = ("https", "https://github.com/josiahH-cf/espansr.git")
_BRANCH = "refs/heads/main"
_GIT_ID = re.compile(r"[0-9a-f]{40}")
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*[.]json")
_STATE = "shared-starters.json"


class SyncError(ValueError):
    """A reported sync failure. The message is safe to show without local prompt contents."""


@dataclass(frozen=True)
class Baseline:
    sha256: str
    trigger: str = ""
    capability: str = ""


@dataclass
class Change:
    files: dict[str, bytes | None]
    template: Template | None = None


@dataclass
class SyncResult:
    revision: str | None
    applied: dict[str, str]
    skipped: dict[str, str]
    notes: list[str] = field(default_factory=list)

    @property
    def changed(self) -> int:
        return len(self.applied)

    def lines(self, *, verbose: bool = False) -> list[str]:
        version = f" at {self.revision}" if self.revision else ""
        summary = [
            f"Shared starters{version}: {self.changed} file(s) changed, "
            f"{len(self.skipped)} shared change(s) skipped.",
            *(f"Skipped {name}: {reason}" for name, reason in sorted(self.skipped.items())),
        ]
        if verbose:
            summary += [f"  {name}: {action}" for name, action in sorted(self.applied.items())]
        return summary + self.notes


def _git(folder: Path, *args: str) -> bytes:
    # An ambient Git directory, URL rewrite, credential helper or hook must
    # never redirect the official fetch. The public HTTPS source needs no login.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(folder), *args],
        env=env,
        capture_output=True,
        check=True,
        timeout=90,
    ).stdout


def _member(name: str) -> bool:
    path = Path(name)
    return bool(
        name == path.as_posix()
        and _NAME.fullmatch(path.name)
        and path.parent in (Path("."), Path(WORKFLOWS_SUBDIR))
    )


def _fetch(folder: Path) -> tuple[Path, str]:
    protocol, url = _UPSTREAM
    try:
        _git(folder, "init", "--bare", "--template=")
        _git(
            folder,
            "-c",
            "protocol.allow=never",
            "-c",
            f"protocol.{protocol}.allow=always",
            "-c",
            "http.followRedirects=false",
            "-c",
            "credential.helper=",
            "fetch",
            "--depth=1",
            "--no-tags",
            url,
            _BRANCH,
        )
        revision = _git(folder, "rev-parse", "FETCH_HEAD").decode("ascii").strip()
        if not _GIT_ID.fullmatch(revision):
            raise SyncError("The official fetch returned an invalid revision.")
        archive = _git(folder, "archive", "--format=zip", revision, "--", "templates")
    except (OSError, subprocess.SubprocessError) as exc:
        raise SyncError(
            "Could not fetch official GitHub main. Check Git and your connection."
        ) from exc

    source = folder / "snapshot"
    used = set()
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        for entry in bundle.infolist():
            name = entry.filename.removeprefix("templates/")
            if entry.is_dir() or not _member(name):
                continue
            if (
                name == entry.filename
                or "\\" in name
                or stat.S_ISLNK(entry.external_attr >> 16)
                or name.casefold() in used
            ):
                raise SyncError("The official bundle has an unsafe or duplicate definition path.")
            used.add(name.casefold())
            atomic_write_bytes(_definition_path(source, name), bundle.read(entry))
    if build_catalog(source, revision=revision)["validation"] != "passed":
        raise SyncError("The official bundle failed catalog validation.")
    return source, revision


def _state(live: Path) -> dict:
    try:
        state = json.loads(_definition_path(live.parent, _STATE).read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict) or not isinstance(state.get("baselines"), dict):
        raise SyncError("The local starter baseline is unreadable.")
    return state


def _prior(live: Path, state: dict) -> dict[str, Baseline]:
    if state:
        return {
            name: Baseline(**entry) for name, entry in state["baselines"].items() if _member(name)
        }

    # Legacy installs recorded the bundled semantic digest in their verified
    # capability envelope. Use the source digest, never the user's live digest.
    try:
        entries = read_publication(live)["entries"]
    except (OSError, ValueError):
        return {}
    return {
        e["path"]: Baseline(
            e["source_semantic_sha256"], e.get("trigger") or "", e.get("capability_id") or ""
        )
        for e in entries
        if _member(e["path"])
    }


def _cache_path(live: Path, revision: str) -> Path:
    if not _GIT_ID.fullmatch(revision):
        raise SyncError("The local shared revision is invalid.")
    return _definition_path(live.parent, Path("shared-starters") / revision)


def select_bundle(bundled: Path, live: Path) -> tuple[Path, str | None]:
    """Prefer the last official snapshot until a newer checkout is explicitly installed."""
    revision = _state(live).get("official_revision")
    if not revision:
        return bundled, source_revision(bundled)
    shared = _cache_path(live, revision)
    if not shared.is_dir():
        raise SyncError(
            "The previous official snapshot is missing. Run espansr sync to recover it."
        )
    installed = source_revision(bundled)
    if installed and installed != revision:
        try:
            _git(bundled, "merge-base", "--is-ancestor", revision, installed)
        except (OSError, subprocess.SubprocessError):
            pass
        else:
            return bundled, installed
    return shared, revision


def _source(source: Path) -> tuple[dict[str, bytes], dict[str, Baseline], dict[str, Template]]:
    content, baseline, templates = {}, {}, {}
    for path in sorted((*source.glob("*.json"), *(source / WORKFLOWS_SUBDIR).glob("*.json"))):
        name = path.relative_to(source).as_posix()
        raw, data = _read(_definition_path(source, name))
        if not _member(name) or local_only_state_bytes(raw) != "shareable":
            raise SyncError("The bundle includes an invalid or Local only definition.")
        content[name] = raw
        template = Template.from_dict(data, path) if "/" not in name else None
        if template:
            templates[name] = template
        baseline[name] = Baseline(
            digest(data),
            template.trigger if template else "",
            template.capability_id if template else "",
        )
    if not templates or any(
        warning.severity == "error"
        for warning in validate_triggered_templates(list(templates.values()))
    ):
        raise SyncError("The bundle has no usable templates or has invalid triggers.")
    return content, baseline, templates


def _semantic(path: Path) -> str | None:
    try:
        raw, data = _read(path)
        return digest(data) if local_only_state_bytes(raw) == "shareable" else None
    except (OSError, ValueError):
        return None


def _plan(live: Path, source: Path, prior: dict[str, Baseline], match_dir: Path | None):
    from espansr.integrations.espanso import _MANAGED_FILES, _OLD_MANAGED_FILES

    content, incoming, templates = _source(source)
    selected = preserved_starters(live)
    # Directory entries also reserve their names. A case-only difference on
    # Windows/macOS must never result in replacing the user's file.
    existing = {
        p.relative_to(live).as_posix().casefold(): p.relative_to(live).as_posix()
        for p in (*live.glob("*.json"), *(live / WORKFLOWS_SUBDIR).glob("*.json"))
    }
    existing_names = set(existing.values())
    current = {name: _semantic(live / name) for name in existing_names - selected.keys()}
    manager = TemplateManager(live)
    loaded = {t._path: t for t in manager.list_all()}
    if any(
        path.is_file()
        and path not in loaded
        and not {manager.VERSIONS_DIR, "_meta", ".git"}.intersection(path.relative_to(live).parts)
        for path in live.glob("**/*.json")
    ):
        raise SyncError("An installed template could not be read. The previous matches were kept.")
    local = [t for t in loaded.values() if t.trigger]
    owners = defaultdict(set)
    private_triggers = {template.trigger for template in local if template.local_only}
    for template in local:
        owners[template.trigger].add(template._path.relative_to(live).as_posix())
    reserved = set(_system_triggers())
    if match_dir is not None:
        reserved.update(
            _collect_external_triggers(match_dir, set(_MANAGED_FILES + _OLD_MANAGED_FILES))
        )

    def owned(name: str) -> bool:
        return name in prior and current.get(name) == prior[name].sha256

    changes: dict[str, Change] = {}
    kept: dict[str, str] = {}
    linked = set()
    for name, expected in incoming.items():
        predecessor = {
            old
            for old, previous in prior.items()
            if old not in incoming
            and (
                (expected.trigger and expected.trigger == previous.trigger)
                or (expected.capability and expected.capability == previous.capability)
            )
        }
        predecessor.update(_RENAMED_BUNDLED_TEMPLATE_FILES.get(name, ()))
        predecessor = (predecessor - incoming.keys()) & (existing_names | prior.keys())
        linked.update(predecessor)
        occupant = existing.get(name.casefold())
        equal = occupant == name and _semantic(live / name) == expected.sha256
        if occupant and not equal and (occupant != name or not owned(name)):
            kept[name] = "the filename belongs to a local or unverified starter"
        elif not occupant and name in prior:
            kept[name] = "the previously installed starter was removed locally"
        elif any(not owned(old) for old in predecessor):
            kept[name] = "a renamed starter is locally owned or has no verified baseline"
        else:
            files = {old: None for old in predecessor}
            if not equal:
                files[name] = content[name]
            if files:
                changes[name] = Change(files, templates.get(name))
    for name in sorted(
        (prior.keys() | _RETIRED_BUNDLED_TEMPLATE_FILES.keys()) - incoming.keys() - linked
    ):
        if name not in existing_names:
            continue
        if owned(name):
            changes[name] = Change({name: None})
        else:
            kept[name] = (
                "retirement skipped because the local copy differs or has no verified baseline"
            )

    # A held update keeps its current trigger. Recheck dependent updates until
    # every accepted change has a free trigger in the final expansion set.
    while changes:
        affected = {name for change in changes.values() for name in change.files}
        holds = [
            name
            for name, change in changes.items()
            if change.template
            and change.template.trigger
            and (
                change.template.trigger in reserved
                or owners[change.template.trigger] - affected - {name}
            )
        ]
        if not holds:
            break
        for name in holds:
            kept[name] = (
                "its trigger belongs to a Local only template"
                if templates[name].trigger in private_triggers
                else "its trigger already belongs to another local or Espanso command"
            )
            del changes[name]

    files = {path: raw for change in changes.values() for path, raw in change.files.items()}
    final = [t for t in local if t._path.relative_to(live).as_posix() not in files]
    final.extend(templates[name] for name in files if name in templates and templates[name].trigger)
    if any(w.severity == "error" for w in validate_triggered_templates(final)):
        raise SyncError("The prospective expansion set is invalid. Run espansr validate.")
    # Keep verified predecessors of skipped changes so later runs make the
    # same ownership decision, including after a rename or retirement.
    next_baseline = {
        name: value
        for name, value in prior.items()
        if name not in files and (name in existing_names or name in incoming or name in linked)
    }
    next_baseline.update(
        (name, expected)
        for name, expected in incoming.items()
        if name not in kept and (name in files or current.get(name) == expected.sha256)
    )
    return files, final, next_baseline, kept


def _before(path: Path) -> bytes | None:
    if path.is_symlink():
        raise SyncError("A managed path is linked. The previous configuration was kept.")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _replace(path: Path, data: bytes | None) -> None:
    if data is None:
        path.unlink(missing_ok=True)
    else:
        atomic_write_bytes(path, data)


def _commit(
    updates: dict[Path, bytes | None],
    expected: dict[Path, bytes | None],
    match_dir: Path | None,
    launchers: dict[Path, tuple[str, Callable[[], bool]]],
):
    from espansr.integrations.espanso import reload_managed_matches

    applied = {}
    try:
        for path, after in updates.items():
            before = expected[path]
            if _before(path) != before:
                raise SyncError("A file changed during Sync. Retry after the other edit finishes.")
            if after != before:
                _replace(path, after)
                applied[path] = after
        for path, (label, generate) in launchers.items():
            if _before(path) != expected[path]:
                raise SyncError(f"{label}: the match file changed during setup.")
            try:
                if not generate():
                    raise SyncError(f"{label}: failed to write the Espanso match file.")
            finally:
                after = _before(path)
                if after != expected[path]:
                    applied[path] = after
        if match_dir is not None and any(path.parent == match_dir for path in applied):
            if not reload_managed_matches():
                raise SyncError("Espanso could not reload the new matches.")
    except BaseException:
        complete = True
        for path, after in reversed(list(applied.items())):
            try:
                if _before(path) == after:
                    _replace(path, expected[path])
                else:
                    complete = False
            except (OSError, SyncError):
                complete = False
        if match_dir is not None and any(path.parent == match_dir for path in applied):
            if not reload_managed_matches():
                complete = False
        if not complete:
            raise SyncError("Sync stopped and rollback needs attention. Check Espanso and retry.")
        raise


def shared_store_lock(live: Path):
    """Serialize official fetches, setup and writes to the managed expansion file."""
    return exclusive_file_lock(_definition_path(live.parent, "shared-starters.lock"), timeout=15)


def project_starters(
    bundled: Path,
    live: Path,
    match_dir: Path | None,
    *,
    launchers: dict[str, tuple[str, Callable[[], bool]]] | None = None,
) -> SyncResult:
    with shared_store_lock(live):
        return _project_starters(bundled, live, match_dir, launchers=launchers)


def _project_starters(
    bundled: Path,
    live: Path,
    match_dir: Path | None,
    *,
    official_revision: str | None = None,
    launchers: dict[str, tuple[str, Callable[[], bool]]] | None = None,
) -> SyncResult:
    """Preflight and update the starter store and its expansion file together."""
    from espansr.core.templates import (
        BundledTemplateReport,
        _preserved_starter_change,
    )
    from espansr.integrations.espanso import _publish_capability_catalog, render_matches

    state_path = _definition_path(live.parent, _STATE)
    state = _state(live)
    source, revision = (
        (bundled, official_revision) if official_revision else select_bundle(bundled, live)
    )
    prior = _prior(live, state)
    withdrawn = withdraw_private_publication(source, live)
    if withdrawn is False:
        raise SyncError("Could not withdraw a capability catalog that describes a Local only item.")
    before_files = {}
    for path in (*live.glob("*.json"), *(live / WORKFLOWS_SUBDIR).glob("*.json")):
        if path.is_file() and not path.is_symlink():
            before_files[path] = _before(path)
    files, templates, baseline, kept = _plan(live, source, prior, match_dir)
    preserved = BundledTemplateReport()
    for name in sorted(preserved_starters(live).keys() & kept.keys()):
        incoming = source / name
        if incoming.is_file():
            skipped = _preserved_starter_change(name, incoming, live / name)
            if skipped:
                preserved.skipped_preserved.append(skipped)
    if official_revision:
        cached = _cache_path(live, official_revision)
        if not cached.exists():
            cached.parent.mkdir(parents=True, exist_ok=True)
            # Both paths are inside the same configuration filesystem.
            os.replace(source, cached)
        source = cached
        for skipped in preserved.skipped_preserved:
            skipped.bundled_path = cached / skipped.filename
    updates = {_definition_path(live, name): raw for name, raw in files.items()}
    updates[state_path] = json.dumps(
        {
            "official_revision": official_revision or state.get("official_revision"),
            "baselines": {name: asdict(value) for name, value in sorted(baseline.items())},
        },
        indent=2,
    ).encode()
    expected = {p: before_files.get(p) for p in updates if p != state_path}
    expected[state_path] = _before(state_path)
    managed_launchers = {}
    if match_dir is not None:
        output = _definition_path(match_dir, "espansr.yml")
        expected[output] = _before(output)
        updates[output] = render_matches(templates)
        for filename, generator in (launchers or {}).items():
            path = _definition_path(match_dir, filename)
            expected[path] = _before(path)
            managed_launchers[path] = generator
    _commit(updates, expected, match_dir, managed_launchers)
    notes = describe_skipped_preserved(preserved)
    if withdrawn:
        notes.append("Withdrew a capability catalog that described a Local only item.")
    if match_dir is not None:
        note = _publish_capability_catalog(source, live, revision=revision)
        if note:
            notes.append(note)
    applied = {
        name: (
            "retired unchanged starter"
            if raw is None
            else "updated" if live / name in before_files else "installed"
        )
        for name, raw in files.items()
    }
    return SyncResult(revision, applied, kept, notes)


def _checkout_note(revision: str) -> str:
    from espansr.core.install_meta import infer_repo_dir, load_install_meta

    meta = load_install_meta()
    checkout = Path(meta.repo_dir) if meta else infer_repo_dir()
    if checkout is not None:
        try:
            # Git status can launch an external clean filter while inspecting
            # worktree bytes. Avoid it when the checkout config defines one.
            try:
                filters = _git(checkout, "config", "--name-only", "--get-regexp", r"^filter\.")
            except subprocess.CalledProcessError as exc:
                if exc.returncode != 1:
                    raise
                filters = b""
            if filters:
                return (
                    "Development checkout skipped because its status uses configured Git filters."
                )
            if _git(
                checkout,
                "status",
                "--porcelain",
                "--untracked-files=all",
                "--ignore-submodules=all",
            ).strip():
                return "Development checkout skipped because it has local changes."
            if _git(checkout, "rev-parse", "HEAD").decode().strip() != revision:
                return (
                    "Development checkout skipped because its revision differs from official main."
                )
        except (OSError, subprocess.SubprocessError):
            return "Development checkout skipped because its Git status could not be verified."
    return "Shared templates were synced independently of the application checkout."


def sync_official() -> SyncResult:
    """Shared entry point for the CLI, GUI and generated trigger."""
    from espansr.core.config import get_templates_dir
    from espansr.integrations.espanso import get_match_dir

    try:
        live = get_templates_dir()
        match = get_match_dir()
        if match is None:
            raise SyncError("Could not find the Espanso match directory. Run espansr setup first.")
        with (
            shared_store_lock(live),
            tempfile.TemporaryDirectory(prefix="espansr-fetch-", dir=live.parent) as temporary,
        ):
            source, revision = _fetch(Path(temporary))
            result = _project_starters(source, live, match, official_revision=revision)
        result.notes.append(_checkout_note(revision))
        return result
    except SyncError:
        raise
    except (OSError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        raise SyncError("Shared Sync stopped. Check the local configuration and retry.") from exc
