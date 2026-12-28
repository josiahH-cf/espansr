"""Single source of truth for the espansr command-discovery surfaces.

Both static discovery surfaces are rendered from the data in this module:

- the ``:espansr`` quick-help text (published as ``templates/espansr_help.json``)
- the bundled prompt-note list in ``docs/TEMPLATES.md``

Because both surfaces are generated from :data:`PROMPT_SECTIONS`, they cannot
drift from each other. ``tests/test_discovery_sync.py`` additionally asserts
that every bundled template trigger appears here, so adding a note surfaces it
everywhere automatically. Regenerate the files with ``scripts/sync_discovery.py``.

The live ``:coms`` popup is already generated from the templates at runtime
(see :mod:`espansr.core.command_catalog`); this module keeps the two *static*
surfaces in lockstep with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

# Em dash used to separate a trigger/command from its one-line blurb.
DASH = "\u2014"

# Triggers that espansr generates itself; they are not prompt notes and are
# excluded from the docs prompt-note list.
SYSTEM_TRIGGERS: Tuple[str, ...] = (":aopen", ":coms", ":espansr", ":sync")

# (label, blurb) row shown in the quick help.
Entry = Tuple[str, str]


@dataclass(frozen=True)
class HelpSection:
    """A titled group of prompt-note rows in the quick help."""

    title: str
    width: int
    entries: Tuple[Entry, ...]


def _render_rows(title: str, rows: List[Entry], width: int) -> str:
    """Render a titled block of ``label - blurb`` rows with aligned dashes."""
    out = [f"{title}:"]
    for label, blurb in rows:
        out.append(f"  {label.ljust(width)} {DASH} {blurb}")
    return "\n".join(out)


# ── Static scaffolding (not prompt notes) ────────────────────────────────────

# Every user-facing CLI subcommand. ``record-install`` is installer-only and is
# deliberately left out; ``tests/test_discovery_sync.py`` checks the rest.
_CLI: List[Entry] = [
    ("publish", "publish local templates to Espanso"),
    ("pull", "pull remote templates and refresh Espanso"),
    ("push", "push local templates to the remote"),
    ("sync", "pull official starter updates into local Espanso"),
    ("starters", "reconcile bundled starter templates"),
    ("retire", "back up and delete a template"),
    ("remote", "manage the template Git remote"),
    ("list", "show templates with triggers"),
    ("catalog", "inspect capability definitions and publication drift"),
    ("status", "show config paths"),
    ("setup", "run post-install setup"),
    ("doctor", "run diagnostic health checks"),
    ("validate", "check for errors"),
    ("import", "import templates"),
    ("gui", "launch editor"),
    ("refresh", "reinstall espansr in place"),
    ("workflows", "inspect optional workflow manifests"),
    ("packet", "inspect saved handoff packets"),
    ("check-output", "validate a model output against a note's output contract"),
    ("completions", "print a shell completion script"),
    ("wsl-install-espanso", "WSL helper: install and start Espanso on Windows"),
    ("configure-remote-desktop", "tune Espanso for RustDesk/RDP; --revert restores"),
]

_LIFECYCLE = "\n".join(
    [
        "Template lifecycle:",
        "  Create:   espansr gui or espansr import file.json",
        "  Check:    espansr validate",
        "  Publish:  espansr publish",
        "  Retire:   espansr retire TARGET",
        "  Starters: espansr starters --apply",
    ]
)

# One row per generated system trigger (see :data:`SYSTEM_TRIGGERS`).
_DISCOVERY: List[Entry] = [
    (":aopen", "open the full espansr editor"),
    (":coms", "open the live command popup"),
    (":espansr", "expand this static quick reference"),
    (":sync", "pull official starter updates"),
]

_FOOTER = "\n".join(
    [
        "Config: Linux/WSL ~/.config/espansr/",
        "        Windows   %APPDATA%\\espansr\\",
        "        macOS     ~/Library/Application Support/espansr/",
        "        (espansr status prints the active path)",
        "Publish: espansr publish",
        "Remote:  espansr pull / espansr push",
    ]
)


def _label_width(rows: List[Entry]) -> int:
    """Column width that keeps the dashes of *rows* aligned."""
    return max(len(label) for label, _ in rows)


# ── Prompt notes: the single source both static surfaces render from ─────────

PROMPT_SECTIONS: Tuple[HelpSection, ...] = (
    HelpSection(
        "Agent feature prompts",
        22,
        (
            (":project-init-llm", "initialize AGENTS.md-centered repo instructions"),
            (
                ":feature",
                "clarify feature intent into a ready native spec or implementation handoff",
            ),
            (
                ":clarify-features",
                "dense clarification loop to finalized project-native feature specs",
            ),
            (":cb-transcript-feature", "transcript to implementation-ready feature specs"),
        ),
    ),
    HelpSection(
        "Project and maintenance prompts",
        19,
        (
            (":goal", "interpret, gap-check, and refine context into a measurable goal"),
            (
                ":clarity",
                "compare current truth with the verifiable end state and name the next result",
            ),
            (
                ":troubleshoot",
                "debug with context checks, research, planning, fixing, and verification",
            ),
            (":failure-replay", "replay a frozen operational failure with mocked effects"),
            (
                ":fix-this",
                "fix the in-context issue at its root and update the affected downstream material",
            ),
            (
                ":bring-back-feature",
                "restore a feature recent changes broke as a stable forward fix with a guard",
            ),
            (
                ":dense-plan",
                "write a dense, falsified, reviewed plan to follow or hand to an agent",
            ),
            (
                ":one-shot",
                "plan, build, verify, review, document, and deliver a request in one pass",
            ),
            (
                ":agent-orchestrator",
                "index specs, coordinate parallel workers, and batch verified releases",
            ),
            (":continue", "resume work in flight and keep going to done or a real gate"),
            (":unblock", "clarify blockers in the console and finish authorized remaining work"),
            (":verify", "verify, repair, and align affected docs"),
            (
                ":simplest-thing",
                "make the smallest viable change and check the real result",
            ),
            (
                ":oa-stability-check",
                "verify the Dot reply from Claude and OA's runtime and tool owners",
            ),
            (":dot-stability", "open the OA Stability Check"),
            (
                ":core-behaviors",
                "confirm core behaviors in one question round, then stabilize and verify them",
            ),
            (
                ":adversary-review",
                "review completed work against its spec and lead with the verdict",
            ),
            (":litmus", "draft a fresh-model verification brief and binary human-outcome checks"),
            (
                ":canary-runner",
                "exercise developed work with synthetic data, then remove the canary data",
            ),
            (
                ":feedback",
                "apply current-cycle feedback to the existing project and verify the changes",
            ),
            (":docs-qa", "docs-only alignment fallback"),
            (
                ":work-merge",
                "sanitize, verify, then merge and push only when the repo state is safe",
            ),
            (
                ":repo-reconcile",
                "integrate relevant work, align main, and prune confirmed obsolete owned work",
            ),
            (":alfred-code-sync", "sync Alfred, check readiness, and recommend next steps"),
            (
                ":prune",
                "audit what to update, simplify, or delete across code, process, and governance",
            ),
            (
                ":dedupe",
                "find duplicated or conflicting code, tests, and rules; clarify, then reconcile",
            ),
            (
                ":test-speed",
                "measure and cut test and CI time without weakening correctness evidence",
            ),
            (
                ":friction",
                "measure test, install, and instruction upkeep, then fix only proven friction",
            ),
            (
                ":journey",
                "walk one real user journey with a real sample and fix the demonstrated gap",
            ),
            (
                ":user-journey",
                "walk requirements, document the backend, and author final-state specs",
            ),
        ),
    ),
    HelpSection(
        "Personal program prompts",
        24,
        (
            (
                ":dot-check-in",
                "check active work, act on feedback or close the day in one chat",
            ),
            (
                ":dot-morning",
                "check overnight results and resume a Project, or ask for a day rundown",
            ),
            (
                ":dot-night",
                "prepare tomorrow, review overnight work and save the morning handoff",
            ),
            (
                ":finance-review",
                "review household finances, clarify decisions, and deliver a financial PDF",
            ),
            (
                ":project-personal-growth",
                "guide Personal Growth sessions and keep the program records true",
            ),
            (
                ":project-systems",
                "coordinate and watch the Master Systems Process from its owning files",
            ),
            (
                ":project-decision-helper",
                "reason through a decision aligned to your values while you keep the choice",
            ),
        ),
    ),
    HelpSection(
        "Git helpers",
        15,
        (
            (":git-yolo-sh", "Bash yolo commit, update main when needed, and push safely"),
            (":git-rebase-sh", "Bash safe main update or branch rebase with stash restore"),
            (":git-branch-sh", "Bash branch from updated main or the current branch"),
            (":git-yolo-ps", "PowerShell yolo commit, update main when needed, and push safely"),
            (":git-rebase-ps", "PowerShell safe main update or branch rebase with stash restore"),
            (
                ":git-branch-ps",
                "PowerShell branch from updated main or the current branch",
            ),
        ),
    ),
    HelpSection(
        "Explanation, research, and analysis prompts",
        17,
        (
            (":q&a", "start evidence-bound Q&A on the current context"),
            (":explain", "explain context in one page or walk through a spec pack in practice"),
            (":show-me", "format existing material without adding or removing substance"),
            (":dictation-to-pdf", "turn rough dictation into a polished, checked PDF"),
            (
                ":annotate",
                "present any material for component-by-component annotation and revision",
            ),
            (
                ":tldr",
                "one simple summary per relevant item, with decisions and expansion by number",
            ),
            (":riff", "explore an idea in context and test the simplest thing that could work"),
            (":visual", "build workflow diagrams or visual explanations"),
            (":sample", "show a concrete final-state projection of what would be made"),
            (
                ":reality-max",
                "what the thing would create if built to spec, with a format and examples that fit",
            ),
            (
                ":reality-min",
                "summarize what happened, what is true, or what would happen",
            ),
            (":gaps", "critical review modes for gaps and principles"),
            (":falsify", "pressure-test one claim with a skeptical debate partner"),
            (":meta", "context-safe meta-prompt generator"),
            (
                ":right-tool",
                "pick the right existing skill, prompt, or tool from evidence, with a ready prompt",
            ),
            (
                ":stabilize",
                "trace one architecture mismatch and hand off the smallest owner-based fix",
            ),
            (":context", "condense drifted prompt context"),
            (
                ":template-builder",
                "carry one command template to a full draft, justified reuse, or delivery",
            ),
            (
                ":reverse-engineer",
                "work back from a good result and improve the prompt or skill that produced it",
            ),
            (":sanitize", "assess sensitive/internal traces and recommend sanitization"),
            (":research", "research a topic with strong evidence handling and synthesis"),
            (":shopping", "compare products that fit and verify local orderability"),
            (":article-dive", "deeply research selected article tabs in one GPT session"),
            (":audit", "assess evidence and clarify findings in the console; export on request"),
            (
                ":html-help-doc",
                "build a navigable HTML reference or an interactive runbook with copy-back",
            ),
            (
                ":playbook",
                "source-grounded, emoji-guided playbook with plain-language, copyable steps",
            ),
            (
                ":ui-ux-audit",
                "audit, apply, and verify front-end improvements; report in the console",
            ),
            (":cb-agenda", "turn project context into an email-ready meeting agenda"),
            (":cb-sync", "prepare the sync agenda and invite or reconcile a completed meeting"),
        ),
    ),
    HelpSection(
        "Source and capture prompts",
        16,
        (
            (":telegram", "run the directive from an accessible source or location"),
            (":meeting-actions", "summarize a Pocket meeting and identify your supported actions"),
        ),
    ),
    HelpSection(
        "Utility prompts",
        9,
        (
            (":rec", "accept the current recommendation and continue; optional context"),
            (":acc", "accept all current recommendations and continue; optional context"),
            (":tddh", "think deeply, verify facts, and never make things up"),
            (":listen", "convert research to listenable article"),
            (":revise", "clean up messaging while preserving meaning and direction"),
            (":cliche", "remove AI clichés and restore natural prose"),
        ),
    ),
    HelpSection(
        "Article prompts",
        22,
        (
            (
                ":article-flow-revision",
                "contextualize an article, ask for thoughts, then return "
                "a review ZIP and ingestion prompt",
            ),
        ),
    ),
    HelpSection(
        "Media prompts",
        16,
        (
            (
                ":image-generator",
                "create or edit an image from short inputs with visual style direction",
            ),
        ),
    ),
    HelpSection(
        "File helpers",
        15,
        (
            (
                ":pocket-extract",
                "PowerShell: unpack note archives and collect renamed transcription files",
            ),
        ),
    ),
    HelpSection(
        "Security helpers",
        14,
        (
            (":tenable-scans", "PowerShell: unpack and normalize Tenable .nessus scan archives"),
            (":pmi-auth", "WSL: authenticate GitHub, Google CLI/ADC, and the PMI Admin app"),
        ),
    ),
)


def render_quick_help() -> str:
    """Render the full ``:espansr`` quick-help text."""
    blocks = [
        _render_rows("espansr CLI commands", _CLI, _label_width(_CLI)),
        _LIFECYCLE,
        _render_rows("Discovery", _DISCOVERY, _label_width(_DISCOVERY)),
    ]
    for section in PROMPT_SECTIONS:
        blocks.append(_render_rows(section.title, list(section.entries), section.width))
    blocks.append(_FOOTER)
    return "\n\n".join(blocks) + "\n\n"


def render_docs_note_list() -> str:
    """Render the grouped prompt-note list embedded in ``docs/TEMPLATES.md``."""
    lines = []
    for section in PROMPT_SECTIONS:
        triggers = ", ".join(f"`{trigger}`" for trigger, _ in section.entries)
        lines.append(f"- {section.title}: {triggers}")
    return "\n".join(lines)


def prompt_note_triggers() -> List[str]:
    """Return every prompt-note trigger listed in the discovery surfaces."""
    return [trigger for section in PROMPT_SECTIONS for trigger, _ in section.entries]
