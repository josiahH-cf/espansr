"""Curated, overlapping browse groups for the live command reference.

Membership uses capability IDs, including the documented file-stem fallback,
never trigger spellings. Workflow IDs refer to the existing manifest catalog;
relationships and combination guidance remain owned by those manifests.
Unknown commands are always reachable in the custom group and full catalog.
"""

from dataclasses import dataclass

from espansr.core.command_catalog import CommandCatalogEntry


@dataclass(frozen=True)
class CommandGroup:
    id: str
    title: str
    description: str
    capabilities: tuple[str, ...] = ()
    workflows: tuple[str, ...] = ()


COMMAND_GROUPS = (
    CommandGroup(
        "keep-moving",
        "Keep work moving",
        "Do a request end to end, coordinate workers, resume unfinished work, resolve blockers, "
        "apply feedback, answer recommendations, or deliver verified work.",
        (
            "one_shot",
            "work_merge",
            "simplest-thing",
            "agent-orchestration",
            "continue",
            "unblock",
            "context-reset",
            "feedback-apply",
            "fix_this",
            "troubleshooting",
            "feature-restoration",
            "use_recommendation",
            "accept_all_recommendations",
            "telegram",
        ),
        ("session-continuity",),
    ),
    CommandGroup(
        "carry-context",
        "Carry context & hand off",
        "Preserve what matters and prepare another session or model to do the next work.",
        (
            "context-reset",
            "meta",
            "human-litmus",
            "feature-handoff",
            "feature-clarification",
            "dense-plan",
        ),
        ("fresh-model-verification",),
    ),
    CommandGroup(
        "clarify-specs",
        "Clarify ideas & specs",
        "Turn rough thoughts or meeting notes into clear goals and ready feature specifications.",
        (
            "goal-refinement",
            "dense-plan",
            "project-clarity",
            "feature-clarification",
            "feature-handoff",
            "spec-discovery",
            "user-journey-specs",
            "final-state-sample",
            "gap-review",
            "idea-riff",
            "use_recommendation",
            "accept_all_recommendations",
        ),
        ("feature-delivery-cycle",),
    ),
    CommandGroup(
        "research-challenge",
        "Research & challenge",
        "Gather evidence, ask grounded questions, challenge assumptions, or assess what exists.",
        (
            "research-report",
            "shopping",
            "article-dive",
            "skeptical-debate",
            "q_and_a",
            "tool-selection",
            "architecture-stabilization",
            "gap-review",
            "audit-packet",
            "deletion-simplification-audit",
            "dedupe-reconciliation",
            "tddh_defaults",
        ),
        ("evidence-research-cycle",),
    ),
    CommandGroup(
        "check-work",
        "Check & improve work",
        "Draft outcome checks, review work, walk real journeys, verify repairs, or cut test and "
        "upkeep friction.",
        (
            "human-litmus",
            "test-speed-optimization",
            "maintenance-friction",
            "dedupe-reconciliation",
            "core-behavior-stabilization",
            "verification",
            "failure_replay",
            "oa_stability_check",
            "dot_stability",
            "adversarial-review",
            "canary_runner",
            "observed-journey",
            "user-journey-specs",
            "experience-audit",
            "docs_qa",
            "feedback-apply",
            "audit-packet",
            "sanitize",
            "repository-reconciliation",
            "alfred_code_sync",
        ),
        ("fresh-model-verification", "feature-delivery-cycle"),
    ),
    CommandGroup(
        "explain-communicate",
        "Explain & communicate",
        "Understand the real situation and turn it into clear explanations, visuals, or messages.",
        (
            "explain_context_comprehensively",
            "show_me",
            "dictation_to_pdf",
            "annotation-review",
            "item-summary",
            "reality-max",
            "reality-min",
            "visual-workflow",
            "final-state-sample",
            "playbook",
            "html-help-doc",
            "speechify",
            "revise",
            "cliche",
            "article-flow-revision",
            "cb_agenda",
            "cb_sync",
            "meeting_actions",
        ),
        ("evidence-research-cycle",),
    ),
    CommandGroup(
        "create-assets",
        "Create images & prompts",
        "Create an image, project instructions, or a reusable prompt. Improve a prompt "
        "from a good result.",
        ("image_generator", "template_builder", "reverse_engineer", "meta", "project_init_llm"),
    ),
    CommandGroup(
        "personal-programs",
        "Personal programs",
        "Review finances, make personal decisions, work on growth, coordinate your systems, "
        "or run morning and night routines.",
        (
            "finance_review",
            "project_personal_growth",
            "project_systems",
            "project_decision_helper",
            "dot-check-in-review",
            "dot-morning-review",
            "dot-night-review",
        ),
    ),
    CommandGroup(
        "tools-setup",
        "Git, setup & files",
        "Manage branches and delivery, initialize project instructions, or use local file helpers.",
        (
            "git_branch_ps",
            "git_branch_sh",
            "git_rebase_ps",
            "git_rebase_sh",
            "git_yolo_ps",
            "git_yolo_sh",
            "work_merge",
            "repository-reconciliation",
            "alfred_code_sync",
            "project_init_llm",
            "tenable_scans",
            "pmi_auth",
            "pocket_extract",
            "espansr_help",
            "espansr-launcher",
            "espansr-commands",
            "espansr-sync",
        ),
    ),
)

CUSTOM_GROUP = CommandGroup(
    "custom",
    "Custom / ungrouped",
    "Your other commands. Select one to see its description and prompt.",
)


# Role and recognition cue. These describe the bundled job; full, live template
# descriptions and use/avoid guidance remain visible in the selected detail.
_OA_STABILITY_CUE = (
    "Check OA stability",
    "Verify the Dot reply from Claude and check OA runtime, automation, and tools.",
)
_CUES = {
    "dictation_to_pdf": (
        "Create a PDF",
        "You have rough notes or references and need a finished PDF for a specific reader.",
    ),
    "article-dive": (
        "Explore articles",
        "Investigate selected articles in depth with sources in one research session.",
    ),
    "shopping": (
        "Choose a product",
        "You want the exact fit and an offer you can order for your destination and deadline.",
    ),
    "oa_stability_check": _OA_STABILITY_CUE,
    "dot_stability": _OA_STABILITY_CUE,
    "annotation-review": (
        "Annotate anything",
        "You want the actual material clearly numbered so you can annotate, revise and discuss it.",
    ),
    "item-summary": (
        "Summarize each item",
        "You want one short line per relevant item, including outcomes, questions and decisions.",
    ),
    "repository-reconciliation": (
        "Reconcile repository",
        "Integrate relevant work, align main and prune confirmed obsolete owned work.",
    ),
    "alfred_code_sync": (
        "Sync Alfred",
        "You want to check Alfred's code and tools before choosing your next task.",
    ),
    "dot-check-in-review": (
        "Check in with Dot",
        "Ask what's running, turn feedback into a plan or fix, or prepare tomorrow.",
    ),
    "dot-morning-review": (
        "Resume AI agents",
        "Check overnight results and resume at the last confirmed Project and task.",
    ),
    "dot-night-review": (
        "Prepare tomorrow",
        "Review the overnight queue, reschedule flexible tasks and prepare tomorrow.",
    ),
    "skeptical-debate": (
        "Stress-test a claim",
        "Debate one idea, decision, argument, plan, or research claim and see what holds up.",
    ),
    "idea-riff": (
        "Riff an idea",
        "Challenge assumptions and compare and test the simplest useful option in context.",
    ),
    "final-state-sample": (
        "Preview final state",
        "You want a concrete sample of what would be made if the idea were built.",
    ),
    "user-journey-specs": (
        "Journey to specs",
        "Walk a near-finished project, document its backend, and specify the final state.",
    ),
    "one_shot": (
        "One shot",
        "You want a request planned, built, verified, reviewed, and delivered without questions.",
    ),
    "dense-plan": (
        "Write a dense plan",
        "You want a plan reviewed for gaps before you follow it or hand it to an agent.",
    ),
    "simplest-thing": (
        "Make the smallest viable change",
        "Do the authorized work and check the real result, revising if it misses the goal.",
    ),
    "agent-orchestration": (
        "Coordinate workers",
        "Index the work, keep ready workers moving, and integrate at verified checkpoints.",
    ),
    "continue": (
        "Resume work",
        "Work is unfinished and you want the next supported action carried through.",
    ),
    "unblock": (
        "Resolve blockers",
        "A run left questions, omissions, approval claims, or other loose ends.",
    ),
    "context-reset": (
        "Carry context",
        "The conversation has grown or drifted and you need the relevant state for later.",
    ),
    "human-litmus": (
        "Draft checks",
        "A fresh model should verify and repair in scope. Add `verify only` to skip repairs.",
    ),
    "verification": (
        "Verify & repair",
        "You want completed work checked against reality and clear problems repaired.",
    ),
    "adversarial-review": (
        "Review only",
        "You want an independent verdict on whether delivered work satisfies its spec.",
    ),
    "audit-packet": (
        "Assess & clarify",
        "You need evidence assessed and findings resolved through console clarification.",
    ),
    "deletion-simplification-audit": (
        "Review only",
        "You want recommendations on what to simplify, update, or remove.",
    ),
    "test-speed-optimization": (
        "Speed up tests",
        "Tests or CI take too long and you want measured, correctness-preserving speedups.",
    ),
    "maintenance-friction": (
        "Reduce friction",
        "Tests, installs, or instructions cost too much upkeep and you want only measured fixes.",
    ),
    "observed-journey": (
        "Walk a journey",
        "You want one real sample walked end to end and only the demonstrated gap fixed.",
    ),
    "experience-audit": (
        "Improve interface",
        "You want the interface assessed, improved, and verified.",
    ),
    "canary_runner": (
        "Exercise behavior",
        "You want a real canary run using synthetic data and cleanup afterward.",
    ),
    "docs_qa": ("Align docs", "Documentation needs alignment without a full verification pass."),
    "feedback-apply": (
        "Apply feedback",
        "You have feedback to apply to the current project and verify.",
    ),
    "fix_this": (
        "Repair issue",
        "The issue is already in context and you want its root cause fixed.",
    ),
    "troubleshooting": (
        "Diagnose & repair",
        "A failure needs investigation, fixing, and verification.",
    ),
    "failure_replay": (
        "Replay a failure",
        "Frozen local evidence can show why a decision failed and test a correction with mocks.",
    ),
    "feature-restoration": (
        "Restore feature",
        "Something that used to work broke in recent changes and you want it back safely.",
    ),
    "core-behavior-stabilization": (
        "Protect core",
        "You want the core behaviors confirmed once, then made reliable and verified.",
    ),
    "dedupe-reconciliation": (
        "Reconcile drift",
        "The project evolved and its code, tests, or rules now duplicate or contradict each other.",
    ),
    "goal-refinement": (
        "Clarify goal",
        "Your intention needs to become a bounded, measurable goal.",
    ),
    "tool-selection": (
        "Pick the right tool",
        "You have a result in mind and want the best existing skill, prompt, or tool chosen.",
    ),
    "architecture-stabilization": (
        "Stabilize architecture",
        "Logic is duplicated or bypasses its owner and you want one bounded fix handed off.",
    ),
    "project-clarity": (
        "See where it stands",
        "You want current truth against the end state and the next smallest useful result.",
    ),
    "feature-clarification": (
        "Write specs",
        "A batch of rough ideas needs dense clarification and finalized project specs.",
    ),
    "feature-handoff": (
        "Write spec",
        "A feature idea needs a grounded specification or implementation handoff.",
    ),
    "spec-discovery": (
        "Write specs",
        "Meeting notes or a transcript need to become ready feature specifications.",
    ),
    "meta": (
        "Draft prompt",
        "You need a scoped, context-safe prompt to give another model or session.",
    ),
    "research-report": (
        "Gather evidence",
        "You need researched evidence, synthesis, and clear uncertainty.",
    ),
    "q_and_a": (
        "Ask questions",
        "You want answers grounded in the project or material already available.",
    ),
    "gap-review": (
        "Challenge thinking",
        "You want gaps, weak assumptions, or first principles examined.",
    ),
    "tddh_defaults": (
        "Reliability cue",
        "You want to reinforce careful reasoning, fact checking, and honest uncertainty.",
    ),
    "use_recommendation": (
        "Answer one item",
        "Accept the current recommendation and continue, with optional added context.",
    ),
    "accept_all_recommendations": (
        "Answer a batch",
        "Accept all current recommendations and continue, with optional added context.",
    ),
    "sanitize": (
        "Review sharing",
        "Material needs assessment against its actual sharing boundary and sensitivity.",
    ),
    "explain_context_comprehensively": (
        "Explain",
        "You need a faithful one-page explanation of the context or source.",
    ),
    "show_me": (
        "Make clear",
        "The material needs a fuller, audience-aware explanation with useful examples or visuals.",
    ),
    "reality-max": (
        "Explain reality",
        "You need a detailed account of what exists or would actually happen.",
    ),
    "reality-min": (
        "Summarize reality",
        "You want a short account of what happened, what is true, or what would happen.",
    ),
    "visual-workflow": (
        "Diagram",
        "A diagram or visual explanation would make the relationships clearer.",
    ),
    "playbook": (
        "Write steps",
        "You need source-grounded instructions with plain, copyable steps.",
    ),
    "html-help-doc": (
        "Create HTML guide",
        "Turn findings into a navigable reference or a procedure into a tracked runbook.",
    ),
    "speechify": (
        "Prepare audio",
        "Research needs to become a complete, listenable text-to-speech article.",
    ),
    "revise": (
        "Refine wording",
        "Text needs clearer wording while preserving its meaning and tone.",
    ),
    "cliche": ("Humanize text", "Text contains formulaic AI phrasing and needs a natural voice."),
    "article-flow-revision": (
        "Revise article",
        "A published Productive Prompter article needs revising from your own feedback.",
    ),
    "meeting_actions": (
        "Meeting actions",
        "A Pocket transcript needs a concise meeting summary and your actions for review.",
    ),
    "cb_sync": (
        "Coordinate a sync",
        "Prepare an agenda and invite or reconcile actions from a completed meeting.",
    ),
    "cb_agenda": (
        "Prepare meeting",
        "Project context needs to become an evidence-grounded, email-ready agenda.",
    ),
    "image_generator": (
        "Create image",
        "You want to create or edit an image from a short description.",
    ),
    "template_builder": (
        "Build template",
        "You need a reusable command template that fits the current project.",
    ),
    "reverse_engineer": (
        "Reverse engineer",
        "You iterated to a good result and want its source improved for next time.",
    ),
    "telegram": (
        "Act on source",
        "An accessible source contains a directive you want carried out in context.",
    ),
    "project_personal_growth": (
        "Growth session",
        "Record progress directly and confirm changes to the plan or milestones.",
    ),
    "finance_review": (
        "Review finances",
        "You want a household money review with clarification and a verified financial PDF.",
    ),
    "project_systems": (
        "Coordinate work",
        "You want to advance the Master Systems Process from its owning files.",
    ),
    "project_decision_helper": (
        "Reason about choice",
        "You want to examine a personal decision while keeping ownership of the choice.",
    ),
    "work_merge": ("Deliver work", "Work needs sanitizing, verification, and safe merge and push."),
    "project_init_llm": (
        "Initialize project",
        "A repository needs AGENTS.md-centered instructions for coding agents.",
    ),
    "pocket_extract": (
        "Extract notes",
        "Pocket ZIP exports need their transcriptions collected with PowerShell.",
    ),
    "tenable_scans": (
        "Extract scans",
        "Scan ZIP files need extraction and consistent naming with PowerShell.",
    ),
    "pmi_auth": (
        "Authenticate PMI",
        "You need GitHub, Google CLI/ADC, and the PMI Admin app authenticated in WSL.",
    ),
    "espansr_help": (
        "Quick reference",
        "You want the static command and CLI reference expanded as text.",
    ),
    "espansr-launcher": ("Open editor", "You want to edit, publish, import, or sync templates."),
    "espansr-commands": (
        "Browse commands",
        "You want to remember the commands and useful combinations available.",
    ),
    "espansr-sync": (
        "Update shared starters",
        "You want the latest official starters with your local shortcuts preserved.",
    ),
}

for _shell in ("ps", "sh"):
    for _action, _role, _cue in (
        (
            "branch",
            "Create branch",
            "You need to start a branch using the platform's safe Git helper.",
        ),
        (
            "rebase",
            "Update branch",
            "You need to update or rebase work and preserve local changes.",
        ),
        (
            "yolo",
            "Commit & push",
            "You want to commit and push current work using the safe Git helper.",
        ),
    ):
        _CUES[f"git_{_action}_{_shell}"] = (_role, _cue)


def groups_for(entry: CommandCatalogEntry) -> tuple[CommandGroup, ...]:
    """Return overlapping memberships or the explicit custom fallback."""
    return tuple(g for g in COMMAND_GROUPS if entry.capability_id in g.capabilities) or (
        CUSTOM_GROUP,
    )


def command_cue(entry: CommandCatalogEntry) -> tuple[str, str]:
    """Return a compact role and cue, with live guidance for unknown commands."""
    return _CUES.get(
        entry.capability_id, (entry.category or entry.source, entry.use_when or entry.description)
    )
