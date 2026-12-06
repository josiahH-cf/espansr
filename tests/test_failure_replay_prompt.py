"""Template expansion and discovery contract for Failure Replay."""

import json
from pathlib import Path

from espansr.core.command_catalog import build_command_catalog
from espansr.core.command_groups import command_cue, groups_for
from espansr.core.config import Config
from espansr.core.discovery import PROMPT_SECTIONS, render_docs_note_list, render_quick_help
from espansr.core.templates import Template, TemplateManager
from espansr.integrations.validate import validate_template

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "templates" / "failure_replay.json"


def test_failure_replay_expands_to_the_local_replay_instructions():
    data = json.loads(PATH.read_text(encoding="utf-8"))
    template = Template.from_dict(data, PATH)
    content = template.render({})

    assert (template.trigger, template.category, template.stage) == (
        ":failure-replay",
        "workflow",
        "failure-replay",
    )
    assert template.variables == template.next_triggers == template.replaces == []
    assert validate_template(template) == []
    assert content == data["content"]
    assert content.endswith("USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n")
    steps = (
        "Freeze what was known",
        "Fail first",
        "Test the smallest candidate",
        "Leave a concise receipt",
    )
    assert all(step in content for step in steps)
    assert [content.index(step) for step in steps] == sorted(content.index(step) for step in steps)
    assert "Honor recorded refusals and missing permissions." in content
    assert "Keep live launches, fixes, and publication outside this command." in content


def test_failure_replay_appears_in_maintenance_help_and_live_check_work_group():
    manager = TemplateManager(templates_dir=ROOT / "templates")
    (entry,) = (
        entry
        for entry in build_command_catalog(manager, Config())
        if entry.trigger == ":failure-replay"
    )

    assert entry.capability_id == "failure_replay"
    assert entry.content == json.loads(PATH.read_text(encoding="utf-8"))["content"]
    assert [group.id for group in groups_for(entry)] == ["check-work"]
    assert command_cue(entry) == (
        "Replay a failure",
        "Frozen local evidence can show why a decision failed and test a correction with mocks.",
    )
    assert not entry.workflows
    assert [
        section.title
        for section in PROMPT_SECTIONS
        for trigger, _ in section.entries
        if trigger == entry.trigger
    ] == ["Project and maintenance prompts"]
    assert (
        sum(
            line.strip().startswith(":failure-replay ") for line in render_quick_help().splitlines()
        )
        == 1
    )
    assert render_docs_note_list().count(":failure-replay") == 1
