"""Contract for the existing Dot Morning Review expansion."""

import json
from pathlib import Path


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
