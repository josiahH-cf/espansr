"""Contract for :article-flow-revision, Article Flow's revision entry prompt.

Espansr owns the expansion; Article Flow owns validation and publication. Expanding the trigger inserts the prompt and
nothing else: it starts no Article Flow run and publishes nothing.
"""

import hashlib
import json
from pathlib import Path

import pytest

from espansr.core.command_groups import COMMAND_GROUPS
from espansr.core.discovery import SYSTEM_TRIGGERS, render_docs_note_list, render_quick_help

ROOT = Path(__file__).resolve().parents[1]
NOTE = ROOT / "templates" / "article_flow_revision.json"
# Exact approved prompt contract; intentional edits must update this pin.
SUPPLIED_SHA256 = "8cd86c710d40fbb7af30a57c78fc5593ee392978a4b688a9063052231dbf821d"


def _note() -> dict:
    return json.loads(NOTE.read_text(encoding="utf-8"))


def _prose(text: str) -> str:
    return " ".join(text.split())


def test_the_prompt_matches_the_revision_contract_byte_for_byte():
    content = _note()["content"]
    assert hashlib.sha256(content.encode("utf-8")).hexdigest() == SUPPLIED_SHA256


def test_it_is_a_shareable_bundled_note_with_its_own_trigger():
    note = _note()
    assert note["trigger"] == ":article-flow-revision"
    assert "local_only" not in note
    assert note["capability_id"] == "article-flow-revision"
    triggers = {
        json.loads(path.read_text(encoding="utf-8"))["trigger"]
        for path in (ROOT / "templates").glob("*.json")
    } | set(SYSTEM_TRIGGERS)
    clashing = [t for t in triggers - {note["trigger"]} if t.startswith(note["trigger"])]
    shadowing = [t for t in triggers - {note["trigger"]} if note["trigger"].startswith(t)]
    assert (clashing, shadowing) == ([], [])


def test_it_is_discoverable_in_help_docs_and_its_group():
    assert ":article-flow-revision" in render_quick_help()
    assert "`:article-flow-revision`" in render_docs_note_list()
    groups = [g.id for g in COMMAND_GROUPS if "article-flow-revision" in g.capabilities]
    assert groups == ["explain-communicate"]


@pytest.mark.parametrize(
    "promise",
    [
        "First contextualize; do not edit yet.",
        "I should not have to upload or paste source.json or article.md.",
        "retain the COMPLETE retrieved JSON, unchanged",
        "Add a fresh unique ?article-flow=REQUEST_TAG",
        "Never invent identity fields, calculate source hashes from browser-rendered text",
        "Keep my actual feedback separate from generated text.",
        "Use a semantic visual_plan for any new or replaced diagram",
        "An arrow exists only when you supply it",
        "create and return a downloadable ZIP file",
        "Include revision-bundle.json",
        "Keep INGESTION.txt in the ZIP and return its text as a copyable handoff",
        "Put all files at the ZIP root.",
        '"article_flow_bundle_version":"1.0.0"',
        '"candidate_file":"SLUG.revised.md"',
        '"author_feedback_file":"author-feedback.txt"',
        "Only the existing owner may publish after the author explicitly authorizes",
        "Failed checks retain the candidate for resolution rather than silently rewriting it.",
    ],
)
def test_the_prompt_keeps_the_contract_article_flow_imports(promise):
    assert promise in _prose(_note()["content"])


def test_the_first_reply_asks_for_thoughts_and_waits_before_drafting():
    content = _prose(_note()["content"])
    first_reply = content.split("For your first reply,", 1)[1]
    assert first_reply.index("after contextualization") < first_reply.index(
        "then ask for my thoughts"
    )
    assert first_reply.index("then ask for my thoughts") < first_reply.index(
        "Stop and wait for my reply"
    )
    assert "before drafting or producing the ZIP." in first_reply


@pytest.mark.parametrize(
    "requirement",
    [
        "verified Tuesday publication receipt for this review cycle",
        "exact canonical article URL, exact revision-source URL and verified source revision",
        "A queued, drafted, pushed, previous-cycle or merely live article is not",
        "If the receipt is missing, ambiguous, or stale",
        "Never pick the most recent article as a fallback.",
        "handoff comments in Todoist when accessible.",
        "VERIFIED LIVE state",
        "small pasted receipt with those fields",
        "Standalone (the user explicitly selects an article by name or URL",
        "Only in explicitly named standalone mode, if a legacy page",
        "use the authorized connected browser to reproduce and verify",
        "If actual browser access, permissions, or capture is unavailable",
        "never present it as observed evidence or original author experience.",
        "Keep the review PDF and raw/private evidence outside the import ZIP.",
        "change the importer schema.",
        "Do not start publication, call a publish command",
    ],
)
def test_wednesday_gates_and_private_boundary_are_explicit(requirement):
    assert requirement in _prose(_note()["content"])
