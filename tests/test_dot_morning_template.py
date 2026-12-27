"""Contracts for the Dot Morning and Night expansions."""

import json
import re
from pathlib import Path

import pytest

from espansr.core.templates import Template


def test_dot_morning_opens_day_owner_before_dispatch_and_uses_current_project_context():
    template_path = Path(__file__).resolve().parents[1] / "templates" / "dot_morning.json"
    template = json.loads(template_path.read_text(encoding="utf-8"))
    prompt = template["content"]
    read, launch = prompt.split("## Start and follow suitable work", maxsplit=1)

    assert template["trigger"] == ":dot-morning"
    assert template["capability_id"] == "dot-morning-review"
    assert "Use `oa_day_review` with `mode: open`" in read
    assert "A rundown alone ends after the read" in read
    assert "review ID and frame" in read
    assert "For each relevant Project" in read
    assert "Keep personal check-in answers with their private cloud owner" in read

    assert "Resolve the exact Project and task from the conversation and current records" in launch
    assert launch.index("fresh `oa_read_context` read") < launch.index(
        "Use the existing selection and launch owners"
    )
    assert "reconcile the original operation before retrying" in launch
    assert "preserve every Stop" in launch
    assert prompt.endswith("USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n")


def _content(stem):
    path = Path(__file__).resolve().parents[1] / "templates" / f"{stem}.json"
    return json.loads(path.read_text(encoding="utf-8"))["content"]


POSITION = (
    '{"kind": "agent-sync-position", "project_id": "...", "task_id": "...", "confirmed": true}'
)
FOLLOW = 'agent_sync: {"resume": true, "project_id": "...", "task_id": "..."}'


def test_dot_morning_resumes_one_confirmed_task_before_any_rundown():
    prompt = _content("dot_morning")
    resume, rest = prompt.split("## Read the current day", maxsplit=1)

    assert 'with `mode: open` and `agent_sync: {"resume": true}`' in resume
    assert "Start here unless the user asks for a rundown" in resume
    assert "leave other Projects out" in resume
    assert "Ask the user to confirm that task before moving on" in resume
    assert "send `mode: answer` with the shown frame and only this change" in resume
    assert POSITION in resume and FOLLOW in resume
    assert "Confirming starts no work and changes no task" in resume
    assert "With no confirmed position, say so" in resume
    assert "A status question is a read and starts nothing" in resume
    assert rest.lstrip().startswith("Give the day's rundown only when the user asks for it.")
    assert 'with `mode: open` and `agent_sync: {"rundown": true}`' in rest


def test_dot_night_saves_the_morning_position_only_after_a_yes():
    handoff = _content("dot_night").split("## Leave a useful morning handoff", maxsplit=1)[1]

    assert "Propose one Project and one task from its checkpoint plan" in handoff
    assert "ask the user to confirm that pair" in handoff
    assert handoff.index("send `mode: open` with") < handoff.index("then `mode: answer` with")
    assert POSITION in handoff and FOLLOW in handoff
    assert "Confirming starts no work and changes no task" in handoff
    assert "Without a yes, or when the owner is unavailable or refuses" in handoff
    assert "say the position was not saved" in handoff
    assert "If the pair changed, show it again for confirmation" in handoff


# Exercise the two rendered prompts against the same Day Review decisions.
# A change of intent or date must never slip into a text-only edit.
CHECKPOINT_CHANGES = {
    "Apply without asking again": {"checkpoint-reword", "checkpoint-wait", "clear-wait"},
    "Propose with a recommendation": {
        "checkpoint-date",
        "checkpoint-add",
        "checkpoint-remove",
        "checkpoint-reorder",
        "mode-change",
        "milestone-change",
        "entrypoint-create",
    },
}


@pytest.fixture(params=["dot_morning", "dot_night"])
def planning_prompt(request):
    path = Path(__file__).resolve().parents[1] / "templates" / f"{request.param}.json"
    return Template.from_dict(json.loads(path.read_text(encoding="utf-8"))).render({})


def test_both_reviews_separate_standing_edits_from_changes_in_direction(planning_prompt):
    for rule, expected in CHECKPOINT_CHANGES.items():
        lines = [row for row in planning_prompt.splitlines() if row.startswith(f"- {rule}")]
        assert len(lines) == 1, rule
        assert set(re.findall(r"`([a-z]+-[a-z-]+)`", lines[0])) == expected
    assert "title only, keeping the same intent and date" in planning_prompt
    assert "what you are waiting on and the check-by date" in planning_prompt
    assert "apply the wording and keep the original date until directed" in planning_prompt
    assert "Verify the new title before proposing the date" in planning_prompt
    assert "omit `proposed` for direction the user already gave" in planning_prompt
    assert "Day refuses `entrypoint-create`" in planning_prompt
    assert "or reword checkpoints" not in planning_prompt
    assert "or reworded checkpoint" not in planning_prompt


def test_both_reviews_keep_partial_replies_with_the_right_question(planning_prompt):
    assert "Keep the review ID, question ID and frame private" in planning_prompt
    assert "Include the review ID and frame" not in planning_prompt
    assert "only to the original owner for the exact question shown" in planning_prompt
    assert "partial or out-of-order speech" in planning_prompt
    assert "leave unanswered parts open" in planning_prompt
    assert "read the current question instead of reusing an old answer" in planning_prompt
    assert "Keep personal check-in answers with their private cloud owner" in planning_prompt


def test_both_reviews_recover_effects_without_repeating_them(planning_prompt):
    assert "original operation ID and identical payload" in planning_prompt
    assert "Never send a second answer" in planning_prompt
    assert "report an uncertain change or position as unconfirmed" in planning_prompt
    assert "verify the saved change with `mode: follow`" in planning_prompt
    assert "read the same task fresh without repeating the edit" in planning_prompt
    assert "separate confirmation of the morning position" in planning_prompt
    assert "Only an explicit Resume lifts a Stop" in planning_prompt
    assert "Next Right Action and project link lines" in planning_prompt


def test_night_reads_the_queue_separately_from_saving_a_morning_position():
    prompt = _content("dot_night")
    queue = prompt.split("## Review overnight work", 1)[1].split("\n## ", 1)[0]
    payloads = [json.loads(raw) for raw in re.findall(r"`(\{.*?\})`", queue)]
    assert payloads == [
        {"schedule": "oa-nightly", "mode": "status"},
        {"schedule": "oa-nightly", "mode": "review"},
    ]
    assert queue.index("oa_nightly_work") < queue.index("`mode: choose`")
    assert "Only OA's service clock starts nightly work" in queue
    assert "automatic queue" in queue and "ai-candidate" in queue
    assert "Only an explicit override" in queue
    assert "replaces the entire dated order" in queue
    assert "original operation ID and identical payload" in queue
    assert "new operation ID" in queue
    assert "do not carry a stale choice" in queue
    assert "tonight_only" in queue and "time or capacity" in queue
    for key in ("night", "expected_version", "choice_version", "view_id", "items", "preferences"):
        assert f"`{key}`" in queue


def test_morning_reconciles_observed_outcomes_without_starting_or_repeating_work():
    prompt = _content("dot_morning")
    proof = prompt.split("## Account for overnight work", 1)[1].split("\n## ", 1)[0]
    assert prompt.index(proof) < prompt.index("## Start and follow suitable work")
    assert "`night_work`" in proof and "oa_nightly_work" in proof
    assert "counts only" in proof
    assert "original Run" in proof
    assert "never repeat" in proof
    assert "verified installation" in proof
    assert "draft" in proof and "publication" in proof and "report" in proof
    assert "carryover" in proof and "Stop" in proof
    assert "personal benefit" in proof
    assert "health contact" in proof
    assert "requested, assigned and observed" in proof
