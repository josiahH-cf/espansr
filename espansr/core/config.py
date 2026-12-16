"""Configuration management for espansr.

Handles loading/saving app configuration from a single JSON file.
"""

import json
import logging
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from espansr.core.atomic import atomic_write_json
from espansr.core.platform import get_platform, get_platform_config, is_windows  # noqa: F401

logger = logging.getLogger(__name__)

_OLD_CONFIG_DIR_NAME = "automatr-espanso"
_NEW_CONFIG_DIR_NAME = "espansr"


def _migrate_config_dir(base: Path) -> bool:
    """Migrate config from old automatr-espanso dir to espansr dir.

    Moves the old config directory to the new location if the old one
    exists and the new one does not yet exist.

    Args:
        base: Parent directory containing config dirs.

    Returns:
        True if migration was performed, False otherwise.
    """
    old_dir = base / _OLD_CONFIG_DIR_NAME
    new_dir = base / _NEW_CONFIG_DIR_NAME

    if old_dir.is_dir() and not new_dir.exists():
        try:
            shutil.move(str(old_dir), str(new_dir))
            logger.info("Migrated config dir: %s \u2192 %s", old_dir, new_dir)
            return True
        except OSError as exc:
            logger.warning("Failed to migrate config dir: %s", exc)
            return False
    return False


def get_config_dir() -> Path:
    """Get the configuration directory path.

    Delegates to the platform module for path resolution.
    On first launch, migrates from automatr-espanso \u2192 espansr if needed.
    """
    pc = get_platform_config()
    base = pc.espansr_config_dir.parent

    # Migrate from old name if needed
    _migrate_config_dir(base)

    config_dir = pc.espansr_config_dir
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def get_config_path() -> Path:
    """Get the configuration file path."""
    return get_config_dir() / "config.json"


def get_templates_dir() -> Path:
    """Get the templates directory path."""
    templates_dir = get_config_dir() / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)
    return templates_dir


@dataclass
class EspansoConfig:
    """Configuration for Espanso integration."""

    config_path: str = ""  # Override for Espanso config dir (empty = auto-detect)
    auto_sync: bool = False
    last_sync: str = ""  # ISO timestamp of last successful sync
    launcher_trigger: str = ":aopen"  # Espanso trigger to launch the GUI
    sync_trigger: str = ":sync"  # Espanso trigger to run `espansr sync`
    allow_system_trigger_collisions: bool = False


@dataclass
class UIConfig:
    """Configuration for the UI."""

    theme: str = "dark"  # Default to dark everywhere; light must be explicitly chosen
    # One-time flag: forces pre-existing "light"/"auto" configs to "dark" on load.
    theme_default_migrated: bool = False
    window_width: int = 960
    window_height: int = 700
    font_size: int = 13  # Base font size for text content

    # Window state persistence
    window_x: int = -1  # -1 = center on screen
    window_y: int = -1
    window_maximized: bool = False
    window_geometry: str = ""  # Base64 encoded QByteArray

    # Layout persistence
    splitter_sizes: list = field(default_factory=lambda: [300, 660])
    panel_sizes: dict = field(default_factory=dict)

    # Selection persistence
    last_template: str = ""
    expanded_folders: list = field(default_factory=list)

    # Preview toggle
    show_previews: bool = False

    # Workflow diagram panel in the main window
    show_workflows: bool = False

    # Template versioning
    max_template_versions: int = 10


@dataclass
class RemoteConfig:
    """Configuration for git-backed remote template sync."""

    url: str = ""  # Git remote URL (empty = not configured)
    auto_pull: bool = True  # Legacy RemoteManager preference; startup no longer pulls
    last_pull: str = ""  # ISO timestamp of last successful pull
    last_push: str = ""  # ISO timestamp of last successful push


@dataclass
class DiscoveryConfig:
    """Local reference-window preferences, favorites, and recents.

    This is convenience state only — never workflow position, never a current
    step. It stays in the local config file and is never synced anywhere.
    """

    favorite_triggers: list = field(default_factory=list)
    recent_triggers: list = field(default_factory=list)
    max_recent: int = 10
    stay_on_top: bool = True
    window_geometry: str = ""  # Base64 encoded Qt geometry, local to this host
    panel_sizes: dict = field(default_factory=dict)


@dataclass
class Config:
    """Main application configuration."""

    espanso: EspansoConfig = field(default_factory=EspansoConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)
    discovery: DiscoveryConfig = field(default_factory=DiscoveryConfig)

    def to_dict(self) -> dict:
        """Convert config to dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        """Create config from dictionary."""
        espanso_data = data.get("espanso", {})
        ui_data = data.get("ui", {})
        remote_data = data.get("remote", {})
        discovery_data = data.get("discovery", {})

        # Guard against unknown fields from future versions
        known_espanso = {f.name for f in EspansoConfig.__dataclass_fields__.values()}
        known_ui = {f.name for f in UIConfig.__dataclass_fields__.values()}
        known_remote = {f.name for f in RemoteConfig.__dataclass_fields__.values()}
        known_discovery = {f.name for f in DiscoveryConfig.__dataclass_fields__.values()}

        return cls(
            espanso=(
                EspansoConfig(**{k: v for k, v in espanso_data.items() if k in known_espanso})
                if espanso_data
                else EspansoConfig()
            ),
            ui=(
                UIConfig(**{k: v for k, v in ui_data.items() if k in known_ui})
                if ui_data
                else UIConfig()
            ),
            remote=(
                RemoteConfig(**{k: v for k, v in remote_data.items() if k in known_remote})
                if remote_data
                else RemoteConfig()
            ),
            discovery=(
                DiscoveryConfig(**{k: v for k, v in discovery_data.items() if k in known_discovery})
                if discovery_data
                else DiscoveryConfig()
            ),
        )


class ConfigManager:
    """Manages loading and saving application configuration."""

    def __init__(self, config_path: Optional[Path] = None):
        """Initialize ConfigManager.

        Args:
            config_path: Path to config file. Uses default if None.
        """
        self.config_path = config_path or get_config_path()
        self._config: Optional[Config] = None

    @property
    def config(self) -> Config:
        """Get the current configuration, loading if necessary."""
        if self._config is None:
            self._config = self.load()
        return self._config

    def load(self) -> Config:
        """Load configuration from file.

        Returns:
            Config object (defaults if file doesn't exist).
        """
        if not self.config_path.exists():
            return Config()

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            config = Config.from_dict(data)
            self._migrate_theme_default(config)
            return config
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            print(f"Warning: Failed to load config: {e}")
            return Config()

    def _migrate_theme_default(self, config: Config) -> None:
        """Force pre-existing "light"/"auto" themes to "dark" once.

        Dark is the default everywhere; light must be chosen explicitly. This
        runs a single time for configs created before that policy so existing
        users land on dark, then records the migration so an explicit later
        switch to light is preserved.
        """
        if config.ui.theme_default_migrated:
            return
        if config.ui.theme in ("light", "auto"):
            config.ui.theme = "dark"
        config.ui.theme_default_migrated = True
        self.save(config)

    def save(self, config: Optional[Config] = None) -> bool:
        """Save configuration to file.

        Args:
            config: Config to save. Uses current config if None.

        Returns:
            True if saved successfully, False otherwise.
        """
        if config is None:
            config = self.config

        try:
            # Atomic replace: a crash mid-write never leaves a truncated config.json.
            atomic_write_json(self.config_path, config.to_dict())
            self._config = config
            return True
        except OSError as e:
            print(f"Error: Failed to save config: {e}")
            return False

    def update(self, **kwargs) -> bool:
        """Update specific config values and save.

        Supports nested keys like 'espanso.config_path'.

        Args:
            **kwargs: Key-value pairs to update.

        Returns:
            True if saved successfully, False otherwise.
        """
        config = self.config

        for key, value in kwargs.items():
            parts = key.split(".")
            if len(parts) == 2:
                section, attr = parts
                if hasattr(config, section):
                    section_obj = getattr(config, section)
                    if hasattr(section_obj, attr):
                        setattr(section_obj, attr, value)
            elif len(parts) == 1:
                if hasattr(config, key):
                    setattr(config, key, value)

        return self.save(config)


# Global config manager instance
_config_manager: Optional[ConfigManager] = None


def get_config_manager() -> ConfigManager:
    """Get the global ConfigManager instance."""
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    return _config_manager


def get_config() -> Config:
    """Get the current configuration."""
    return get_config_manager().config


def load_config_fresh() -> Config:
    """Load the configuration straight from disk, bypassing the cached
    singleton.

    Long-lived secondary processes (such as the :coms popup) use this before
    writing, so a save reflects the current on-disk state instead of a stale
    startup snapshot silently reverting changes made elsewhere.
    """
    return ConfigManager().load()


def save_config(config: Optional[Config] = None) -> bool:
    """Save the configuration to file.

    Args:
        config: Config to save. Uses current config if None.

    Returns:
        True if saved successfully, False otherwise.
    """
    return get_config_manager().save(config)
