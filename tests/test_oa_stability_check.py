"""The OA check stays callable, bounded and honest about actual execution."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from espansr.core.command_catalog import build_command_catalog
from espansr.core.command_groups import command_cue, groups_for
from espansr.core.config import Config
from espansr.core.discovery import prompt_note_triggers, render_docs_note_list, render_quick_help
from espansr.core.templates import Template, TemplateManager
from espansr.integrations import espanso
from espansr.integrations.validate import validate_template

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def note():
    return json.loads((ROOT / "templates/oa_stability_check.json").read_text(encoding="utf-8"))


def test_oa_check_renders_without_new_access_or_execution_metadata(note):
    assert note["name"] == "OA Stability Check"
    assert note["trigger"] == ":oa-stability-check"
    assert note["category"] == "review"
    assert note["stage"] == "verification"
    assert note["next_triggers"] == note["replaces"] == []
    assert not note.get("execution")
    template = Template.from_dict(note)
    assert validate_template(template) == []
    assert template.render({}) == note["content"]
    assert note["content"].endswith("USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n")


def test_oa_check_is_discoverable_once_in_the_real_catalog():
    manager = TemplateManager(templates_dir=ROOT / "templates")
    matches = [
        entry
        for entry in build_command_catalog(manager, Config())
        if entry.trigger == ":oa-stability-check"
    ]
    assert len(matches) == 1
    assert {group.id for group in groups_for(matches[0])} == {"check-work"}
    assert command_cue(matches[0])[0] == "Check OA stability"
    assert prompt_note_triggers().count(":oa-stability-check") == 1
    assert (
        sum(
            line.strip().startswith(":oa-stability-check ")
            for line in render_quick_help().splitlines()
        )
        == 1
    )
    assert render_docs_note_list().count("`:oa-stability-check`") == 1


@pytest.mark.parametrize(
    "obligation",
    [
        "Keep the primary checkout outside the write scope",
        "use an authorized isolated checkout when source is needed",
        "A prior policy denial stays blocked until its owner provides materially new evidence.",
        "Honor explicit model, effort, and speed.",
        "A preview, accepted dispatch, callback acknowledgment, completed turn, "
        "and verified effect each establish different facts.",
        "Reconcile timeouts or lost acknowledgments under the original operation identity",
        "Clean up only an exact disposable artifact whose operation settled",
        "Keep desktop, phone, Voice and browser observations attached to their actual clients.",
    ],
)
def test_oa_check_preserves_critical_evidence_and_effect_boundaries(note, obligation):
    assert obligation in note["content"]


def test_oa_check_requires_a_fresh_live_claude_code_canary(note):
    section = note["content"].split("## Required live retained Dot to Claude Code check\n\n")[1]
    section = section.split("\n\n## ", 1)[0]
    for required in (
        "a separate fresh, single-turn, no-write canary",
        "Personal WSL Claude Code (`P-L-Claude`)",
        "trusted registered checkout for the exact Project, repository and route",
        "POST /console/execution-preview",
        "code_use: read",
        "route_check",
        "If a ready matching preview is unavailable, report Unverified and leave the "
        "canary undispatched.",
        "`oa_launch_managed_local` with the fixed `kind: route-check`",
        "only when the fixed interface accepts those controls. Otherwise use the route default.",
        "`oa_launch_status` with `managed=true` under the original operation ID",
        "`oa_result_read` for that outcome",
        "a succeeded original outcome with its checked checkout and a completed native turn",
        "blocked or unverified and holds the overall pass",
        "Dispatch once on the bound route",
        "Reconcile uncertainty only under the original operation identity",
    ):
        assert required in section
    assert section.index("POST /console/execution-preview") < section.index(
        "Invoke `oa_launch_managed_local`"
    )


def test_oa_check_covers_named_tools_without_equating_opencloud_with_openclaw(note):
    content = note["content"]
    assert all(name in content for name in ("Telegram.", "Todoist.", "OpenClaw.", "Gmail"))
    assert "If the request names OpenCloud, resolve it against the actual registry" in content
    assert "report an unresolved identity" in content
    assert "smallest adequate available model and effort" in content
    assert "fresh live, cached, historical, installed, fixture, or actual use" in content
    assert "Passed, Failed, Blocked, or Unverified" in content
    assert "Keep observed delivery, actual use, and human acceptance distinct." in content


TRIGGERS = {":oa-stability-check", ":dot-stability"}
CANONICAL = "templates/oa_stability_check.json"
ALIAS = "templates/dot_stability.json"


def test_stability_alias_publishes_the_same_expansion(tmp_path, monkeypatch, note):
    alias = json.loads((ROOT / ALIAS).read_text(encoding="utf-8"))
    assert alias["trigger"] == ":dot-stability"
    assert alias["capability_id"] != (note.get("capability_id") or "oa_stability_check")
    assert validate_template(Template.from_dict(alias)) == []
    assert Template.from_dict(alias).render({}) == Template.from_dict(note).render({})

    manager = TemplateManager(templates_dir=ROOT / "templates")
    catalog = [
        entry for entry in build_command_catalog(manager, Config()) if entry.trigger in TRIGGERS
    ]
    assert sorted(entry.trigger for entry in catalog) == sorted(TRIGGERS)
    assert all({group.id for group in groups_for(entry)} == {"check-work"} for entry in catalog)
    assert command_cue(catalog[0]) == command_cue(catalog[1])
    help_lines = [line.strip().split() for line in render_quick_help().splitlines()]
    for trigger in TRIGGERS:
        assert prompt_note_triggers().count(trigger) == 1
        assert sum(words[:1] == [trigger] for words in help_lines) == 1
        assert render_docs_note_list().count(f"`{trigger}`") == 1

    template_dir = tmp_path / "templates"
    template_dir.mkdir()
    for relative in (CANONICAL, ALIAS):
        shutil.copyfile(ROOT / relative, template_dir / Path(relative).name)
    publish_manager = TemplateManager(templates_dir=template_dir)
    monkeypatch.setattr(espanso, "get_match_dir", lambda: tmp_path)
    monkeypatch.setattr(espanso, "get_template_manager", lambda: publish_manager)
    assert espanso.sync_to_espanso()
    generated = yaml.safe_load((tmp_path / "espansr.yml").read_text(encoding="utf-8"))
    matches = [match for match in generated["matches"] if match["trigger"] in TRIGGERS]
    assert sorted(match["trigger"] for match in matches) == sorted(TRIGGERS)
    assert matches[0]["replace"] == matches[1]["replace"] == note["content"]


@pytest.mark.parametrize("alias_state", ["missing", "stale"])
def test_discovery_check_detects_alias_drift_without_writing(tmp_path, alias_state):
    for relative in (
        "scripts/sync_discovery.py",
        "templates/espansr_help.json",
        "docs/TEMPLATES.md",
        CANONICAL,
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    alias = tmp_path / ALIAS
    if alias_state == "stale":
        alias.write_text('{"content":"old"}', encoding="utf-8")

    command = [sys.executable, "-B", str(tmp_path / "scripts/sync_discovery.py")]
    result = subprocess.run(
        command + ["--check"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert ALIAS in result.stdout
    if alias_state == "stale":
        assert alias.read_text(encoding="utf-8") == '{"content":"old"}'
    else:
        assert not alias.exists()
    subprocess.run(command + ["--apply"], cwd=ROOT, check=True)
    subprocess.run(command + ["--check"], cwd=ROOT, check=True)
    canonical = json.loads((tmp_path / CANONICAL).read_text(encoding="utf-8"))
    assert json.loads(alias.read_text(encoding="utf-8"))["content"] == canonical["content"]


def test_stability_report_starts_with_two_distinct_claude_checks_and_shared_probes(note):
    content = note["content"]
    standing = content.index("## Standing Claude round trip")
    fixed = content.index("## Required live retained Dot to Claude Code check")
    runtime = content.index("## OA runtime and program checks")
    assert standing < fixed < runtime
    assert '`target: {"always_on":"claude"}`' in content[standing:fixed]
    assert "`oa_native_status`" in content[standing:fixed]
    assert "Wait up to two minutes" in content[standing:fixed]
    assert "Wait up to two minutes" in content[fixed:runtime]
    assert "passive delivery unobserved" in content[standing:fixed]
    assert "`oa_read_probes`" in content[runtime:]
    assert "`deadline_seconds: 18`" in content[runtime:]
    assert "missing grant" in content[fixed:runtime]
    assert "Continue independent checks" in content
    assert "Running this command authorizes the two bounded Claude canaries" in content
    assert "Requires authorization for Claude model use" not in content
    assert "Remote Control reads `unsupported` for the standing session by design" in content


def test_stability_check_preserves_in_flight_canaries_and_records_its_basis(note):
    content = note["content"]
    assert "Record the trigger, as-of time, and installed revision" in content
    assert "If either trigger is used again during this invocation" in content
    assert (
        "read the original receipts for both canaries before considering any next action" in content
    )
    assert "Keep the original operation ID" in content


def test_passive_checks_do_not_dispatch_canaries_or_claim_a_full_pass(note):
    content = note["content"]
    modes = content.split("## When to run each check\n\n", 1)[1].split("\n\n## ", 1)[0]
    for requirement in (
        "manual full check",
        "existing logon, install and scheduled owners",
        "no model turns",
        "last verified boot",
        "only a new boot",
        "original receipt",
        "full pass",
    ):
        assert requirement in modes


def test_stability_check_requires_recovery_evidence_from_each_owner(note):
    content = note["content"]
    broker = next(line for line in content.splitlines() if line.startswith("| Broker access |"))
    for requirement in (
        "retained Dot",
        "Personal Codex",
        "interactive Personal Claude Code",
        "oa_read_credential_metadata",
        "interactive_unlock_used",
        "client consent",
        "two fresh",
    ):
        assert requirement in broker
    for requirement in (
        "qualified generation digest",
        "cold reader",
        "current systemd invocation",
        "scoped source equivalence",
        "first failing boundary",
        "last successful recovery",
        "original occurrence",
        "downstream effect",
    ):
        assert requirement in content


def test_restart_evidence_precedes_wsl_and_preserves_a_paused_runner(note):
    content = note["content"]
    for requirement in (
        "`LastBootUpTime`",
        "registered logon trigger and offline recovery receipt",
        "`wsl.exe --list --running` before opening Ubuntu or its share",
        "Do not start an offline guest",
        "first eligible sign-in",
        "Recheck process identities and restart counts at the end",
        "Preserve its Stop, pending changes, and original operation",
    ):
        assert requirement in content
    assert content.index("**Windows-first restart evidence.**") < content.index(
        "## Start with current evidence"
    )


def test_capacity_keeps_configuration_measurements_and_load_evidence_separate(note):
    content = note["content"]
    for requirement in (
        "two timestamped pairs of Windows and already-running guest samples",
        "configured WSL cap from usable guest memory",
        "last verified, comparable baseline",
        "Windows available memory and commit",
        "paging activity, WSL VM working set, guest memory pressure and OOM evidence",
        "Windows volume holding its VHDX",
        "ordinary build load Unverified",
    ):
        assert requirement in content


def test_schedules_reconcile_original_occurrences_and_verify_destination_effects(note):
    content = note["content"]
    for requirement in (
        "last verified downstream effect and the first occurrence actually due after restart",
        "occurrence ID, deadline and retry state",
        "slot inside shutdown",
        "another owner's lock",
        "pending or failed effect",
        "Reconcile the original occurrence by ID before any retry",
        "backup's remote ref and manifest",
        "Telemetry's served publication",
    ):
        assert requirement in content


def test_conflicting_owner_and_client_evidence_stays_separate(note):
    content = note["content"]
    for requirement in (
        "separate verdicts for a live retained Dot reply, tunnel readiness",
        "loaded-source receipt, and the exact client's tool-list receipt",
        "exact installed OA revision to its own portable gate receipt",
        "registered Espansr publisher, cold reader, Console and retained Dot",
        "Keep an open owner conflict visible even when current artifact bytes match",
        "the exact evidence that owner needs to clear the failure",
        "Return one Markdown table",
    ):
        assert requirement in content


@pytest.mark.parametrize("trigger", sorted(TRIGGERS))
def test_stability_expansion_keeps_work_contact_and_delivery_independent(trigger, note):
    """Load each shortcut afresh, including its actual text-only Espanso match."""
    manager = TemplateManager(templates_dir=ROOT / "templates")
    (template,) = (t for t in manager.iter_with_triggers() if t.trigger == trigger)
    (match,) = yaml.safe_load(espanso.render_matches([template]))["matches"]
    assert match == {"trigger": trigger, "replace": note["content"]}
    prompt = match["replace"]
    modes = prompt.split("## When to run each check\n\n")[1].split("\n\n## ", 1)[0]
    assert "refuse any request to start a turn" in modes
    assert "zero submissions" in modes
    assert "one operation ID per canary" in prompt
    assert "never send a replacement" in prompt

    rows = {
        cells[1].strip(): cells[2].strip()
        for line in prompt.splitlines()
        if line.startswith("| ") and len(cells := line.split("|")) == 4
    }
    for row, required in (
        (
            "Nightly work and health",
            (
                "oa_nightly_work",
                "mode: status",
                "work date",
                "time zone",
                "last and next expected",
                "missed contact",
                "missed start",
                "skip expires",
                "off until",
                "durable Stop",
            ),
        ),
        (
            "Nightly result",
            (
                "latest actual round",
                "latest authorized occurrence",
                "loaded bridge",
                "held, unknown and unstarted",
                "requested, resolved and observed",
            ),
        ),
        (
            "Client tools",
            ("schema", "version", "unsupported", "stale grant", "unavailable client"),
        ),
        (
            "Context and corrections",
            ("freshness", "exact expansion", "correction", "recipient", "source revision"),
        ),
        (
            "Pressure and recovery",
            ("scheduling", "memory", "cost", "restore", "first post-restart effect"),
        ),
    ):
        for fact in required:
            assert fact in rows[row], (row, fact)


def test_stability_report_distinguishes_missing_proof_from_a_confirmed_failure(note):
    prompt = note["content"]
    for case in (
        "A confirmed missed contact is Failed",
        "An intentional skip can pass",
        "A stale grant blocks the affected call",
        "An unavailable client is Blocked",
        "A confirmed failed restore is Failed",
        "Missing proof stays Unverified",
    ):
        assert case in prompt


@pytest.mark.parametrize("file", ["oa_stability_check.json", "dot_stability.json"])
def test_stability_separates_optional_failures_and_model_probes(file):
    text = json.loads((ROOT / "templates" / file).read_text(encoding="utf-8"))["content"]
    probes = next(line for line in text.splitlines() if "oa_read_probes" in line)
    assert "freshness: cached" in probes
    assert "connection:judge" in probes
    assert "separate authorization" in probes
    assert "Manual only" in probes
    assert probes.index("Manual only") < probes.index("freshness: due")
    assert "Use `force` once for missing" not in probes
    for requirement in (
        "zero submissions",
        "IgnoreNew",
        "current boot and invocation",
        "at least 15 minutes apart",
        "optional Telegram row",
        "cannot lower the OA verdict",
        "report day and digest",
        "original occurrence",
        "Do not replay",
        "current work blocked by a Stop",
    ):
        assert requirement in text
