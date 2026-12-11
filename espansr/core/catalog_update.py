"""Keep cold catalog readers on a verified generation during a bundled update."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from espansr.core.atomic import atomic_write_bytes, atomic_write_json, exclusive_file_lock
from espansr.core.capability_catalog import (
    PUBLICATION_PATH,
    QUALIFYING_INSTALLED,
    _definition_path,
    _publish_catalog,
    build_catalog,
    read_publication,
    source_revision,
    sync_workflow_projection,
    withdraw_private_publication,
)
from espansr.core.templates import (
    BundledTemplateApplyResult,
    TemplateManager,
    apply_bundled_template_report,
    build_bundled_template_report,
)
from espansr.core.workflows import WORKFLOWS_SUBDIR
from espansr.integrations.validate import validate_triggered_templates

UPDATE = Path("_meta/catalog-update")
JOURNAL = UPDATE / "pending.json"
INTERFACE = "espansr-catalog-update-v1"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _member_bytes(root: Path, relative: str | Path) -> bytes | None:
    try:
        return _definition_path(root, relative).read_bytes()
    except FileNotFoundError:
        return None


def _prior_members(root: Path, previous_digest: str) -> dict:
    raw = _member_bytes(root, JOURNAL)
    if raw is None:
        return {}
    journal = json.loads(raw)
    if (
        not isinstance(journal, dict)
        or journal.get("interface") != INTERFACE
        or not isinstance(journal.get("members"), dict)
    ):
        raise ValueError("Unreadable catalog update record.")
    return journal["members"] if journal.get("previous_catalog_sha256") == previous_digest else {}


def _prepare_previous(root: Path, previous: dict, future: dict) -> bool:
    """Save only a current, public, exact previous member with a verified successor."""
    prior = _prior_members(root, previous["catalog_sha256"])
    incoming = {entry["path"]: entry for entry in future["entries"]}
    members = {}
    complete = True
    for entry in previous["entries"]:
        name = entry["path"]
        before = entry["installed"]["byte_sha256"]
        live = _member_bytes(root, name)
        observed = _sha(live) if live is not None else None
        saved = None
        if observed == before:
            saved = live
        else:
            recorded = prior.get(name)
            if (
                observed
                and isinstance(recorded, dict)
                and recorded.get("before_sha256") == before
                and recorded.get("after_sha256") == observed
                and re.fullmatch("[0-9a-f]{64}", before)
            ):
                saved = _member_bytes(root, UPDATE / f"{before}.bin")
                if saved is not None and _sha(saved) != before:
                    saved = None
        if saved is None:
            complete = False
            continue
        candidate = incoming.get(name)
        if not candidate or candidate.get("id") != entry["id"]:
            continue
        after = candidate["installed"].get("byte_sha256")
        if after == before or future["publication"] != "qualified":
            continue
        backup = _definition_path(root, UPDATE / f"{before}.bin")
        if not backup.is_file() or _sha(backup.read_bytes()) != before:
            atomic_write_bytes(backup, saved)
        members[name] = {"before_sha256": before, "after_sha256": after}
    if future["publication"] == "qualified" and members:
        atomic_write_json(
            _definition_path(root, JOURNAL),
            {
                "interface": INTERFACE,
                "previous_catalog_sha256": previous["catalog_sha256"],
                "members": members,
            },
        )
    return complete


def _finish(root: Path) -> None:
    _definition_path(root, JOURNAL).unlink(missing_ok=True)
    directory = _definition_path(root, UPDATE)
    for file in directory.glob("*.bin"):
        if re.fullmatch(r"[0-9a-f]{64}\.bin", file.name):
            _definition_path(root, UPDATE / file.name).unlink(missing_ok=True)


def _replacements(source: Path, installed: Path, report, force: bool) -> dict[str, Path]:
    replacements = {}
    for entry in report.entries:
        if entry.status in {"missing_local", "changed_local", "renamed_local"} or (
            force and entry.status == "invalid_local"
        ):
            target = (entry.target_path or entry.local_path).relative_to(installed)
            replacements[target.as_posix()] = _definition_path(
                source, entry.bundled_path.relative_to(source)
            )
    for wf in (source / WORKFLOWS_SUBDIR).glob("*.json"):
        name = wf.relative_to(source)
        replacements[name.as_posix()] = _definition_path(source, name)
    return replacements


def _validate_local_overlays(installed: Path, replacements: dict[str, Path], report) -> None:
    manager = TemplateManager(installed)
    replaced = {installed / name for name in replacements}
    removed = {
        entry.local_path
        for entry in report.entries
        if entry.status in {"retired_local", "renamed_local"}
    }
    changed = replaced | removed
    prospective = [t for t in manager.iter_with_triggers() if t._path not in changed]
    for name, path in replacements.items():
        if len(Path(name).parts) == 1:
            template = manager.load(path)
            if template is None:
                raise CatalogPreflightError(f"Invalid proposed bundled template: {name}.")
            prospective.append(template)
    if any(w.severity == "error" for w in validate_triggered_templates(prospective)):
        # Local-only user names and prompt text must not enter this diagnostic.
        raise CatalogPreflightError("Invalid prospective trigger set. Check espansr validate.")


def project_catalog(source: Path, installed: Path, *, force: bool = False, adopt=()):
    """Preflight the intended files, commit one envelope, then retire superseded names.

    Initial/local-only installs can still expand their own templates while no
    shared generation qualifies. A healthy publication is never advanced
    piecemeal for an update already known to be unqualified. Preserved
    starters are never rewritten: the update skips them, publishes their
    installed copies as ``preserved`` and lists the skipped change in the
    report's ``skipped_preserved``. Filenames in *adopt* are preserved starters
    the user asked to update in this run.
    """
    empty = BundledTemplateApplyResult()
    lock = _definition_path(installed, UPDATE.parent / "catalog-update.lock")
    with exclusive_file_lock(lock, timeout=10):
        report = build_bundled_template_report(installed, source, adopt=adopt)
        if report.errors:
            return report, empty
        try:
            inputs = {
                path: _member_bytes(installed, path.relative_to(installed))
                for entry in report.entries
                if entry.status != "up_to_date"
                for path in (entry.local_path, entry.target_path)
                if path is not None
            }
            withdrawn = withdraw_private_publication(source, installed)
            if withdrawn is False:
                raise ValueError("Catalog withdrawal failed. Check the installed publication.")
            if withdrawn:
                _finish(installed)
            previous = None
            if _definition_path(installed, PUBLICATION_PATH).is_file():
                try:
                    previous = read_publication(installed)
                except ValueError:
                    # An invalid envelope cannot supply recovery bytes. A
                    # newly qualified generation can still repair the install.
                    pass
            revision = source_revision(source)
            replacements = _replacements(source, installed, report, force)
            future = build_catalog(
                source, installed, revision=revision, projected_paths=replacements
            )
            qualified = future["publication"] == "qualified"
            if qualified:
                _validate_local_overlays(installed, replacements, report)
            if previous and _prepare_previous(installed, previous, future) and not qualified:
                raise qualification_error(future, "last complete publication retained")
            # Keep the previous members at their live paths until the incoming
            # envelope is committed, including during rename or retirement.
            deferred = {}
            result = apply_bundled_template_report(
                report,
                TemplateManager(installed),
                force_invalid_local=force,
                deferred_removals=deferred if previous and qualified else None,
                expected_files=inputs,
            )
            sync_workflow_projection(source, installed)
            if qualified and not result.skipped_invalid:
                _publish_catalog(source, installed, revision=revision)
                for path, previously in deferred.items():
                    verified = _definition_path(installed, path.relative_to(installed))
                    if _member_bytes(installed, path.relative_to(installed)) == previously:
                        verified.unlink()
                if deferred:
                    _publish_catalog(source, installed, revision=revision)
                _finish(installed)
            return report, result
        except (OSError, ValueError) as exc:
            if withdraw_private_publication(source, installed):
                _finish(installed)
            # Parse errors can contain local input. Only our fixed diagnostics
            # and reviewed canonical definition names belong in operator output.
            if isinstance(exc, CatalogPreflightError):
                report.errors.append(str(exc))
            else:
                report.errors.append(
                    "Catalog projection stopped. Check the installed catalog and retry refresh."
                )
            return report, empty


class CatalogPreflightError(ValueError):
    pass


def qualification_error(catalog: dict, publication_status: str) -> CatalogPreflightError:
    names = [
        entry["path"]
        for entry in catalog["entries"]
        if not entry.get("usable") or entry["installed"].get("status") not in QUALIFYING_INSTALLED
    ]
    return CatalogPreflightError(
        "Catalog unqualified: "
        + (", ".join(names[:5]) or "no qualifying definitions")
        + (f" (+{len(names) - 5} more)" if len(names) > 5 else "")
        + f". The proposed update was not promoted; {publication_status}."
    )
