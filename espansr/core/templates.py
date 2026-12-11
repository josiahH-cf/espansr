"""Template management for espansr.

Handles loading, saving, and rendering JSON templates.
Templates are stored as individual JSON files in the templates directory.
Version history is stored in _versions/ subdirectory.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Collection, Dict, Generator, List, Literal, NamedTuple, Optional

from espansr.core.atomic import atomic_copy, atomic_write_json
from espansr.core.config import get_config, get_templates_dir


@dataclass
class Variable:
    """A variable/placeholder in a template.

    Attributes:
        name: Variable identifier used in content placeholders.
        label: Display label for UI/forms.
        default: Default value.
        multiline: Whether to use multiline input (form type only).
        type: Variable type - "form" (default), "date", etc.
        params: Type-specific parameters (e.g., {"format": "%Y-%m-%d"} for date).
    """

    name: str
    label: str = ""
    default: str = ""
    multiline: bool = False
    type: str = "form"  # "form", "date"
    params: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.label:
            self.label = self.name.replace("_", " ").title()

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        d = {"name": self.name, "label": self.label}
        if self.default:
            d["default"] = self.default
        if self.multiline:
            d["multiline"] = True
        if self.type != "form":
            d["type"] = self.type
        if self.params:
            d["params"] = self.params
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Variable":
        """Create from dictionary."""
        label = data.get("label", "")
        if label is None or isinstance(label, (dict, list)):
            label = str(label) if label not in (None, {}) else ""
        elif not isinstance(label, str):
            label = str(label)
        default = data.get("default", "")
        if default is None or isinstance(default, (dict, list)):
            default = str(default) if default not in (None, {}) else ""
        elif not isinstance(default, str):
            default = str(default)
        return cls(
            name=data.get("name", ""),
            label=label,
            default=default,
            multiline=data.get("multiline", False),
            type=data.get("type", "form"),
            params=data.get("params", {}),
        )


@dataclass
class Template:
    """A prompt template.

    Capability metadata (``capability_id`` through ``output_contract``) is
    additive and optional: it powers discovery, workflow manifests, and
    output-contract validation, and never flows into generated Espanso YAML.
    """

    name: str
    content: str
    description: str = ""
    trigger: str = ""  # Espanso trigger (e.g., ":review")
    category: str = ""
    stage: str = ""
    variables: List[Variable] = field(default_factory=list)
    refinements: List[str] = field(default_factory=list)
    next_triggers: List[str] = field(default_factory=list)
    replaces: List[str] = field(default_factory=list)
    deprecated: bool = False
    capability_id: str = ""  # Stable identity referenced by workflow manifests
    intent_tags: List[str] = field(default_factory=list)
    accepts: List[str] = field(default_factory=list)  # Artifact types consumed
    produces: List[str] = field(default_factory=list)  # Artifact types produced
    use_when: str = ""
    avoid_when: str = ""
    output_contract: Dict[str, Any] = field(default_factory=dict)
    execution: Dict[str, Any] = field(default_factory=dict)  # Declaration, never availability
    publish_definition: bool = False  # Explicit reusable source-content publication
    local_only: bool = False  # Expands here; espansr never pushes, syncs, delivers, or catalogs it

    # Internal: path to the JSON file (set when loaded from disk)
    _path: Optional[Path] = field(default=None, repr=False)

    @property
    def filename(self) -> str:
        """Generate a safe filename from the template name."""
        safe = self.name.lower().replace(" ", "_")
        safe = re.sub(r"[^a-z0-9_]", "", safe)
        return f"{safe}.json"

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        d = {
            "name": self.name,
            "content": self.content,
        }
        if self.description:
            d["description"] = self.description
        if self.trigger:
            d["trigger"] = self.trigger
        if self.category:
            d["category"] = self.category
        if self.stage:
            d["stage"] = self.stage
        if self.variables:
            d["variables"] = [v.to_dict() for v in self.variables]
        if self.refinements:
            d["refinements"] = self.refinements
        if self.next_triggers:
            d["next_triggers"] = self.next_triggers
        if self.replaces:
            d["replaces"] = self.replaces
        if self.deprecated:
            d["deprecated"] = True
        if self.capability_id:
            d["capability_id"] = self.capability_id
        if self.intent_tags:
            d["intent_tags"] = self.intent_tags
        if self.accepts:
            d["accepts"] = self.accepts
        if self.produces:
            d["produces"] = self.produces
        if self.use_when:
            d["use_when"] = self.use_when
        if self.avoid_when:
            d["avoid_when"] = self.avoid_when
        if self.output_contract:
            d["output_contract"] = self.output_contract
        if self.execution:
            d["execution"] = self.execution
        if self.publish_definition:
            d["publish_definition"] = True
        if self.local_only:
            d["local_only"] = True
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any], path: Optional[Path] = None) -> "Template":
        """Create from dictionary."""
        variables = [Variable.from_dict(v) for v in data.get("variables", [])]
        return cls(
            name=data.get("name", "Untitled"),
            content=data.get("content", ""),
            description=data.get("description", ""),
            trigger=data.get("trigger", ""),
            category=_coerce_optional_string(data.get("category", "")),
            stage=_coerce_optional_string(data.get("stage", "")),
            variables=variables,
            refinements=_coerce_string_list(data.get("refinements", [])),
            next_triggers=_coerce_string_list(data.get("next_triggers", [])),
            replaces=_coerce_string_list(data.get("replaces", [])),
            deprecated=_coerce_bool(data.get("deprecated", False)),
            capability_id=_coerce_optional_string(data.get("capability_id", "")),
            intent_tags=_coerce_string_list(data.get("intent_tags", [])),
            accepts=_coerce_string_list(data.get("accepts", [])),
            produces=_coerce_string_list(data.get("produces", [])),
            use_when=_coerce_optional_string(data.get("use_when", "")),
            avoid_when=_coerce_optional_string(data.get("avoid_when", "")),
            output_contract=_coerce_dict(data.get("output_contract", {})),
            execution=_coerce_dict(data.get("execution", {})),
            publish_definition=data.get("publish_definition") is True,
            # Anything but an explicit false keeps it private; sharing refuses it until fixed.
            local_only=data.get("local_only", False) is not False,
            _path=path,
        )

    def render(self, values: Dict[str, str]) -> str:
        """Render the template with the given variable values.

        Replaces {{variable_name}} placeholders with their values.

        Args:
            values: Dictionary of variable name -> value.

        Returns:
            Rendered template string.
        """
        result = self.content

        for var in self.variables:
            placeholder = f"{{{{{var.name}}}}}"
            value = values.get(var.name, var.default)
            result = result.replace(placeholder, value)

        # Remove any unreplaced placeholders
        result = re.sub(r"\{\{[^}]+\}\}", "", result)

        return result


def _coerce_optional_string(value: Any) -> str:
    """Return a stable string for optional template metadata."""
    if value is None or value == "":
        return ""
    if isinstance(value, (dict, list)):
        return ""
    return str(value)


def _coerce_string_list(value: Any) -> List[str]:
    """Return a clean list of strings from optional template metadata."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if item not in (None, "")]
    return []


def _coerce_bool(value: Any) -> bool:
    """Return a conservative boolean for optional template metadata."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _coerce_dict(value: Any) -> Dict[str, Any]:
    """Return a dict for optional structured metadata, dropping anything else."""
    if isinstance(value, dict):
        return value
    return {}


@dataclass
class TemplateVersion:
    """A versioned snapshot of a template."""

    version: int
    timestamp: str
    note: str
    template_data: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "version": self.version,
            "timestamp": self.timestamp,
            "note": self.note,
            "template_data": self.template_data,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TemplateVersion":
        """Create from dictionary."""
        return cls(
            version=data.get("version", 1),
            timestamp=data.get("timestamp", ""),
            note=data.get("note", ""),
            template_data=data.get("template_data", {}),
        )


class TemplateManager:
    """Manages template CRUD operations.

    Templates are stored as individual JSON files in the templates directory.
    Version history is stored in _versions/ subdirectory.
    """

    VERSIONS_DIR = "_versions"

    def __init__(self, templates_dir: Optional[Path] = None):
        """Initialize TemplateManager.

        Args:
            templates_dir: Directory for template files. Uses default if None.
        """
        self.templates_dir = templates_dir or get_templates_dir()
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        # Created lazily by the first version write, so a read-only manager
        # (for example one opened over the bundled templates/ checkout) never
        # leaves an empty _versions/ directory behind.
        self._versions_dir = self.templates_dir / self.VERSIONS_DIR

    def _version_dir_path(self, template: Template) -> Path:
        """Return a template's version history directory without creating it."""
        slug = template.filename.replace(".json", "")
        return self._versions_dir / slug

    def _get_version_dir(self, template: Template) -> Path:
        """Get the version history directory for a template, creating it on demand."""
        version_dir = self._version_dir_path(template)
        version_dir.mkdir(parents=True, exist_ok=True)
        return version_dir

    def _get_max_versions(self) -> int:
        """Get the maximum number of versions to keep per template."""
        config = get_config()
        return config.ui.max_template_versions

    def create_version(self, template: Template, note: str = "") -> Optional[TemplateVersion]:
        """Create a new version snapshot of a template."""
        version_dir = self._get_version_dir(template)

        existing_versions = self.list_versions(template)
        next_version = 1 if not existing_versions else existing_versions[-1].version + 1

        version = TemplateVersion(
            version=next_version,
            timestamp=datetime.now().isoformat(),
            note=note,
            template_data=template.to_dict(),
        )

        version_path = version_dir / f"v{next_version}.json"
        try:
            atomic_write_json(version_path, version.to_dict())
        except OSError as e:
            print(f"Error saving version: {e}")
            return None

        self._prune_versions(template)
        return version

    def backup_raw_file(self, path: Path, label: str = "backup") -> Optional[Path]:
        """Copy a raw template file into _versions/ without parsing it.

        This is used when a live template cannot be parsed as JSON but should be
        preserved before a forced overwrite.
        """
        backup_dir = self._versions_dir / path.stem
        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
        suffix = path.suffix or ".json"
        backup_path = backup_dir / f"{label}-{timestamp}{suffix}"
        try:
            atomic_copy(path, backup_path)
            return backup_path
        except OSError as e:
            print(f"Error backing up raw template file: {e}")
            return None

    def list_versions(self, template: Template) -> List[TemplateVersion]:
        """List all versions for a template, sorted ascending."""
        version_dir = self._version_dir_path(template)
        versions = []
        if not version_dir.is_dir():
            return versions

        for path in version_dir.glob("v*.json"):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                versions.append(TemplateVersion.from_dict(data))
            except (json.JSONDecodeError, OSError) as e:
                print(f"Warning: Failed to load version {path}: {e}")

        return sorted(versions, key=lambda v: v.version)

    def get_version(self, template: Template, version_num: int) -> Optional[TemplateVersion]:
        """Get a specific version of a template."""
        version_dir = self._version_dir_path(template)
        version_path = version_dir / f"v{version_num}.json"

        if not version_path.exists():
            return None

        try:
            with open(version_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return TemplateVersion.from_dict(data)
        except (json.JSONDecodeError, OSError) as e:
            print(f"Error loading version {version_num}: {e}")
            return None

    def restore_version(
        self, template: Template, version_num: int, create_backup: bool = True
    ) -> Optional[Template]:
        """Restore a template's content to a previous version.

        Sharing is not part of the content: the restored template is local only
        when the passed template or the file on disk is, whatever the snapshot
        says, so restoring never makes a private prompt shareable.
        """
        version = self.get_version(template, version_num)
        if not version:
            return None

        if create_backup:
            self.create_version(template, note=f"Backup before revert to v{version_num}")

        restored = Template.from_dict(version.template_data, path=template._path)
        on_disk = template._path is not None and is_kept_private(Path(template._path))
        restored.local_only = template.local_only or on_disk

        if self.save(restored):
            return restored
        return None

    def _prune_versions(self, template: Template) -> None:
        """Prune old versions to stay within the limit."""
        max_versions = self._get_max_versions()
        versions = self.list_versions(template)

        if len(versions) <= max_versions:
            return

        to_keep = set()

        if versions and versions[0].version == 1:
            to_keep.add(1)

        recent_count = max_versions - len(to_keep)
        for v in versions[-recent_count:]:
            to_keep.add(v.version)

        version_dir = self._version_dir_path(template)
        for v in versions:
            if v.version not in to_keep:
                version_path = version_dir / f"v{v.version}.json"
                try:
                    version_path.unlink()
                except OSError:
                    pass

    def delete_version_history(self, template: Template) -> bool:
        """Delete all version history for a template."""
        version_dir = self._version_dir_path(template)
        try:
            import shutil

            if version_dir.exists():
                shutil.rmtree(version_dir)
            return True
        except OSError as e:
            print(f"Error deleting version history: {e}")
            return False

    def list_all(self) -> List[Template]:
        """List all templates, sorted by name."""
        templates = []
        for path in self.templates_dir.glob("**/*.json"):
            parts = path.relative_to(self.templates_dir).parts
            if self.VERSIONS_DIR in parts or "_meta" in parts or ".git" in parts:
                continue
            try:
                template = self.load(path)
                if template:
                    templates.append(template)
            except Exception as e:
                print(f"Warning: Failed to load {path}: {e}")

        return sorted(templates, key=lambda t: t.name.lower())

    def iter_with_triggers(self) -> Generator[Template, None, None]:
        """Yield templates that have a non-empty trigger defined.

        Returns:
            Generator of Template objects with trigger fields set.
        """
        for template in self.list_all():
            if template.trigger:
                yield template

    def load(self, path: Path) -> Optional[Template]:
        """Load a template from a JSON file.

        A file that sharing refuses loads as local only, so saving it writes one
        exact ``true``. json keeps only the last of a repeated ``local_only``.
        """
        try:
            raw = Path(path).read_bytes()
            template = Template.from_dict(json.loads(raw.decode("utf-8")), path=path)
        except (json.JSONDecodeError, OSError) as e:
            print(f"Error loading template {path}: {e}")
            return None
        template.local_only = template.local_only or local_only_state_bytes(raw) != "shareable"
        return template

    def get(self, name: str) -> Optional[Template]:
        """Get a template by name."""
        safe_name = name.lower().replace(" ", "_")
        safe_name = re.sub(r"[^a-z0-9_]", "", safe_name)
        path = self.templates_dir / f"{safe_name}.json"

        if path.exists():
            return self.load(path)

        for template in self.list_all():
            if template.name.lower() == name.lower():
                return template

        return None

    def save(self, template: Template) -> bool:
        """Save a template to disk.

        Saving one as local only also withdraws a retained capability
        publication that still describes it, instead of leaving that to the
        next sync, which can stop before it publishes.
        """
        if template._path:
            path = template._path
        else:
            path = self.templates_dir / template.filename

        try:
            atomic_write_json(path, template.to_dict())
            template._path = path
        except OSError as e:
            print(f"Error saving template: {e}")
            return False
        if template.local_only:
            self._withdraw_private_publication()
        return True

    def _withdraw_private_publication(self) -> None:
        """Withdraw a retained capability publication that describes a private template."""
        from espansr.core.capability_catalog import PUBLICATION_PATH, withdraw_private_publication

        if withdraw_private_publication(get_bundled_templates_dir(), self.templates_dir) is False:
            print(
                f"Warning: {self.templates_dir / PUBLICATION_PATH} still describes a template "
                "marked local only and could not be removed. Connected tools can still read "
                "it; delete that file to stop sharing the template."
            )

    def delete(
        self,
        template: Template,
        *,
        create_backup: bool = True,
        note: str = "Backup before delete",
    ) -> bool:
        """Delete a template from disk, preserving a version snapshot by default."""
        if not template._path or not template._path.exists():
            return False

        try:
            if create_backup and self.create_version(template, note=note) is None:
                return False
            template._path.unlink()
            return True
        except OSError as e:
            print(f"Error deleting template: {e}")
            return False

    def create(
        self,
        name: str,
        content: str,
        description: str = "",
        trigger: str = "",
        variables: Optional[List[Dict[str, Any]]] = None,
    ) -> Template:
        """Create and save a new template."""
        var_list = []
        if variables:
            var_list = [Variable.from_dict(v) for v in variables]

        template = Template(
            name=name,
            content=content,
            description=description,
            trigger=trigger,
            variables=var_list,
        )

        self.save(template)
        return template

    def list_folders(self) -> List[str]:
        """List all category folders."""
        folders = []
        for path in self.templates_dir.iterdir():
            if path.is_dir() and path.name not in (self.VERSIONS_DIR, "_meta"):
                folders.append(path.name)
        return sorted(folders, key=str.lower)

    def create_folder(self, name: str) -> bool:
        """Create a new category folder."""
        safe_name = re.sub(r"[^a-zA-Z0-9_ -]", "", name).strip()
        if not safe_name:
            return False

        folder_path = self.templates_dir / safe_name
        if folder_path.exists():
            return False

        try:
            folder_path.mkdir(parents=True, exist_ok=True)
            return True
        except OSError:
            return False

    def delete_folder(self, name: str) -> tuple[bool, str]:
        """Delete a category folder (must be empty)."""
        folder_path = self.templates_dir / name
        if not folder_path.exists() or not folder_path.is_dir():
            return False, "Folder does not exist."

        templates_in_folder = list(folder_path.glob("*.json"))
        if templates_in_folder:
            return (
                False,
                f"Cannot delete folder '{name}' because it contains "
                f"{len(templates_in_folder)} template(s). Move or delete them first.",
            )

        try:
            folder_path.rmdir()
            return True, ""
        except OSError as e:
            return False, str(e)

    def get_template_folder(self, template: Template) -> str:
        """Get the folder name for a template."""
        if not template._path:
            return ""

        parent = template._path.parent
        if parent == self.templates_dir:
            return ""
        return parent.name

    def save_to_folder(self, template: Template, folder: str = "") -> bool:
        """Save a template to a specific folder."""
        if folder:
            target_dir = self.templates_dir / folder
            target_dir.mkdir(parents=True, exist_ok=True)
        else:
            target_dir = self.templates_dir

        old_path = template._path
        new_path = target_dir / template.filename

        try:
            atomic_write_json(new_path, template.to_dict())

            if old_path and old_path != new_path and old_path.exists():
                old_path.unlink()

            template._path = new_path
        except OSError as e:
            print(f"Error saving template: {e}")
            return False
        if template.local_only:
            self._withdraw_private_publication()
        return True


# Global template manager instance
_template_manager: Optional[TemplateManager] = None


def get_template_manager() -> TemplateManager:
    """Get the global TemplateManager instance."""
    global _template_manager
    if _template_manager is None:
        _template_manager = TemplateManager()
    return _template_manager


_LOCAL_ONLY_MARK = re.compile(r'"local_only"\s*:\s*true\b')

# "private": marked local only. "shareable": valid JSON whose local_only is
# absent or false. "unknown": unreadable, not a JSON object without the mark,
# or a local_only that is not exactly true or false; sharing refuses it.
LocalOnlyState = Literal["private", "shareable", "unknown"]


def local_only_state(path: Path) -> LocalOnlyState:
    """Return whether the template JSON at *path* may be shared.

    Fails closed: a file that does not parse (a stray comma, UTF-16 from
    PowerShell 5's ``Out-File``) but still spells ``"local_only": true`` stays
    private, and one whose privacy cannot be read is ``"unknown"``.
    """
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return "unknown"
    return local_only_state_bytes(raw)


def _template_codec(raw: bytes) -> str:
    """UTF-16 after a UTF-16 byte-order mark, otherwise UTF-8 (a BOM allowed)."""
    return "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"


def template_object(raw: bytes) -> Optional[dict]:
    """The JSON object in a template's bytes, decoded as the privacy rule decodes them."""
    try:
        data = json.loads(raw.decode(_template_codec(raw)))
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return None
    return data if isinstance(data, dict) else None


def local_only_state_bytes(raw: bytes) -> LocalOnlyState:
    """The rule of :func:`local_only_state` for a template's raw bytes."""
    codec = _template_codec(raw)
    try:
        text = raw.decode(codec)
    except UnicodeDecodeError:
        # Bytes the loader cannot read are never shareable; only a mark still
        # legible in them keeps the file private rather than unknown.
        legible = raw.decode(codec, errors="replace")
        return "private" if _LOCAL_ONLY_MARK.search(legible) else "unknown"
    objects: List[list] = []  # key/value pairs of each object, the outermost last

    def remember(pairs: list) -> dict:
        objects.append(pairs)
        return dict(pairs)

    try:
        data = json.loads(text, object_pairs_hook=remember)
    except (ValueError, RecursionError):
        return "private" if _LOCAL_ONLY_MARK.search(text) else "unknown"
    if not isinstance(data, dict):
        return "unknown"
    values = [value for key, value in objects[-1] if key == "local_only"]
    if not values:
        return "shareable"
    if len(values) == 1 and values[0] is True:  # identity: 1 == True in Python
        return "private"
    return "shareable" if len(values) == 1 and values[0] is False else "unknown"


def is_local_only_file(path: Path) -> bool:
    """Return True when the template JSON at *path* is marked ``local_only``."""
    return local_only_state(path) == "private"


def is_local_only_bytes(raw: bytes) -> bool:
    """The rule of :func:`is_local_only_file` for a template's raw bytes."""
    return local_only_state_bytes(raw) == "private"


class TemplatePrivacy(NamedTuple):
    """Templates under a root that espansr must not share, sorted."""

    private: List[Path]  # marked local only
    unknown: List[Path]  # privacy unreadable or invalid: sharing refuses until fixed


def scan_template_privacy(root: Path) -> TemplatePrivacy:
    """Classify every template under *root*, walked like ``list_all``.

    Sync, remote push, delivery, catalog publication, and bundled
    reconciliation never share a private template, and the sharing paths stop
    while any template's privacy is unknown.
    """
    root = Path(root)
    private: List[Path] = []
    unknown: List[Path] = []
    if not root.is_dir():
        return TemplatePrivacy(private, unknown)
    skipped = {TemplateManager.VERSIONS_DIR, "_meta", ".git"}
    for path in sorted(root.glob("**/*.json")):
        if skipped.intersection(path.relative_to(root).parts) or not path.is_file():
            continue
        state = local_only_state(path)
        if state != "shareable":
            (private if state == "private" else unknown).append(path)
    return TemplatePrivacy(private, unknown)


def local_only_template_paths(root: Path) -> List[Path]:
    """Return every template under *root* marked local only."""
    return scan_template_privacy(root).private


def is_kept_private(path: Path) -> bool:
    """Marked local only, or a ``local_only`` that is set but not exactly false.

    Starter updates and the catalog treat these as private, a repeated
    ``local_only`` included. A file that does not parse at all keeps their
    invalid-definition handling (the starters repair flow; an unqualified
    catalog keeps its last publication), and the sharing paths refuse it
    meanwhile.
    """
    state = local_only_state(path)
    if state != "unknown":
        return state == "private"
    try:
        data = json.loads(Path(path).read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return False
    # An object the rule calls unknown has local_only set, but not to one exact false.
    return isinstance(data, dict) and "local_only" in data


def private_template_triggers(root: Path) -> Dict[str, List[Path]]:
    """Triggers owned by a template kept private anywhere in the live store.

    Uses the live listing's population (every folder; not ``_versions``,
    ``_meta`` or ``.git``), so a private template moved into a folder still
    owns its trigger: starter seeding and updates never add a public copy
    beside it.
    """
    owners: Dict[str, List[Path]] = {}
    root = Path(root)
    if not root.is_dir():
        return owners
    skipped = {TemplateManager.VERSIONS_DIR, "_meta", ".git"}
    for path in sorted(root.glob("**/*.json")):
        if skipped.intersection(path.relative_to(root).parts) or not path.is_file():
            continue
        if not is_kept_private(path):
            continue
        try:
            data = json.loads(path.read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            continue
        trigger = data.get("trigger") if isinstance(data, dict) else None
        if isinstance(trigger, str) and trigger.strip():
            owners.setdefault(trigger.strip(), []).append(path)
    return owners


def preserved_starters(templates_dir: Path) -> dict[str, str]:
    """Return existing starters selected for preservation and their triggers."""
    policy = templates_dir.parent / "preserved-starters.json"
    if policy.is_symlink():
        raise ValueError("preserved-starters.json must be a regular file.")
    try:
        names = json.loads(policy.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError("Could not read preserved-starters.json.") from exc
    if not isinstance(names, list) or any(
        not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*[.]json", name)
        for name in names
    ):
        raise ValueError("preserved-starters.json must contain a list of top-level JSON filenames.")

    keep = {}
    for path in templates_dir.glob("*.json"):
        if path.name not in names:
            continue
        try:
            data = _load_template_object(path)
        except ValueError as exc:
            raise ValueError("A selected preserved starter is unreadable or invalid JSON.") from exc
        keep[path.name] = _coerce_optional_string(data.get("trigger", "")).strip()
    return keep


def starter_trigger_is_kept(bundled_path: Path, kept_triggers: set[str]) -> bool:
    """Whether an existing protected template already owns this starter's trigger."""
    try:
        trigger = _coerce_optional_string(_load_template_object(bundled_path).get("trigger", ""))
    except ValueError:
        return False
    return trigger.strip() in kept_triggers


def get_bundled_templates_dir(anchor_path: Optional[Path | str] = None) -> Path:
    """Get the path to the bundled templates directory.

    Prefers a repo-level ``templates/`` directory when running from source and
    falls back to packaged template data when installed from a wheel.
    """
    anchor = Path(anchor_path) if anchor_path is not None else Path(__file__)
    search_root = anchor.resolve().parent
    for parent in (search_root, *search_root.parents):
        candidate = parent / "templates"
        if candidate.is_dir():
            return candidate

    from importlib.resources import files

    pkg_path = files("espansr").joinpath("..", "templates")
    return Path(str(pkg_path))


@dataclass
class BundledTemplateStatus:
    """Comparison result for a bundled template filename."""

    filename: str
    status: str
    bundled_path: Optional[Path]
    local_path: Path
    detail: str = ""
    target_path: Optional[Path] = None


@dataclass
class PreservedStarterChange:
    """A bundled starter update skipped because the live copy is a preserved starter.

    Listing a filename in ``preserved-starters.json`` marks the live copy as the
    user's own. Updates skip it and report the bundled version they did not
    install, so the user can apply it later with ``espansr starters --adopt``.
    Only names, paths, digests and changed field names are kept: the user's
    copy may hold private values, so its text never enters a report.
    """

    filename: str
    bundled_path: Path
    local_path: Path
    bundled_sha256: str
    local_sha256: str
    fields: List[str] = field(default_factory=list)

    @property
    def adopt_command(self) -> str:
        return f"espansr starters --adopt {self.filename}"


@dataclass
class BundledTemplateReport:
    """Drift report between bundled templates and the local live store."""

    entries: List[BundledTemplateStatus] = field(default_factory=list)
    # The user's own files that no bundled starter manages (not the Local only flag).
    unbundled: List[Path] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)
    # Bundled updates skipped because the live copy is a preserved starter.
    skipped_preserved: List[PreservedStarterChange] = field(default_factory=list)
    # Preserved starters whose bundled version this run applies (the user asked).
    adopted: list[str] = field(default_factory=list)

    def has_drift(self) -> bool:
        """Return True when bundled templates differ from the local store."""
        return any(
            entry.status
            in {
                "missing_local",
                "changed_local",
                "invalid_local",
                "renamed_local",
                "retired_local",
            }
            for entry in self.entries
        )

    def has_applyable_changes(self) -> bool:
        """Return True when there are bundled changes that can be written safely."""
        return any(
            entry.status in {"missing_local", "changed_local", "renamed_local", "retired_local"}
            for entry in self.entries
        )


@dataclass
class BundledTemplateApplyResult:
    """Summary of a bundled-template apply operation."""

    copied: int = 0
    updated: int = 0
    migrated: int = 0
    retired: int = 0
    forced: int = 0
    skipped_invalid: List[BundledTemplateStatus] = field(default_factory=list)


_RENAMED_BUNDLED_TEMPLATE_FILES = {
    "explain_context_comprehensively.json": (
        "plain.json",
        "dumb.json",
    ),
    "gaps.json": (
        "explain_gaps_comprehensively_pt_2.json",
        "principles.json",
        "first_principles_analysis.json",
    ),
    "reality.json": ("reality_audit.json",),
    "project_init_llm.json": ("project_init.json",),
    "sanitize.json": ("hide_ai.json",),
    "docs_qa.json": ("qa_docs.json",),
    "telegram.json": ("pocket_note.json",),
    "work_merge.json": ("work_merge_safe.json",),
    "cliche.json": ("humanize.json",),
}

# Bundled starter templates that were removed from the product. A copy seeded
# into a user's live template store by an earlier install is retired during
# starter reconciliation: the live file is backed up through the versions
# mechanism and then deleted. Historical rename aliases are listed too so a
# store that never migrated to the canonical filename is still cleaned up. The
# trigger is a non-user-facing identity guard only — a live file is retired just
# when it still carries the removed bundled trigger, so an unrelated user
# template that merely reuses one of these filenames is preserved.
_RETIRED_BUNDLED_TEMPLATE_FILES = {
    "feat.json": ":feat",
    "feat_plan.json": ":feat-plan",
    "feat_runner.json": ":feat-runner",
    "feedback_loop.json": ":feedback-loop",
    "agent_scaffold.json": ":agent-scaffold",
    "merge.json": ":merge",
    "rebase.json": ":rebase",
    "save.json": ":save",
    "pocket_system.json": ":pocket-system",
    "distill.json": ":distill",
    "summarize.json": ":summarize",
    "feature_new.json": ":feature-new",
    "feature_scope.json": ":feature-scope",
    "feature_next.json": ":feature-next",
    "feature_continue.json": ":continue",
    "feature_init.json": ":feature-init",
    "project_scaffold.json": ":project-scaffold",
    "scaffold_feature_process.json": ":scaffold-feature-process",
    "pocket.json": ":pocket",
    "git_sync_sh.json": ":git-sync-sh",
    "git_sync_ps.json": ":git-sync-ps",
    "refresh_espansr_sh.json": ":refresh-espansr-sh",
    "refresh_espansr_ps.json": ":refresh-espansr-ps",
}


def _load_template_object(path: Path) -> Dict[str, Any]:
    """Load a template JSON object from disk."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path.name}: {exc}") from exc
    except OSError as exc:
        raise ValueError(f"Cannot read {path.name}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected a JSON object, got {type(data).__name__}")

    return data


def _normalize_template_object(data: Dict[str, Any]) -> str:
    """Return a stable serialized form for semantic comparison."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _collect_local_trigger_owners(local_paths: Dict[str, Path]) -> Dict[str, List[Path]]:
    """Return local JSON files grouped by trigger, skipping unreadable files."""
    owners: Dict[str, List[Path]] = {}
    for path in local_paths.values():
        try:
            data = _load_template_object(path)
        except ValueError:
            continue

        trigger = _coerce_optional_string(data.get("trigger", ""))
        if trigger:
            owners.setdefault(trigger, []).append(path)
    return owners


def _renamed_trigger_collisions(
    trigger: str,
    new_filename: str,
    old_filenames: tuple[str, ...],
    local_trigger_owners: Dict[str, List[Path]],
) -> List[Path]:
    """Return local files that already own a renamed starter trigger."""
    allowed_names = {new_filename, *old_filenames}
    return [
        path for path in local_trigger_owners.get(trigger, []) if path.name not in allowed_names
    ]


def _retired_bundled_template_status(
    filename: str,
    bundled_path: Path,
    old_local_path: Path,
    target_path: Path,
) -> BundledTemplateStatus:
    """Return a status entry for an old renamed starter that should be retired."""
    return BundledTemplateStatus(
        filename=old_local_path.name,
        status="retired_local",
        bundled_path=bundled_path,
        local_path=old_local_path,
        target_path=target_path,
        detail=f"replaced by {filename}",
    )


def _collect_retired_bundled_template_entries(
    local_paths: Dict[str, Path],
    report: BundledTemplateReport,
) -> set[str]:
    """Queue retirement for bundled templates removed from the product.

    A previously installed copy is retired only when the live file still owns the
    removed bundled trigger, so a user template that merely reuses one of these
    filenames is preserved rather than deleted.
    """
    retired: set[str] = set()
    for filename, trigger in _RETIRED_BUNDLED_TEMPLATE_FILES.items():
        local_path = local_paths.get(filename)
        if local_path is None:
            continue
        try:
            local_obj = _load_template_object(local_path)
        except ValueError:
            # Unreadable file at a retired name: leave it for the user rather
            # than risk deleting unrelated work we cannot identify.
            continue
        if _coerce_optional_string(local_obj.get("trigger", "")) != trigger:
            continue
        report.entries.append(
            BundledTemplateStatus(
                filename=filename,
                status="retired_local",
                bundled_path=None,
                local_path=local_path,
                target_path=local_path,
                detail="retired bundled prompt removed from espansr",
            )
        )
        retired.add(filename)
    return retired


def get_bundled_template_paths(bundled_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Return bundled template paths keyed by filename."""
    root = bundled_dir or get_bundled_templates_dir()
    if not root.is_dir():
        return {}
    return {path.name: path for path in sorted(root.glob("*.json"))}


def _preserved_starter_change(
    filename: str, bundled_path: Path, local_path: Path
) -> Optional[PreservedStarterChange]:
    """The bundled update a preserved starter skips, or None when there is none to report."""
    try:
        bundled_raw = bundled_path.read_bytes()
        local_raw = local_path.read_bytes()
        bundled_obj = _load_template_object(bundled_path)
        local_obj = _load_template_object(local_path)
    except (OSError, ValueError):
        return None  # an unreadable file is reported by its own check, never replaced
    if _normalize_template_object(bundled_obj) == _normalize_template_object(local_obj):
        return None
    fields = sorted(
        key
        for key in set(bundled_obj) | set(local_obj)
        if _normalize_template_object({"value": bundled_obj.get(key)})
        != _normalize_template_object({"value": local_obj.get(key)})
    )
    return PreservedStarterChange(
        filename=filename,
        bundled_path=bundled_path,
        local_path=local_path,
        bundled_sha256=hashlib.sha256(bundled_raw).hexdigest(),
        local_sha256=hashlib.sha256(local_raw).hexdigest(),
        fields=fields,
    )


def describe_skipped_preserved(report: BundledTemplateReport) -> List[str]:
    """Report lines for each bundled update skipped for a preserved starter, and how to apply it."""
    if not report.skipped_preserved:
        return []
    lines = [
        f"Kept {len(report.skipped_preserved)} preserved starter(s) as they are "
        "(preserved-starters.json); their bundled update was skipped:"
    ]
    for change in report.skipped_preserved:
        changed = ", ".join(change.fields) or "formatting"
        lines += [
            f"  {change.filename}: bundled {change.bundled_sha256[:12]} differs from yours "
            f"{change.local_sha256[:12]} in: {changed}",
            f"    skipped bundled version: {change.bundled_path}",
            f"    to apply it, backing yours up first: {change.adopt_command}",
        ]
    return lines


def build_bundled_template_report(
    templates_dir: Optional[Path] = None,
    bundled_dir: Optional[Path] = None,
    adopt: Collection[str] = (),
) -> BundledTemplateReport:
    """Compare bundled templates with the local live template store.

    Only top-level JSON files are compared because bundled starter templates are
    seeded into the root of the live templates directory. A preserved starter
    is never reconciled: a bundled version that differs from it is reported in
    ``skipped_preserved``. Filenames in *adopt* are preserved starters the user
    asked to update; this report updates them like any changed starter, and they
    stay listed in ``preserved-starters.json``.
    """
    local_root = templates_dir or get_templates_dir()
    bundled_paths = get_bundled_template_paths(bundled_dir)
    local_paths = {}
    if local_root.exists():
        local_paths = {path.name: path for path in sorted(local_root.glob("*.json"))}
    try:
        preserved = preserved_starters(local_root)
    except ValueError as exc:
        return BundledTemplateReport(errors=[str(exc)])

    private = {name for name, path in local_paths.items() if is_kept_private(path)}
    adopt_errors = []
    for name in sorted(set(adopt)):
        if name not in preserved:
            adopt_errors.append(
                f"Cannot adopt {name}: it is not a live starter listed in preserved-starters.json."
            )
        elif name not in bundled_paths:
            adopt_errors.append(f"Cannot adopt {name}: no bundled starter has that filename.")
        elif name in private:
            adopt_errors.append(
                f"Cannot adopt {name}: your copy is marked Local only, and the bundled version "
                "would share it. Edit your copy instead."
            )
    if adopt_errors:
        return BundledTemplateReport(errors=adopt_errors, preserved=sorted(preserved))
    adopted = set(adopt)

    local_trigger_owners = _collect_local_trigger_owners(local_paths)
    # Keep selected live starters and private templates outside reconciliation.
    # A private template owns its trigger even when it was moved into a folder.
    kept_local = (set(preserved) - adopted) | private
    kept_triggers = {
        trigger
        for trigger, owners in local_trigger_owners.items()
        if any(path.name in kept_local for path in owners)
    }
    kept_triggers |= set(private_template_triggers(local_root))
    renamed_filenames = {
        old_filename
        for filename in bundled_paths
        for old_filename in _RENAMED_BUNDLED_TEMPLATE_FILES.get(filename, ())
    }

    report = BundledTemplateReport(preserved=sorted(preserved), adopted=sorted(adopted))
    for filename, bundled_path in bundled_paths.items():
        if filename in kept_local:
            if filename in preserved and filename not in private:
                change = _preserved_starter_change(filename, bundled_path, local_paths[filename])
                if change is not None:
                    report.skipped_preserved.append(change)
            continue
        local_path = local_root / filename
        try:
            bundled_obj = _load_template_object(bundled_path)
        except ValueError as exc:
            report.errors.append(str(exc))
            continue

        old_filenames = _RENAMED_BUNDLED_TEMPLATE_FILES.get(filename, ())
        old_local_paths = [
            local_root / old
            for old in old_filenames
            if old in local_paths and old not in kept_local
        ]
        old_local_path = old_local_paths[0] if old_local_paths else None
        if not local_path.exists():
            if _coerce_optional_string(bundled_obj.get("trigger", "")) in kept_triggers:
                continue
            if old_local_path is not None:
                trigger = _coerce_optional_string(bundled_obj.get("trigger", ""))
                collisions = _renamed_trigger_collisions(
                    trigger,
                    filename,
                    old_filenames,
                    local_trigger_owners,
                )
                if collisions:
                    collision_names = ", ".join(path.name for path in collisions)
                    report.errors.append(
                        f"Trigger collision for {trigger}: {collision_names} already uses "
                        f"the renamed bundled trigger for {filename}"
                    )
                    continue

                try:
                    _load_template_object(old_local_path)
                except ValueError as exc:
                    report.entries.append(
                        BundledTemplateStatus(
                            filename=filename,
                            status="invalid_local",
                            bundled_path=bundled_path,
                            local_path=old_local_path,
                            target_path=local_path,
                            detail=f"renamed starter source {old_local_path.name}: {exc}",
                        )
                    )
                    continue

                report.entries.append(
                    BundledTemplateStatus(
                        filename=filename,
                        status="renamed_local",
                        bundled_path=bundled_path,
                        local_path=old_local_path,
                        target_path=local_path,
                        detail=f"from {old_local_path.name}",
                    )
                )
                for retired_path in old_local_paths[1:]:
                    report.entries.append(
                        _retired_bundled_template_status(
                            filename,
                            bundled_path,
                            retired_path,
                            local_path,
                        )
                    )
                continue

            report.entries.append(
                BundledTemplateStatus(
                    filename=filename,
                    status="missing_local",
                    bundled_path=bundled_path,
                    local_path=local_path,
                )
            )
            continue

        try:
            local_obj = _load_template_object(local_path)
        except ValueError as exc:
            report.entries.append(
                BundledTemplateStatus(
                    filename=filename,
                    status="invalid_local",
                    bundled_path=bundled_path,
                    local_path=local_path,
                    detail=str(exc),
                )
            )
            for retired_path in old_local_paths:
                report.entries.append(
                    _retired_bundled_template_status(
                        filename,
                        bundled_path,
                        retired_path,
                        local_path,
                    )
                )
            continue

        status = "up_to_date"
        if _normalize_template_object(bundled_obj) != _normalize_template_object(local_obj):
            status = "changed_local"

        report.entries.append(
            BundledTemplateStatus(
                filename=filename,
                status=status,
                bundled_path=bundled_path,
                local_path=local_path,
            )
        )
        for retired_path in old_local_paths:
            report.entries.append(
                _retired_bundled_template_status(
                    filename,
                    bundled_path,
                    retired_path,
                    local_path,
                )
            )

    managed_filenames = (set(bundled_paths) | renamed_filenames) - kept_local
    managed_filenames |= _collect_retired_bundled_template_entries(
        {name: path for name, path in local_paths.items() if name not in kept_local}, report
    )
    report.unbundled = [
        path
        for name, path in local_paths.items()
        if name not in managed_filenames and name not in preserved
    ]
    report.entries.sort(key=lambda entry: entry.filename.lower())
    report.unbundled.sort(key=lambda path: path.name.lower())
    return report


def apply_bundled_template_report(
    report: BundledTemplateReport,
    manager: Optional[TemplateManager] = None,
    dry_run: bool = False,
    force_invalid_local: bool = False,
    deferred_removals: Optional[dict[Path, bytes]] = None,
    expected_files: Optional[dict[Path, Optional[bytes]]] = None,
) -> BundledTemplateApplyResult:
    """Apply bundled-template changes described by *report* to the live store."""
    if manager is None:
        manager = get_template_manager()

    def remove_old(path: Path) -> None:
        if deferred_removals is None:
            path.unlink(missing_ok=True)
        else:
            deferred_removals[path] = path.read_bytes()

    result = BundledTemplateApplyResult()
    for entry in report.entries:
        if expected_files is not None and entry.status != "up_to_date":
            paths = [entry.local_path]
            if entry.status in {"invalid_local", "renamed_local"} and entry.target_path:
                paths.append(entry.target_path)
            for path in paths:
                if path.is_symlink():
                    raise ValueError("A starter changed during projection.")
                try:
                    raw = path.read_bytes()
                except FileNotFoundError:
                    raw = None
                if path in expected_files and raw != expected_files[path]:
                    raise ValueError("A starter changed during projection.")
        if entry.status == "missing_local":
            if not dry_run:
                entry.local_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_copy(entry.bundled_path, entry.local_path)
            result.copied += 1
            continue

        if entry.status == "changed_local":
            if not dry_run:
                existing = manager.load(entry.local_path)
                if existing is None:
                    result.skipped_invalid.append(entry)
                    continue
                if entry.filename in report.adopted:
                    # The user's own copy: keep its exact bytes, not only its fields.
                    if not manager.backup_raw_file(
                        entry.local_path, label="preserved-before-adopting-bundled"
                    ):
                        result.skipped_invalid.append(entry)
                        continue
                manager.create_version(existing, note="Backup before bundled sync")
                atomic_copy(entry.bundled_path, entry.local_path)
            result.updated += 1
            continue

        if entry.status == "renamed_local":
            target_path = entry.target_path or entry.local_path
            if not dry_run:
                existing = manager.load(entry.local_path)
                if existing is None:
                    result.skipped_invalid.append(entry)
                    continue
                manager.create_version(
                    existing, note=f"Backup before bundled rename to {entry.filename}"
                )
                target_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_copy(entry.bundled_path, target_path)
                if entry.local_path != target_path:
                    remove_old(entry.local_path)
            result.migrated += 1
            continue

        if entry.status == "retired_local":
            if not dry_run:
                existing = manager.load(entry.local_path)
                if existing is not None:
                    manager.create_version(
                        existing,
                        note="Backup before retiring renamed bundled starter",
                    )
                else:
                    backup_path = manager.backup_raw_file(
                        entry.local_path,
                        label="retired-backup-before-bundled-sync",
                    )
                    if backup_path is None:
                        result.skipped_invalid.append(entry)
                        continue
                remove_old(entry.local_path)
            result.retired += 1
            continue

        if entry.status == "invalid_local":
            if force_invalid_local:
                target_path = entry.target_path or entry.local_path
                if not dry_run:
                    backup_path = manager.backup_raw_file(
                        entry.local_path,
                        label="invalid-backup-before-bundled-sync",
                    )
                    if backup_path is None:
                        result.skipped_invalid.append(entry)
                        continue
                    if entry.local_path != target_path:
                        target_path.parent.mkdir(parents=True, exist_ok=True)
                    atomic_copy(entry.bundled_path, target_path)
                    if entry.local_path != target_path:
                        remove_old(entry.local_path)
                result.forced += 1
                continue
            result.skipped_invalid.append(entry)

    return result


def sync_bundled_templates_to_live(
    templates_dir: Optional[Path] = None,
    bundled_dir: Optional[Path] = None,
    dry_run: bool = False,
    force_invalid_local: bool = False,
    adopt: Collection[str] = (),
) -> tuple[BundledTemplateReport, BundledTemplateApplyResult]:
    """Apply bundled template updates to the live template store.

    Missing bundled templates are copied into the live store. Bundled-matching
    local templates that differ are versioned before being replaced. Invalid
    local JSON is skipped unless ``force_invalid_local`` is set. Preserved
    starters are skipped and reported, except those named in *adopt*.
    """
    local_root = templates_dir or get_templates_dir()
    if not dry_run and (local_root / "_meta/capabilities.json").exists():
        from espansr.core.catalog_update import project_catalog

        return project_catalog(
            bundled_dir or get_bundled_templates_dir(),
            local_root,
            force=force_invalid_local,
            adopt=adopt,
        )
    report = build_bundled_template_report(
        templates_dir=local_root,
        bundled_dir=bundled_dir,
        adopt=adopt,
    )
    result = apply_bundled_template_report(
        report,
        manager=TemplateManager(templates_dir=local_root),
        dry_run=dry_run,
        force_invalid_local=force_invalid_local,
    )
    return report, result


# ── Template Import ─────────────────────────────────────────────────────────

# Known top-level fields in the internal template schema.
_KNOWN_TEMPLATE_FIELDS = {
    "name",
    "content",
    "description",
    "trigger",
    "category",
    "stage",
    "variables",
    "refinements",
    "next_triggers",
    "replaces",
    "deprecated",
    "capability_id",
    "intent_tags",
    "accepts",
    "produces",
    "use_when",
    "avoid_when",
    "output_contract",
    "execution",
    # Privacy survives import; publication opt-in deliberately does not.
    "local_only",
}

# Known fields in the internal Variable schema.
_KNOWN_VARIABLE_FIELDS = {"name", "label", "default", "multiline", "type", "params"}


@dataclass
class ImportResult:
    """Result of importing a single template file.

    Attributes:
        template: The imported Template, or None if import failed.
        error: Error message if import failed, else None.
        renamed: True if the template was renamed to avoid a collision.
    """

    template: Optional[Template] = None
    error: Optional[str] = None
    renamed: bool = False


@dataclass
class ImportSummary:
    """Summary of a batch import operation.

    Attributes:
        results: Per-file ImportResult list.
        succeeded: Count of successfully imported templates.
        failed: Count of files that failed to import.
        skipped: Count of files skipped (non-JSON, etc.).
        error: Top-level error message (e.g., directory not found).
    """

    results: List[ImportResult] = field(default_factory=list)
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    error: Optional[str] = None


def _strip_to_known_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of *data* containing only known template fields."""
    cleaned = {k: v for k, v in data.items() if k in _KNOWN_TEMPLATE_FIELDS}
    if "variables" in cleaned and isinstance(cleaned["variables"], list):
        cleaned["variables"] = [
            {k: v for k, v in var.items() if k in _KNOWN_VARIABLE_FIELDS}
            for var in cleaned["variables"]
            if isinstance(var, dict)
        ]
    return cleaned


def _deduplicate_name(name: str, manager: TemplateManager) -> tuple[str, bool]:
    """Return a unique template name, appending a numeric suffix if needed.

    Returns:
        (final_name, was_renamed)
    """
    if manager.get(name) is None:
        return name, False

    counter = 2
    while True:
        candidate = f"{name} ({counter})"
        if manager.get(candidate) is None:
            return candidate, True
        counter += 1


def import_template(path: Path, manager: Optional[TemplateManager] = None) -> ImportResult:
    """Import a single JSON template file.

    Loads the file, strips unrecognized fields, de-duplicates the name against
    existing templates, and saves the result via *manager*.

    Args:
        path: Path to a JSON template file.
        manager: TemplateManager to use. Defaults to the global instance.

    Returns:
        ImportResult with the saved Template or an error message.
    """
    if manager is None:
        manager = get_template_manager()

    path = Path(path)
    if not path.exists():
        return ImportResult(error=f"File not found: {path}")

    try:
        raw = path.read_bytes()
        raw_data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        return ImportResult(error=f"Invalid JSON in {path.name}: {exc}")
    except OSError as exc:
        return ImportResult(error=f"Cannot read {path.name}: {exc}")

    if not isinstance(raw_data, dict):
        return ImportResult(
            error=f"{path.name}: expected a JSON object, got {type(raw_data).__name__}"
        )

    # Default name from filename stem when missing
    if not raw_data.get("name"):
        raw_data["name"] = path.stem.replace("_", " ")

    cleaned = _strip_to_known_fields(raw_data)
    template = Template.from_dict(cleaned)
    # The copy stays private unless sharing would take the file (a repeated key too).
    template.local_only = template.local_only or local_only_state_bytes(raw) != "shareable"

    # De-duplicate name
    final_name, was_renamed = _deduplicate_name(template.name, manager)
    template.name = final_name

    # Capability IDs are stable identities referenced by workflow manifests, so
    # they must stay unique. When an imported file reuses an ID that a different
    # template already owns, conservatively clear the incoming ID rather than
    # create a second owner.
    if template.capability_id and any(
        t.capability_id == template.capability_id for t in manager.list_all()
    ):
        template.capability_id = ""

    if not manager.save(template):
        return ImportResult(error=f"Failed to save template '{template.name}'")

    return ImportResult(template=template, renamed=was_renamed)


def import_templates(directory: Path, manager: Optional[TemplateManager] = None) -> ImportSummary:
    """Import all JSON template files from a directory.

    Args:
        directory: Path to a directory containing JSON files.
        manager: TemplateManager to use. Defaults to the global instance.

    Returns:
        ImportSummary with per-file results and aggregate counts.
    """
    if manager is None:
        manager = get_template_manager()

    directory = Path(directory)
    if not directory.is_dir():
        return ImportSummary(error=f"Directory not found: {directory}")

    summary = ImportSummary()
    for json_path in sorted(directory.glob("*.json")):
        result = import_template(json_path, manager)
        summary.results.append(result)
        if result.template is not None:
            summary.succeeded += 1
        else:
            summary.failed += 1

    return summary
