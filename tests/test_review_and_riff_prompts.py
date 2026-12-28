"""Contracts and product discovery for review and reconciliation notes.

These checks qualify reusable instructions and exact rendered prompt delivery;
they do not claim a receiving assistant ran a review or changed another system.
"""

import json
import re
from pathlib import Path

import pytest

from espansr.core.capability_catalog import build_catalog
from espansr.core.command_catalog import build_command_catalog
from espansr.core.command_groups import command_cue, groups_for
from espansr.core.config import Config
from espansr.core.discovery import prompt_note_triggers, render_docs_note_list, render_quick_help
from espansr.core.templates import Template, TemplateManager
from espansr.integrations.validate import validate_template

ROOT = Path(__file__).resolve().parents[1]
MARKER = "USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK."
NOTES = (
    ("annotate", ":annotate", "annotation-review", {"explain-communicate"}),
    ("tldr", ":tldr", "item-summary", {"explain-communicate"}),
    (
        "repo_reconcile",
        ":repo-reconcile",
        "repository-reconciliation",
        {"check-work", "tools-setup"},
    ),
    ("dot_check_in", ":dot-check-in", "dot-check-in-review", {"personal-programs"}),
    ("dot_morning", ":dot-morning", "dot-morning-review", {"personal-programs"}),
    ("dot_night", ":dot-night", "dot-night-review", {"personal-programs"}),
    ("riff", ":riff", "idea-riff", {"clarify-specs"}),
    ("simplest_thing", ":simplest-thing", "simplest-thing", {"keep-moving"}),
    ("dense_plan", ":dense-plan", "dense-plan", {"clarify-specs", "carry-context"}),
    ("falsify", ":falsify", "skeptical-debate", {"research-challenge"}),
)


def load(stem):
    return json.loads((ROOT / "templates" / f"{stem}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def catalogs():
    return (
        build_command_catalog(TemplateManager(templates_dir=ROOT / "templates"), Config()),
        build_catalog(ROOT / "templates"),
    )


@pytest.mark.parametrize("stem,trigger,capability,groups", NOTES)
def test_complete_prompt_reaches_all_discovery_surfaces(
    stem, trigger, capability, groups, catalogs
):
    data = load(stem)
    template = Template.from_dict(data)
    assert data["trigger"] == trigger
    assert data["capability_id"] == capability
    assert data["description"] and data["category"] and data["stage"]
    assert validate_template(template) == []
    assert template.render({}) == data["content"]
    assert template.content.endswith(MARKER + "\n\n")
    assert template.next_triggers == []
    assert not data["replaces"]
    assert prompt_note_triggers().count(trigger) == 1
    assert any(line.strip().startswith(trigger + " ") for line in render_quick_help().splitlines())
    assert f"`{trigger}`" in render_docs_note_list()
    entries, catalog = catalogs
    assert catalog["validation"] == "passed"
    entry = next(e for e in entries if e.trigger == trigger)
    assert {g.id for g in groups_for(entry)} == groups
    assert command_cue(entry)[1]
    descriptor = next(e for e in catalog["entries"] if e["capability_id"] == capability)
    assert descriptor["execution"]["classification"] == "prompt-only"
    assert all(t not in data["content"] for t in prompt_note_triggers() if t != trigger)
    # Both the generated list and the actual explanatory paragraph name each note.
    docs = (ROOT / "docs/TEMPLATES.md").read_text(encoding="utf-8")
    assert docs.count(f"`{trigger}`") >= 2


def assert_instructions(stem, *phrases):
    content = load(stem)["content"]
    assert [phrase for phrase in phrases if phrase not in content] == []


def test_dot_check_in_opens_only_the_menu_and_binds_dictation_to_this_chat():
    data = load("dot_check_in")
    prompt = Template.from_dict(data).render({})
    menu = (
        "Do you want to:\n\n"
        "1. Check the status of the things running currently?\n"
        "2. Give me feedback to plan and build?\n"
        "3. Close out the day and prepare for tomorrow?"
    )
    assert prompt.count(menu) == 1
    opening, remainder = prompt.split(menu)
    assert all(phrase in opening for phrase in ("check-in", "check in", "checkin"))
    assert "only this menu" in opening and "no tools" in opening
    assert "private check-in" in opening
    assert "same chat" in remainder
    assert "one breath" in remainder and "corrections" in remainder
    assert "another numbered list" in remainder


def test_dot_check_in_keeps_work_with_the_selected_owner_and_finish():
    text = load("dot_check_in")["content"]
    _, status, feedback, closing = re.split(r"^## [123] ", text, flags=re.MULTILINE)
    assert "read-only" in status and "original" in status
    assert "plan only" in feedback and "build" in feedback
    assert "oa_launch_managed_local" in feedback and "oa_launch_status" in feedback
    assert "delivery_finish=publish" in feedback
    assert "oa_day_review" in feedback and "delivery_finish=install" in feedback
    assert "repository_resource_id" in feedback and "route_id" in feedback
    assert "installed" in feedback and "operation ID" in feedback
    assert "Stop" in feedback and "uncertain" in feedback
    assert "“3”" in closing and "review only" in closing
    assert "oa_read_capabilities" in closing
    assert '"selected":"template:dot_night"' in closing
    assert "oa_nightly_work" in closing and "saved order" in closing
    assert "Only OA" in closing and "morning position" in closing


def test_falsify_scopes_pushback_to_the_case_and_preserves_sound_arguments():
    assert_instructions(
        "falsify",
        "Stay within the requested scope",
        "Let the user change the role, scope, or context",
        "strongest fair version",
        "established facts as the baseline",
        "Always give the strongest relevant pushback",
        "hypothetical counterexamples or tests",
        "Do not invent facts, sources, beliefs, motives, or conclusions",
        "For a sound argument, acknowledge that it survives and test its boundary",
        "where the case breaks, if anywhere, and what still holds",
        "End with one question or test",
        "Do not revise the argument, recommend a decision, implement a fix, or take action",
    )


def test_falsify_requires_opt_in_for_a_neutral_independent_handoff():
    assert_instructions(
        "falsify",
        "fresh independent session only on explicit request",
        "the scoped question and the minimum neutral facts",
        "Leave out the prior verdict and framing by default",
        "without carrying over the conversation",
        "give the user the neutral brief to paste",
        "say the independent session did not run",
        "Bring back the independent response separately",
    )


def test_annotation_covers_any_material_and_revises_with_advice():
    assert_instructions(
        "annotate",
        "workflow-agnostic",
        "questions, blockers, specifications, repository findings, a plan",
        "show the substance itself immediately and comprehensively in console/chat",
        "stable identifiers",
        "native methods only when the current app actually supports them",
        "ordinary console replies by number, quoted text or name",
        "partial or out of order",
        "edit the affected material and give your advice in the same pass",
        "Annotation or approval of wording does not by itself authorize",
    )


def test_directional_annotation_separates_success_from_context_and_possible_actions():
    assert_instructions(
        "annotate",
        "space, Goal, Project, portfolio",
        "lasting end states",
        "observable evidence",
        "separate tables",
        "End states",
        "Missing context",
        "Suggested actions",
        "Label proposals and inferences",
        "multiple end states",
        "arbitrary first result",
        "invent a deadline",
    )


def test_tldr_preserves_each_item_outcome_and_human_decision():
    assert_instructions(
        "tldr",
        "workflow-agnostic",
        "one simple TLDR for each relevant item",
        "no arbitrary three-bullet rule, fixed item count, or quota",
        "outcome, suggestion, recommendation, update, action, open question, blocker or decision",
        "what to check, answer, choose or approve",
        "explain <number>",
        "Put any approval request together at the end",
        "Preserve prior authorization",
        "imply silence approves anything",
    )


def test_canary_runs_the_real_entrypoint_and_requires_cleanup_for_pass():
    template = Template.from_dict(load("canary_runner"))
    assert template.trigger == ":canary-runner"
    assert validate_template(template) == []
    prompt = template.render({})
    assert "Run the canary rather than merely proposing one" in prompt
    assert "invoke the real supported entrypoint" in prompt
    assert (
        "Do not repair application code, change its expected behavior, or weaken checks" in prompt
    )
    assert "Delete only resources whose ownership by this canary is established" in prompt
    assert "A cleanup-only request must not generate new test data or rerun the canary" in prompt
    _, _, report = prompt.partition("Start with CANARY RUN and one status")
    statuses = dict(re.findall(r"^- ([A-Z]+): (.+)$", report, re.MULTILINE))
    assert "required canary cleanup was confirmed complete" in statuses["PASS"]
    assert "observed failure or incorrect result" in statuses["FAIL"]
    assert "required cleanup could not be fully verified" in statuses["PARTIAL"]
    assert "No meaningful canary execution" in statuses["BLOCKED"]


def test_test_speed_protects_uncommitted_changes_when_undoing_a_slowdown():
    assert_instructions(
        "test_speed",
        "Check for existing edits",
        "concurrent edits before undoing a change",
        "Never restore, stash, or reset a file containing someone else's uncommitted work",
        "If a result is worse or unstable, narrow or undo only your own change",
        "If you cannot isolate it safely, preserve the work",
        "compare pass, fail, skip, and expected-failure counts",
    )


def test_reconciliation_integrates_and_prunes_without_bypassing_ownership_or_ci():
    assert_instructions(
        "repo_reconcile",
        "Global means the whole selected repository",
        "unique commits and equivalent squash-merged changes",
        "both tracked and untracked work, worktree ownership, active sessions",
        "continue clear authorized work",
        "Merge relevant code through the repository's established branch and pull-request process",
        "ask when competing intentions cannot be established",
        "Limit code edits to resolving conflicts and fixing breakage caused by integration",
        "policy permit a justified change",
        "never use an administrative merge bypass",
        "not permission to force-push main",
        "confirmed owned, inactive, clean, obsolete",
        "their unique work is integrated or otherwise preserved",
        "resolved absolute paths remain within",
        "Preserve dirty, active, unique, unknown or third-party work",
        "Age alone proves nothing",
        "obtain any required specific confirmation before acting",
    )


@pytest.mark.parametrize("stem", ["dot_morning", "dot_night"])
def test_dot_reviews_reuse_owners_and_preserve_actual_source_and_effect_state(stem):
    assert_instructions(
        stem,
        "on-demand",
        "Console means the existing Obsidian Agent Console",
        "timezone",
        "business",
        "work calendars",
        "Todoist",
        "unknown, not empty",
        "material questions",
        "approval round",
    )
    content = load(stem)["content"].lower()
    for distinction in ("queued", "running", "delivered", "uncertain", "original", "read-only"):
        assert distinction in content


@pytest.mark.parametrize("stem", ["dot_morning", "dot_night"])
def test_dot_reviews_include_the_task_caps_and_preserve_earlier_text(stem):
    expected = (
        "Keep task titles to one line of at most 80 characters and task descriptions to at most "
        "5 lines of 100 characters, and keep goal and project outcomes to one sentence; before "
        "replacing a title or description, keep the earlier text in a Todoist comment."
    )
    content = load(stem)["content"]
    assert content.count(expected) == 1
    assert "These limits apply only to text this review writes." in content
    assert "Leave existing text intact unless the user directs a change." in content


@pytest.mark.parametrize("stem", ["dot_morning", "dot_night"])
def test_dot_rewording_requires_user_direction_even_with_a_date_suggestion(stem):
    content = load(stem)["content"]
    guard = "Never write a task labeled `na-ai`; suggest its change in one line instead."
    assert content.index(guard) < content.index("before replacing a title or description")
    _, edits = content.split("## Carry checkpoint edits forward", 1)
    assert "Use `checkpoint-reword` only when the user requested or approved the edit" in edits
    assert "For user-authorized wording plus a suggested date, apply the wording" in edits
    assert "For wording plus a suggested date, apply the wording" not in edits


def test_dot_reviews_keep_checkpoints_under_their_change_classes():
    assert_instructions(
        "dot_morning",
        "Apply the settled plan as checkpoint changes under each project's entrypoint task in "
        "Todoist, through the existing Day review owner.",
        "mark a checkpoint done after verification",
        "move a waiting entrypoint's next occurrence to its check-by date while keeping its "
        "recurrence",
        "clear a verified wait",
        "set or move the single `nra` daily pick",
        "Apply without asking again on the exact current checkpoint",
        "For a recommended change, send `proposed: true`",
        "Send a directly settled change through its existing owner.",
        "Entrypoint creation uses its existing setup owner.",
        "Never write a task labeled `na-ai`; suggest its change in one line instead.",
        "Leave the Daily Note to the Day review owner's Next Right Action and project link lines.",
    )
    assert (
        "Keep settled preparation and work references in existing owning records when supported "
        "and authorized so another review can recover them."
    ) not in load("dot_morning")["content"]
    assert_instructions(
        "dot_night",
        "Entrypoint tasks and their checkpoint sub-tasks are not ordinary flexible tasks.",
        "Move a waiting entrypoint's next occurrence to its check-by date through the Day "
        "review owner's entrypoint-check-by change, keeping its recurrence, without asking.",
        "For user-authorized wording plus a suggested date, apply the wording and keep "
        "the original date until directed.",
        "Never write a task labeled `na-ai`; suggest its change in one line instead.",
    )


def test_morning_starts_suitable_context_backed_work_when_requested():
    assert_instructions(
        "dot_morning",
        "current Week context, known answers and original work receipts",
        "one Console calendar feed does not establish complete coverage",
        "Check Console and Todoist stability",
        "physical or human-only tasks, ready AI work and work needing context",
        "When the user asks to start work",
        "A task title alone is insufficient context",
        "Before launch, check for an existing admission and keep its identity.",
        "preserve every Stop",
        "Start independent ready work while unrelated questions remain open",
        "A queued response does not prove execution",
    )


def test_night_prepares_and_reschedules_without_changing_deadline_or_recurrence_meaning():
    assert_instructions(
        "dot_night",
        "today and tomorrow in the user's local timezone",
        "Read tomorrow's business and work calendars",
        "Perform supported preparation within the invocation's scope",
        "current intent, calendar commitments, dependencies and task context",
        "Preserve every unrelated field",
        "Do not blindly roll all overdue tasks forward",
        "pass a real deadline, end or reinterpret a repetition",
        "existing owning records",
        "If persistence is unavailable, provide the handoff inline",
    )


@pytest.mark.parametrize(
    "stem,instruction",
    [
        ("annotate", "apply unambiguous requested revisions directly"),
        ("tldr", "Produce the summary immediately without a format-approval step"),
        ("repo_reconcile", "do not stop after the audit to seek blanket or per-item approval"),
        (
            "dot_morning",
            "start eligible work without another permission question or per-task approval",
        ),
        ("dot_night", "do not ask for another blanket or per-task approval"),
        ("riff", "begin exploring, challenging and testing it immediately"),
    ],
)
def test_settled_intent_proceeds_without_an_extra_approval_gate(stem, instruction):
    assert_instructions(stem, instruction)


def test_automaticity_retains_requested_approval_and_required_boundaries():
    assert_instructions("tldr", "Put any approval request together at the end")
    assert_instructions("repo_reconcile", "Required specific confirmations still apply")
    assert_instructions("dot_morning", "actual available grants and routes")
    assert_instructions("dot_night", "pass a real deadline, end or reinterpret a repetition")
    assert_instructions("riff", "This is an advisory conversation")


def test_riff_tests_the_simplest_option_in_wider_context_without_implementing():
    assert_instructions(
        "riff",
        "relevant wider context",
        "Always consider and recommend the simplest thing that could work",
        "prior attempts",
        "existing solution, a manual approach, a smaller version, reuse",
        "deferral or doing nothing",
        "Challenge the premise",
        "concrete example, counterexample, walkthrough, boundary case or available evidence",
        "Distinguish an illustrative thought experiment from an observed real-world test",
        "confirm or falsify the key assumption",
        "Do not implement, buy, publish, launch background work, alter tasks",
    )


def test_simplest_thing_performs_and_retests_authorized_work_against_the_outcome():
    assert_instructions(
        "simplest_thing",
        "its non-negotiables, and the observable check",
        "Inspect the relevant existing flow",
        "Make the smallest viable change or action within the user's authorization.",
        "Preserve unrelated work and state.",
        "expand the approach just enough to meet an unmet requirement within scope",
        "external actions that lack authorization",
        "Run the actual changed flow",
        "safe, representative data",
        "If the first pass misses, use the observed difference to revise",
        "Rerun the failing check and any affected checks",
        "Don't stage a failure when the first pass works.",
        "report exactly what remains unverified",
        "any correction and retest, and known limitations",
    )


def test_dense_plan_plans_falsifies_and_reviews_after_agreement_without_executing():
    assert_instructions(
        "dense_plan",
        "an implementation, a goal to carry out, an outcome to reach, or a process to follow",
        "follow the plan or hand it to an agent to execute",
        "Do not execute it, start the work, or switch the session into a planning mode.",
        "in one batch with a recommended answer for each",
        "the check that proves it worked, and what to do if it fails",
        "ending with an independent adversarial review of the finished work against this plan",
        "what an executor with no prior context needs",
        "Before showing the plan, attack it.",
        "a simpler route to the same outcome",
        "Do not invent facts to make the plan look stronger",
        "Ask the user to agree or adjust it, and revise until they agree.",
        "Once the plan is agreed, review it adversarially as a fresh executor",
        "without changing the agreed outcome or scope",
        "one copy-ready block",
    )


@pytest.mark.parametrize("stem,trigger,capability,groups", NOTES)
def test_public_notes_have_no_personal_instance_values(stem, trigger, capability, groups):
    text = (ROOT / "templates" / f"{stem}.json").read_text(encoding="utf-8")
    private_values = r"\b\d{4}-\d{2}-\d{2}\b|[A-Z]:\\|/home/|\.ts\.net|@[^\s]+\.[a-z]"
    assert re.search(private_values, text) is None
