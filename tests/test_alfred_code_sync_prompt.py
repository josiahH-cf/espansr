"""Expansion and discovery contract for Alfred Code Sync."""

import json
import re
from pathlib import Path

import yaml

from espansr.core.command_catalog import build_command_catalog
from espansr.core.command_groups import command_cue, groups_for
from espansr.core.config import Config
from espansr.core.templates import Template, TemplateManager
from espansr.integrations.espanso import render_matches
from espansr.integrations.validate import validate_template

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
NOTE = TEMPLATES / "alfred_code_sync.json"


def test_alfred_sync_expands_as_one_complete_static_prompt():
    data = json.loads(NOTE.read_text(encoding="utf-8"))
    template = Template.from_dict(data, NOTE)
    assert validate_template(template) == []
    assert template.category == "workflow"
    assert template.variables == []
    (match,) = yaml.safe_load(render_matches([template]))["matches"]
    assert match == {"trigger": ":alfred-code-sync", "replace": data["content"]}
    prompt = match["replace"]
    assert re.findall(r"^## (\d+)\. ", prompt, re.MULTILINE) == list("1234567")
    assert prompt.endswith("USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n")


def test_alfred_sync_checks_before_publication_and_requires_founder_evidence():
    prompt = json.loads(NOTE.read_text(encoding="utf-8"))["content"]
    assert "Alfred's registry and actual signed-in accounts" in prompt
    assert not re.search(r"/home/|/Users/|github\.com/|[\w.-]+/Alfred\b", prompt)
    check = prompt.index("Run `python3 tools/check.py` against the exact publication candidate")
    assert prompt.index("Verify the actual remote before acting") < check
    assert check < prompt.index("Publish by fast-forward to `main`")
    assert "Never force-push, discard work" in prompt
    assert "python3 -B tools/alfred.py readiness --online" in prompt
    assert "Keep readiness probes read-only and separate from repairs" in prompt
    assert "Avoid duplicate tasks and speculative completion claims" in prompt
    assert "Never assume a successful push means the other machine has received" in prompt
    assert "Mark missing or stale evidence as unverified" in prompt
    assert "**one or two prioritized next actions**" in prompt


def test_alfred_sync_is_discoverable_alongside_repository_and_readiness_checks():
    entries = build_command_catalog(TemplateManager(templates_dir=TEMPLATES), Config())
    (entry,) = (entry for entry in entries if entry.trigger == ":alfred-code-sync")
    assert {group.id for group in groups_for(entry)} == {"check-work", "tools-setup"}
    assert command_cue(entry)[0] == "Sync Alfred"
