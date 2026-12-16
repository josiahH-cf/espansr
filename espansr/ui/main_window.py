"""Main window for espansr."""

import base64
import logging
import sys
from datetime import datetime
from typing import Optional

from PyQt6.QtCore import QByteArray, QObject, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QMainWindow,
    QPushButton,
    QSplitter,
    QStatusBar,
    QToolBar,
)

from espansr.core.config import get_config, get_config_manager, load_config_fresh, save_config
from espansr.core.shared_sync import SyncError, SyncResult, sync_official
from espansr.core.workflows import load_workflow_catalog
from espansr.ui.clipboard_mode import RemotePasteToggle
from espansr.ui.template_browser import TemplateBrowserWidget
from espansr.ui.template_editor import TemplateEditorWidget
from espansr.ui.theme import get_theme_stylesheet
from espansr.ui.window_layout import (
    capture_panel_sizes,
    panel_sizes,
    prepare_splitter,
    restore_splitter_sizes,
)

AUTO_SYNC_INTERVAL_MS = 5 * 60 * 1000  # 5 minutes


class _RepoSyncWorker(QObject):
    """Run the official pull and local projection off the UI thread."""

    finished = pyqtSignal(object)

    def run(self) -> None:
        try:
            result = sync_official()
        except SyncError as exc:
            self.finished.emit(str(exc))
        except Exception:
            logging.getLogger(__name__).exception("Official starter Sync failed")
            self.finished.emit("Sync stopped unexpectedly. See the console for details.")
        else:
            self.finished.emit(result)


class MainWindow(QMainWindow):
    """Main application window for espansr."""

    def __init__(self):
        """Initialize the main window."""
        super().__init__()
        self._config = get_config()
        self.setWindowTitle("Espansr")
        self._setup_ui()
        self._apply_theme()
        self._apply_preview_state()
        self._restore_geometry()
        QTimer.singleShot(0, self._restore_panel_sizes)
        self._clean_stale_espanso_files()
        self._check_launcher()
        self._restore_last_template()
        self._update_espanso_status()

    def _setup_ui(self) -> None:
        """Build toolbar, splitter (browser | editor), and status bar."""
        # Toolbar
        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self._sync_btn = QPushButton("Publish")
        self._sync_btn.setToolTip("Publish templates to Espanso (Ctrl+S)")
        self._sync_btn.clicked.connect(lambda: self._do_sync())
        toolbar.addWidget(self._sync_btn)

        self._pull_latest_btn = QPushButton("Pull Template Remote")
        self._pull_latest_btn.setToolTip("Pull from your separately configured template remote")
        self._pull_latest_btn.clicked.connect(self._do_pull_latest)
        toolbar.addWidget(self._pull_latest_btn)
        self._pull_latest_btn.setVisible(bool(self._config.remote.url))

        self._sync_repo_btn = QPushButton("Sync")
        self._sync_repo_btn.setToolTip("Pull official shared starters into local Espanso")
        self._sync_repo_btn.clicked.connect(self._do_repo_sync)
        toolbar.addWidget(self._sync_repo_btn)

        self._import_btn = QPushButton("Import")
        self._import_btn.setToolTip("Import template(s) from a JSON file (Ctrl+I)")
        self._import_btn.clicked.connect(self._do_import)
        toolbar.addWidget(self._import_btn)

        self._auto_sync_cb = QCheckBox("Auto-publish")
        self._auto_sync_cb.setToolTip("Publish template changes to Espanso on a timer")
        self._auto_sync_cb.setChecked(self._config.espanso.auto_sync)
        self._auto_sync_cb.stateChanged.connect(self._toggle_auto_sync)
        toolbar.addWidget(self._auto_sync_cb)

        self._remote_paste_toggle = RemotePasteToggle(self)
        self._remote_paste_toggle.status_message.connect(
            lambda message: self.statusBar().showMessage(message, 7000)
        )
        toolbar.addWidget(self._remote_paste_toggle)

        # Preview toggle
        self._preview_toggle_btn = QPushButton()
        self._preview_toggle_btn.clicked.connect(self._toggle_preview)
        toolbar.addWidget(self._preview_toggle_btn)

        # Workflow diagram toggle
        self._workflows_toggle_btn = QPushButton()
        self._workflows_toggle_btn.clicked.connect(self._toggle_workflows)
        toolbar.addWidget(self._workflows_toggle_btn)

        # Theme selector
        self._theme_combo = QComboBox()
        self._theme_combo.addItems(["Auto", "Dark", "Light"])
        self._theme_combo.setToolTip("Theme (Auto/Dark/Light)")
        current = self._config.ui.theme.capitalize()
        idx = self._theme_combo.findText(current)
        if idx >= 0:
            self._theme_combo.setCurrentIndex(idx)
        self._theme_combo.currentTextChanged.connect(self._on_theme_changed)
        toolbar.addWidget(self._theme_combo)

        # Auto-sync timer
        self._auto_sync_timer = QTimer(self)
        self._auto_sync_timer.setInterval(AUTO_SYNC_INTERVAL_MS)
        self._auto_sync_timer.timeout.connect(self._do_sync)
        if self._config.espanso.auto_sync:
            self._auto_sync_timer.start()

        # Splitter: browser | editor
        self._splitter = QSplitter(Qt.Orientation.Horizontal)

        self._browser = TemplateBrowserWidget()
        self._splitter.addWidget(self._browser)

        self._editor = TemplateEditorWidget()
        self._splitter.addWidget(self._editor)

        prepare_splitter(self._splitter, "templates and editor", self._config.ui.splitter_sizes)

        self._splitter.splitterMoved.connect(self._on_splitter_moved)

        # Workflow diagram panel (hidden until toggled; catalog loads lazily)
        from espansr.ui.workflow_diagram import WorkflowPanel

        self._workflow_panel = WorkflowPanel(
            theme=self._config.ui.theme,
            actions=[("Open in editor", self._open_capability_in_editor)],
        )
        self._workflow_panel.capability_selected.connect(self._select_capability_template)
        self._workflow_panel.capability_activated.connect(self._open_capability_in_editor)
        self._workflow_panel.setVisible(False)
        self._workflow_panel_loaded = False

        self._vertical_splitter = QSplitter(Qt.Orientation.Vertical)
        self._vertical_splitter.addWidget(self._splitter)
        self._vertical_splitter.addWidget(self._workflow_panel)
        self._vertical_splitter.setStretchFactor(0, 3)
        self._vertical_splitter.setStretchFactor(1, 2)
        prepare_splitter(
            self._vertical_splitter,
            "editor and workflows",
            panel_sizes(self._config.ui.panel_sizes, "workflows", [420, 280]),
        )
        self._layout_splitters = {
            "workflows": self._vertical_splitter,
            "editor": self._editor._editor_splitter,
            "previews": self._editor._preview_container,
        }
        for splitter in self._layout_splitters.values():
            splitter.splitterMoved.connect(self._on_splitter_moved)
        self.setCentralWidget(self._vertical_splitter)

        # Status bar
        status_bar = QStatusBar()
        self.setStatusBar(status_bar)

        # Permanent Espanso status indicator
        self._espanso_status = QLabel()
        status_bar.addPermanentWidget(self._espanso_status)

        # Wire signals
        self._browser.template_selected.connect(self._editor.load_template)
        self._browser.new_template_requested.connect(self._editor.clear)
        self._browser.template_deleted.connect(self._on_template_deleted)
        self._editor.template_saved.connect(self._on_template_saved)
        self._browser.status_message.connect(lambda msg, ms: status_bar.showMessage(msg, ms))
        self._editor.status_message.connect(lambda msg, ms: status_bar.showMessage(msg, ms))

        # Keyboard shortcuts
        self._shortcut_sync = QShortcut(QKeySequence.StandardKey.Save, self)
        self._shortcut_sync.activated.connect(lambda: self._do_sync())

        self._shortcut_new = QShortcut(QKeySequence("Ctrl+N"), self)
        self._shortcut_new.activated.connect(lambda: self._editor.clear())

        self._shortcut_import = QShortcut(QKeySequence("Ctrl+I"), self)
        self._shortcut_import.activated.connect(lambda: self._do_import())

        self._shortcut_search = QShortcut(QKeySequence.StandardKey.Find, self)
        self._shortcut_search.activated.connect(lambda: self._browser.focus_search())

        self._shortcut_delete = QShortcut(QKeySequence("Delete"), self)
        self._shortcut_delete.activated.connect(lambda: self._browser.start_delete())

        self._shortcut_delete_alt = QShortcut(QKeySequence("Ctrl+D"), self)
        self._shortcut_delete_alt.activated.connect(lambda: self._browser.start_delete())

        self._shortcut_preview = QShortcut(QKeySequence("Ctrl+Shift+P"), self)
        self._shortcut_preview.activated.connect(lambda: self._toggle_preview())

        self._shortcut_workflows = QShortcut(QKeySequence("Ctrl+Shift+W"), self)
        self._shortcut_workflows.activated.connect(lambda: self._toggle_workflows())

    def _apply_preview_state(self) -> None:
        """Apply the preview visibility from config and update button."""
        visible = self._config.ui.show_previews
        self._editor.set_previews_visible(visible)
        self._update_preview_button(visible)
        self._apply_workflows_state()

    # ── Workflow diagrams ───────────────────────────────────────────────────

    def _apply_workflows_state(self) -> None:
        """Apply the workflow panel visibility from config and update the button."""
        self._set_workflows_visible(self._config.ui.show_workflows)

    def _toggle_workflows(self) -> None:
        """Toggle the workflow diagram panel and persist the state."""
        new_state = not self._config.ui.show_workflows
        self._config.ui.show_workflows = new_state
        self._set_workflows_visible(new_state)
        self._persist_ui("show_workflows")

    def _set_workflows_visible(self, visible: bool) -> None:
        if visible and not self._workflow_panel_loaded:
            self._load_workflow_panel()
        self._workflow_panel.setVisible(visible)
        if visible:
            self._workflows_toggle_btn.setText("Hide Workflows")
            self._workflows_toggle_btn.setToolTip("Hide the process diagrams (Ctrl+Shift+W)")
        else:
            self._workflows_toggle_btn.setText("Show Workflows")
            self._workflows_toggle_btn.setToolTip(
                "Show how the prompts relate as process diagrams (Ctrl+Shift+W)"
            )

    def _load_workflow_panel(self) -> None:
        """Load manifests and the browser's templates into the diagram panel."""
        from espansr.ui.workflow_diagram import capability_infos_from_templates

        catalog = load_workflow_catalog()
        templates = getattr(self._browser, "_all_templates", None) or []
        self._workflow_panel.set_catalog(
            catalog, capability_infos_from_templates(templates), theme=self._config.ui.theme
        )
        self._workflow_panel_loaded = True

    def _select_capability_template(self, capability: str) -> None:
        """A node click selects the matching template in the browser/editor."""
        info = self._workflow_panel.info_for(capability)
        if info is not None and info.name:
            self._browser.select_template_by_name(info.name)

    def _open_capability_in_editor(self, capability: str) -> None:
        self._select_capability_template(capability)
        self._editor.setFocus()

    def _toggle_preview(self) -> None:
        """Toggle the YAML/output preview panes and persist the state."""
        new_state = not self._config.ui.show_previews
        self._config.ui.show_previews = new_state
        self._editor.set_previews_visible(new_state)
        self._update_preview_button(new_state)
        self._persist_ui("show_previews")

    def _update_preview_button(self, visible: bool) -> None:
        """Update preview toggle button text and tooltip."""
        if visible:
            self._preview_toggle_btn.setText("Hide Previews")
            self._preview_toggle_btn.setToolTip("Hide YAML/output previews (Ctrl+Shift+P)")
        else:
            self._preview_toggle_btn.setText("Show Previews")
            self._preview_toggle_btn.setToolTip("Show YAML/output previews (Ctrl+Shift+P)")

    def _apply_theme(self) -> None:
        """Apply the configured theme stylesheet."""
        stylesheet = get_theme_stylesheet(
            theme=self._config.ui.theme,
            font_size=self._config.ui.font_size,
        )
        self.setStyleSheet(stylesheet)

    def _on_theme_changed(self, text: str) -> None:
        """Handle theme combo box selection change."""
        self._config.ui.theme = text.lower()
        self._apply_theme()
        self._workflow_panel.diagram().set_theme(self._config.ui.theme)
        self._persist_ui("theme")

    def _persist_ui(self, *fields: str) -> None:
        """Keep another open reference window's preferences when saving ours."""
        fresh = load_config_fresh()
        for name in fields:
            setattr(fresh.ui, name, getattr(self._config.ui, name))
        if not save_config(fresh):
            self.statusBar().showMessage("Could not save window preferences", 5000)

    def _restore_geometry(self) -> None:
        """Restore window geometry from config."""
        ui = self._config.ui
        restored = False
        if isinstance(ui.window_geometry, str) and ui.window_geometry:
            restored = self.restoreGeometry(
                QByteArray.fromBase64(ui.window_geometry.encode("ascii", errors="ignore"))
            )
        if not restored:
            self.resize(ui.window_width, ui.window_height)
            if ui.window_x >= 0 and ui.window_y >= 0:
                self.move(ui.window_x, ui.window_y)
        if ui.window_maximized:
            self.showMaximized()

    def _restore_last_template(self) -> None:
        """Restore the last-selected template from config."""
        name = self._config.ui.last_template
        if name:
            self._browser.select_template_by_name(name)

    def _restore_panel_sizes(self) -> None:
        """Restore proportions after visibility and maximized geometry have settled."""
        restore_splitter_sizes(self._splitter, self._config.ui.splitter_sizes)
        for name, splitter in self._layout_splitters.items():
            restore_splitter_sizes(splitter, panel_sizes(self._config.ui.panel_sizes, name, []))

    def _clean_stale_espanso_files(self) -> None:
        """Remove espansr-managed files from non-canonical Espanso dirs."""
        from espansr.integrations.espanso import clean_stale_espanso_files

        clean_stale_espanso_files()

    def _check_launcher(self) -> None:
        """Show a status bar tip if the launcher trigger file is missing."""
        from espansr.integrations.espanso import get_match_dir

        match_dir = get_match_dir()
        if match_dir is None:
            return

        launcher = match_dir / "espansr-launcher.yml"
        if not launcher.exists():
            trigger = self._config.espanso.launcher_trigger or ":aopen"
            self.statusBar().showMessage(
                f"Tip: Type '{trigger}' anywhere after setup to launch this GUI. "
                f"Run 'espansr setup' or use the installer to enable it.",
                8000,
            )

    def _update_espanso_status(self) -> None:
        """Refresh the permanent Espanso status indicator."""
        from espansr.integrations.espanso import get_espanso_config_dir

        config_dir = get_espanso_config_dir()
        if config_dir:
            self._espanso_status.setText(f"Espanso: {config_dir}")
        else:
            self._espanso_status.setText("Espanso: not found")

    # ── Publish ─────────────────────────────────────────────────────────────

    def _do_sync(self, save_current: bool = True) -> None:
        """Publish templates to Espanso and update the status bar."""
        if not self._sync_repo_btn.isEnabled():
            return
        self._sync_btn.setEnabled(False)
        try:
            from espansr.integrations.espanso import sync_to_espanso
            from espansr.integrations.validate import validate_all

            if save_current and self._editor.has_unsaved_changes():
                template = self._editor.save_current(emit_signal=False)
                if template is None:
                    return
                self._browser.refresh()
                self._browser.select_template_by_name(template.name)

            # Run validation and display results
            warnings = validate_all()
            errors = [w for w in warnings if w.severity == "error"]
            non_errors = [w for w in warnings if w.severity != "error"]

            if errors:
                msg = f"Publish blocked: {len(errors)} error(s) — {errors[0].message}"
                self.statusBar().showMessage(msg, 0)  # persistent until acknowledged
                return

            if non_errors:
                msg = f"{len(non_errors)} warning(s): {non_errors[0].message}"
                self.statusBar().showMessage(msg, 8000)

            import espansr.integrations.espanso as _espanso_mod

            _espanso_mod._last_sync_count = 0
            result = sync_to_espanso(update_bundled=False)
            count = _espanso_mod._last_sync_count
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if result:
                if count:
                    self.statusBar().showMessage(
                        f"Published {count} template(s) to Espanso",
                        5000,
                    )
                elif not non_errors:
                    self.statusBar().showMessage("Publish successful", 5000)
                get_config_manager().update(**{"espanso.last_sync": now})
                self._browser.refresh()
            else:
                self.statusBar().showMessage("Publish failed", 5000)
        except Exception as e:
            self.statusBar().showMessage(f"Publish error: {e}", 5000)
        finally:
            self._sync_btn.setEnabled(True)
            self._update_espanso_status()

    def _do_pull_latest(self) -> None:
        """Pull remote templates, refresh the browser, and regenerate Espanso output."""
        if self._editor.has_unsaved_changes():
            self.statusBar().showMessage(
                "Pull latest blocked: save or discard current changes first",
                8000,
            )
            return

        self._pull_latest_btn.setEnabled(False)
        try:
            from espansr.core.remote import (
                GitNotFoundError,
                RemoteConflictError,
                RemoteError,
                RemoteManager,
            )
            from espansr.integrations.espanso import sync_to_espanso

            outcome = RemoteManager().pull_with_result()
            self._browser.refresh()

            if not sync_to_espanso(update_bundled=False):
                self.statusBar().showMessage(
                    "Pulled remote templates, but Espanso sync failed",
                    8000,
                )
                return

            if outcome.status == "changed":
                count = len(outcome.changed_files)
                suffix = "file" if count == 1 else "files"
                self.statusBar().showMessage(
                    f"Pulled latest templates ({count} {suffix} updated)",
                    5000,
                )
            elif outcome.status == "up_to_date":
                self.statusBar().showMessage("Templates already up to date", 5000)
            elif outcome.status == "empty_remote":
                self.statusBar().showMessage("Remote is empty; nothing to pull", 8000)
            else:
                self.statusBar().showMessage(f"Pull latest completed: {outcome.status}", 5000)
        except RemoteConflictError as e:
            self.statusBar().showMessage(f"Pull latest conflict: {e}", 0)
        except GitNotFoundError as e:
            self.statusBar().showMessage(str(e), 8000)
        except RemoteError as e:
            self.statusBar().showMessage(f"Pull latest failed: {e}", 8000)
        except Exception as e:
            self.statusBar().showMessage(f"Pull latest error: {e}", 8000)
        finally:
            self._pull_latest_btn.setEnabled(True)
            self._update_espanso_status()

    def _do_repo_sync(self) -> None:
        """Pull official starters in the background."""
        if self._editor.has_unsaved_changes():
            self.statusBar().showMessage(
                "Sync blocked: save or discard current changes first",
                8000,
            )
            return

        self._sync_repo_btn.setEnabled(False)
        self._sync_btn.setEnabled(False)
        self._pull_latest_btn.setEnabled(False)
        self.statusBar().showMessage("Syncing official shared starters…", 0)

        # Keep references on self so neither thread nor worker is garbage-collected
        # mid-run; both are cleaned up via deleteLater when the worker finishes.
        self._sync_thread = QThread(self)
        self._sync_worker = _RepoSyncWorker()
        self._sync_worker.moveToThread(self._sync_thread)
        self._sync_thread.started.connect(self._sync_worker.run)
        self._sync_worker.finished.connect(self._on_repo_sync_done)
        self._sync_worker.finished.connect(self._sync_thread.quit)
        self._sync_worker.finished.connect(self._sync_worker.deleteLater)
        self._sync_thread.finished.connect(self._sync_thread.deleteLater)
        self._sync_thread.start()

    def _on_repo_sync_done(self, result: SyncResult | str) -> None:
        """Show skipped official entries without displaying local prompt text."""
        self._sync_repo_btn.setEnabled(True)
        self._sync_btn.setEnabled(True)
        self._pull_latest_btn.setEnabled(True)
        self._remote_paste_toggle.refresh()
        self._browser.refresh()
        self._update_espanso_status()
        if isinstance(result, SyncResult):
            self._sync_repo_btn.setToolTip("\n".join(result.lines()))
            status = f"Sync complete. {result.changed} shared file(s) changed."
            if result.skipped:
                first = next(iter(sorted(result.skipped)))
                status += (
                    f" Skipped {first} ({len(result.skipped)} total). Hover over Sync for details."
                )
            self.statusBar().showMessage(status, 0 if result.skipped else 8000)
        else:
            self._sync_repo_btn.setToolTip(str(result))
            self.statusBar().showMessage(str(result), 0)

    def _toggle_auto_sync(self, state: int) -> None:
        """Start or stop the auto-sync timer."""
        enabled = Qt.CheckState(state) == Qt.CheckState.Checked
        if enabled:
            self._auto_sync_timer.start()
        else:
            self._auto_sync_timer.stop()
        get_config_manager().update(**{"espanso.auto_sync": enabled})

    # ── Callbacks ───────────────────────────────────────────────────────────

    def _do_import(self) -> None:
        """Open a file dialog and import selected template JSON file(s)."""
        from PyQt6.QtWidgets import QFileDialog

        from espansr.core.templates import import_template

        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Import Templates",
            "",
            "JSON Files (*.json);;All Files (*)",
        )
        if not paths:
            return

        from pathlib import Path

        succeeded = 0
        failed = 0
        last_name = ""
        for p in paths:
            result = import_template(Path(p))
            if result.template:
                succeeded += 1
                last_name = result.template.name
            else:
                failed += 1

        self._browser.refresh()
        if last_name:
            self._browser.select_template_by_name(last_name)

        parts = []
        if succeeded:
            parts.append(f"Imported {succeeded} template(s)")
        if failed:
            parts.append(f"{failed} failed")
        self.statusBar().showMessage(", ".join(parts), 5000)

    def _on_template_saved(self, template) -> None:
        """Refresh browser and Espanso output after a template is saved."""
        self._browser.refresh()
        self._browser.select_template_by_name(template.name)
        self._do_sync(save_current=False)

    def _on_template_deleted(self, template) -> None:
        """Clear deleted template state and publish the remaining templates."""
        self._editor.clear()
        self._do_sync(save_current=False)

    def _on_splitter_moved(self, pos: int, index: int) -> None:
        """Persist splitter position when the user drags it."""
        self._config.ui.splitter_sizes = list(self._splitter.sizes())
        self._config.ui.panel_sizes = capture_panel_sizes(
            self._layout_splitters, self._config.ui.panel_sizes
        )
        self._persist_ui("splitter_sizes", "panel_sizes")

    def closeEvent(self, event) -> None:
        """Persist window geometry and state on close."""
        ui = self._config.ui
        ui.window_width = self.width()
        ui.window_height = self.height()
        ui.window_x = self.x()
        ui.window_y = self.y()
        ui.window_maximized = self.isMaximized()
        ui.window_geometry = base64.b64encode(self.saveGeometry().data()).decode()
        ui.splitter_sizes = list(self._splitter.sizes())
        ui.panel_sizes = capture_panel_sizes(self._layout_splitters, ui.panel_sizes)
        t = self._browser.get_current_template()
        ui.last_template = t.name if t else ""
        self._persist_ui(
            "window_width",
            "window_height",
            "window_x",
            "window_y",
            "window_maximized",
            "window_geometry",
            "splitter_sizes",
            "panel_sizes",
            "last_template",
        )
        super().closeEvent(event)


def launch() -> None:
    """Create the QApplication and launch the main window."""
    app: Optional[QApplication] = QApplication.instance()  # type: ignore[assignment]
    if app is None:
        app = QApplication(sys.argv)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())
