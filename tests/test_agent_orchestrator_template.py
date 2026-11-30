"""Contract for the prompt that Espansr hands to a receiving assistant.

These checks exercise discovery and guard instructions that govern the dry
scenarios. Session routing and the effects of a receiving model are owned
outside Espansr.
"""

import json
import re
from pathlib import Path

import pytest

from espansr.core.command_catalog import build_command_catalog
from espansr.core.command_groups import groups_for
from espansr.core.discovery import prompt_note_triggers
from espansr.core.templates import Template, TemplateManager
from espansr.integrations.validate import validate_template
from espansr.ui.commands_popup import CommandsPopupDialog

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
TRIGGER = ":agent-orchestrator"
FOOTER = "USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n"


@pytest.fixture
def template() -> Template:
    path = TEMPLATES / "agent_orchestrator.json"
    return Template.from_dict(json.loads(path.read_text(encoding="utf-8")))


def test_agent_orchestrator_is_discoverable_and_copies_full_prompt_to_scratchpad(qtbot, template):
    assert validate_template(template) == []
    assert template.trigger == TRIGGER
    assert not template.variables
    assert not template.next_triggers
    assert template.content.endswith(FOOTER)
    assert prompt_note_triggers().count(TRIGGER) == 1

    dialog = CommandsPopupDialog(entries=build_command_catalog(TemplateManager(TEMPLATES)))
    qtbot.addWidget(dialog)
    dialog._search_edit.setText(TRIGGER)
    entries = dialog._visible_entries()
    [entry] = [match for match in entries if match.trigger == TRIGGER]
    assert "keep-moving" in {group.id for group in groups_for(entry)}
    dialog._summary_table.setCurrentCell(entries.index(entry), 0)
    assert "Coordinate workers" in dialog._detail_widget._cue_label.text()
    dialog._detail_widget._scratchpad_btn.click()
    assert dialog._scratchpad.toPlainText() == template.content


def section(template: Template, start: str, end: str) -> str:
    return template.content.split(f"## {start}\n", 1)[1].split(f"## {end}\n", 1)[0]


def test_indexes_every_current_spec_and_refills_available_capacity(template):
    scope = section(template, "Establish scope and index the specs", "Keep ready work moving")
    schedule = section(template, "Keep ready work moving", "Choose a route")
    assert "Index every in-scope feature spec" in scope
    assert "stable IDs" in scope and "exact source and revision" in scope
    assert "which proof each dependency needs" in scope
    assert "without launching sessions or applying effects" in scope
    assert "writable scopes and effects are disjoint" in schedule
    assert "current row and owner before launch" in schedule
    assert "start newly eligible work while other workers continue" in schedule
    assert "Use no fixed cap on specs, runners, sub-agents, or waves" in schedule
    assert "observed tool, host, account, and workspace capacity" in schedule
    assert "Serialize shared contracts, migrations, conflicting edits" in schedule
    assert "Workers stop at their receipts" in schedule


def test_routes_each_worker_with_independent_native_settings_and_readback(template):
    routing = section(template, "Choose a route", "Manage worktrees and integrate")
    assert re.findall(r"^- \*\*(.+?)\*\*", routing, flags=re.MULTILINE) == [
        "Optimized (default).",
        "Explicit.",
    ]
    assert "Keep parent and worker settings separate" in routing
    assert "Model, reasoning effort, and service speed are independent controls" in routing
    assert "fastest supported settings adequate for the specific job" in routing
    assert "exactly the model, effort, and speed specified for that scope" in routing
    assert "Hold only the affected branch" in routing
    assert "best supported alternative as a proposal" in routing
    assert "each worker's actual settings after launch" in routing
    assert "A missing or different exact receipt holds that branch's acceptance" in routing


def test_integrates_isolated_worktrees_and_verifies_coherent_releases(template):
    integration = section(
        template, "Manage worktrees and integrate", "Verify and release at a checkpoint"
    )
    release = section(template, "Verify and release at a checkpoint", "Update context and resume")
    assert "isolated worktree and branch for each writable assignment" in integration
    assert "current canonical head" in integration
    assert "common base and both intents" in integration
    assert "retire clean worktrees owned by this run" in integration
    assert "preserve user edits, and rerun affected checks" in integration
    assert "Run focused checks for each contribution" in release
    assert "code, relevant dependencies, test inputs, and target still match" in release
    assert "Run full suites and required CI at the checkpoints" in release
    assert "integration, publication, and deployment as separate states" in release
    assert "Keep intermediate merges on the integration branch" in release
    assert (
        "Batch reviewed changes for CI and deployment at a coherent release checkpoint" in release
    )
    assert "Fix the candidate revision for verification" in release
    assert "keep independent work moving in its own worktrees" in release
    assert "when downstream work needs an installed prerequisite" in release
    assert "the result at the user's normal entry point" in release
    assert (
        "Publish, deploy, or change permissions only within the authorized stage"
        in template.content
    )


def test_checkpoint_updates_connected_owners_and_reconciles_before_retry(template):
    checkpoint = section(template, "Update context and resume", "Report")
    report = template.content.split("## Report", 1)[1]
    assert "one current, durable index and checkpoint" in checkpoint
    assert "exact request or a versioned reference" in checkpoint
    assert "next release checkpoint, and publication state" in checkpoint
    assert "exact operation, worker and worktree IDs" in checkpoint
    assert "at material changes, handoffs, and before context is lost" in checkpoint
    assert (
        "configured work-tracking and knowledge tools through their existing owners" in checkpoint
    )
    assert (
        "Check off the exact task or occurrence once the outcome meets its acceptance checks"
        in checkpoint
    )
    assert "Read back that update" in checkpoint
    assert "Preserve open, held, and partial work" in checkpoint
    assert "original owner receipts, and current target state" in checkpoint
    assert "Reconcile the same operation before any retry" in checkpoint
    assert "Preserve Stop and user changes" in checkpoint
    assert "a retry under that identity is safe" in checkpoint
    assert not re.search(r"\b(?:obsidian|todoist)\b", template.content, flags=re.IGNORECASE)
    assert "count each receipt once" in report
    assert "account for parallel overlap" in report
