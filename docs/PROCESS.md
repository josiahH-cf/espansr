# Capability Graph and Process Layer

espansr's prompt notes are independent **capabilities**: jobs you can invoke
directly with a colon trigger, exactly as before. The optional process layer
adds discovery, relationships, context transport, and output validation around
them — without a required sequence, a current step, a router, or any automatic
execution.

Everything in this layer is optional. If you never touch it, espansr behaves
exactly as it always has.

## Concepts

- **Capability** — an independently invocable job represented by a template or
  system command (e.g. `research-report` → `:research`). Never a numbered step.
- **Artifact type** — what a capability consumes (`accepts`) or produces
  (`produces`): `rough-intent`, `goal-contract`, `research-question`,
  `evidence-report`, `gap-review`, `human-litmus`, `implementation-handoff`,
  `implemented-feature`, `visual-artifact`, `interactive-html`,
  `verification-report`, `feedback-directives`, `context-packet`.
- **Workflow** — an optional directed graph of useful relationships among
  capabilities. It may branch, merge, cycle, and have many entry points. It
  never owns your state, never blocks direct invocation, and never runs
  anything.
- **Handoff packet** — an explicit, user-saved Markdown artifact carrying
  selected context (objective, evidence, decisions, assumptions, unknowns,
  requested outcome) into a fresh model window.
- **Output contract** — optional machine-checkable structure a capability's
  generated output must contain, validated with `espansr check-output`.

## Stable capability identity

Workflow manifests reference capabilities by `capability_id`, never by
trigger, so renaming a trigger never breaks workflow membership. The
derived-ID policy for templates without an explicit `capability_id` is
deterministic:

1. An explicit `capability_id` in the template JSON wins.
2. A template loaded from disk falls back to its file stem
   (`verify.json` → `verify`).
3. An unsaved template falls back to the slug of its name.

Capability IDs must stay unique. `espansr validate` warns about duplicates,
and importing a template whose explicit ID is already owned by another
template conservatively clears the incoming ID.

## Bundled capabilities

These examples show how the bundled prompts identify their work and outputs.
Every prompt can be invoked directly, including those outside this table.

| Capability ID | Trigger | Produces |
|---------------|---------|----------|
| `goal-refinement` | `:goal` | `goal-contract` |
| `research-report` | `:research` | `evidence-report` |
| `gap-review` | `:gaps` | `gap-review` |
| `visual-workflow` | `:visual` | `visual-artifact` |
| `html-help-doc` | `:html-help-doc` | `interactive-html` |
| `audit-packet` | `:audit` | `evidence-report` |
| `experience-audit` | `:ui-ux-audit` | `verification-report` |
| `spec-discovery` | `:cb-transcript-feature` | `implementation-handoff` |
| `feature-clarification` | `:clarify-features` | `implementation-handoff` |
| `human-litmus` | `:litmus` | `human-litmus` |
| `feature-handoff` | `:feature` | `implementation-handoff` |
| `verification` | `:verify` | `verification-report` |
| `adversarial-review` | `:adversary-review` | `feedback-directives` |
| `feedback-apply` | `:feedback` | `verification-report` |
| `troubleshooting` | `:troubleshoot` | `verification-report` |
| `unblock` | `:unblock` | `verification-report` |
| `context-reset` | `:context` | `context-packet` |
| `reality-max` | `:reality-max` | `evidence-report` |
| `reality-min` | `:reality-min` | `evidence-report` |

`:verify` accepts a `verification-report` as well as implemented work and
handoffs, so re-verifying after `:feedback` is a direct edge.

Generic audits, clarification, and unblocking report directly in the console or
chat. They create review files or HTML exports only when requested. `:unblock`
investigates unfinished items, resolves agent-owned blockers, asks as many
material clarification questions as needed, and completes the authorized
remainder once unblocked. Existing authorization carries across replies.

`:feature` uses the project's established specification authoring mechanism by
default. Without one, it returns a standalone implementation meta-prompt. It
clarifies until materially unblocked, then authors the ready handoff without a
ceremonial approval round. Verification requirements fit the actual feature
and the project's rules; authoring does not implement or start execution.
`:ui-ux-audit` still audits and applies supported improvements by default, or
performs an audit only when asked. Its usability baseline guides the actual
reviewed scope rather than requiring a whole-product report for a focused fix.

## Workflow manifests

Bundled topology lives in exactly one place: JSON manifests under
`templates/_meta/workflows/`. Bundled prompts keep `next_triggers` empty and
never route the user to another trigger — at runtime the catalog derives
neighboring capabilities from the manifests and shows them in `:coms`, and
nothing is ever written back into template files.

This example connects two capabilities from the research workflow. Use a
unique ID and filename for any workflow you add to the live store.

```json
{
  "workflow_schema": 1,
  "id": "research-review-example",
  "name": "Research and review",
  "entry_points": ["research-report", "gap-review"],
  "nodes": [
    {"capability": "research-report", "role": "evidence"},
    {"capability": "gap-review", "role": "challenge"}
  ],
  "edges": [
    {
      "source": "research-report",
      "target": "gap-review",
      "label": "Challenge the findings independently.",
      "artifact": "evidence-report"
    }
  ]
}
```

Validation (`espansr workflows validate`) allows multiple entry points,
branches, merges, and cycles — acyclicity is never required. It rejects
duplicate workflow IDs, duplicate node identities, dangling capability
references, edges with missing endpoints, entry points that are not nodes,
unknown schema versions, and any manifest that declares current-step state or
claims to execute actions.

### Bundled workflows

- **`evidence-research-cycle`** — research (`:research`), independent
  challenge (`:gaps`), visualization (`:visual`), interactive HTML
  presentation (`:html-help-doc`), and context transfer (`:context`). Start
  anywhere; a gap review can loop back to research, and a diagram from
  `:visual` can be embedded by `:html-help-doc`
  (`visual-workflow → html-help-doc`).
- **`feature-delivery-cycle`** — goal refinement (`:goal`), research,
  challenge, human litmus (`:litmus`), implementation handoff (`:feature`),
  verification (`:verify`), adversarial review (`:adversary-review`), bounded
  feedback (`:feedback`), and context transfer. Every node is an entry point;
  `:feature` never requires a predecessor. A refined goal can go straight to
  human checks (`goal-refinement → human-litmus`), and a compiled handoff can
  have its checklist audited before the build
  (`feature-handoff → human-litmus`) as well as feed verification and
  adversarial review after a separate implementation run.
- **`fresh-model-verification`** — use `:litmus` to prepare a brief and
  outcome checks for a fresh model. Add a note from `:context` when the
  receiving model needs more project evidence.
- **`session-continuity`** — resume work with `:continue` or resolve blockers
  and carry the work forward with `:unblock`. Use `:context` to bring the
  relevant state into a new conversation when needed.

The live template store's `_meta/workflows/` directory holds bundled and
user manifests. Sync brings in shared workflow definitions. The separate
legacy template remote ignores `_meta/`.

### Diagrams

You can explore each bundled workflow as an interactive diagram in espansr.

- **`:coms` → Processes view** — the graph is drawn on the popup. Click a
  node to see its trigger, what it accepts and produces, its use/avoid
  guidance, and every optional next step with its full label. The buttons
  under the diagram act on the selected node: copy its prompt, put the
  prompt in the scratchpad, or jump to its card in All Commands. Selecting a
  row in the Quick Reference table switches between workflows.
- **`:aopen` → Workflows panel** — the editor gains a "Show Workflows"
  toolbar button (`Ctrl+Shift+W`). Clicking a node selects that template in
  the browser and loads it in the editor; Enter or double-click also focuses
  the editor. The panel's visibility is remembered in `config.json`
  (`ui.show_workflows`).

Diagrams are drawn from the manifests, so they stay in sync with the
topology by construction. Two optional, presentation-only keys shape them:
`x`/`y` on a node (scene coordinates; when every node has them the manifest's
own layout is used, otherwise espansr computes a deterministic layered layout)
and `short` on an edge (the two-or-three-word label drawn on the arrow — the
full `label` still appears in the detail panel and as a tooltip). Loop edges
(A→B and B→A) draw in the accent color, and a node whose edges reach every
other node — like `context-reset` — draws once as a dashed "feeds any node"
source instead of one arrow per target. Keyboard: Tab / Shift+Tab move
between nodes, Enter activates the selection. Nothing in a diagram runs a
prompt; nodes only select.

## Discovery in `:coms`

The popup opens in **Browse** with the complete live catalog and visible,
overlapping groups: Keep work moving; Carry context & hand off; Clarify ideas
& specs; Research & challenge; Check & improve work; Explain & communicate;
Create images & prompts; Personal programs; and Git, setup & files.

Groups use stable capability IDs, so a trigger rename preserves membership.
The provided definitions and recognition cues live in
`espansr/core/command_groups.py`; new bundled commands should receive a useful
membership there. Unknown custom commands appear in **Custom / ungrouped** and
**All Commands**. Only commands in the live catalog are listed. Groups and
their members have stable ordering; a command can appear in several groups.

Compact rows show the trigger, **Choose it when**, and a role such as **Draft
checks**, **Review only**, or **Verify & repair**. Selecting a row shows the
full live description, preview, use/avoid guidance, optional relationships,
and existing actions: copy trigger, copy full prompt, send the prompt to the
scratchpad, open the editor, favorite, or preview a handoff packet.

Group guides use the same workflow manifests as the diagrams. **Resume work
or clear blockers** distinguishes Continue from Unblock and explains when a
Context note helps. **Verify outcomes with a fresh model** distinguishes the
Litmus command from its generated brief and describes optional extra Context.
Links select the current command; they never execute it or concatenate prompts.

Search and the expandable **Filter by artifacts** controls narrow the selected
group. The **Favorites**, **Recent**, and **Recommended** views also intersect
that group. **Search all commands** widens an empty group result while retaining
the query; **Show all commands** clears every filter. **Processes** shows the
optional diagrams in a separate view with command filters disabled. **Ctrl+F**
focuses search; Enter in search selects the first result for inspection; Esc
closes the reference.

Within the active filters, a literal trigger comes first, followed by
case-insensitive matches. This also works for custom triggers. Other results
are ranked by capability metadata, artifact compatibility, workflow proximity,
favorites, and recency. Ranking runs locally without a model or network call.
Identical inputs always produce identical rankings. Selecting a
recommendation or a workflow edge only changes what is displayed or copies
text; it never runs a prompt, shell command, installer, sync, or network
action.

Favorites, recents, window geometry, and **Stay on top** are stored in the local
`config.json` under `discovery`; they survive restart and reinstall and are
never synced as templates or recorded as workflow position. Saving a window
preference preserves other settings changed while the reference was open.
Reopening starts in unfiltered Browse, and scratchpad text is never saved.
**Refresh catalog** reloads live templates and manifests without losing the
current scratchpad, so the window can stay alongside your work.

## Handoff packets

A packet is Markdown with YAML front matter — human-readable, versioned, and
safe to paste into any model window:

```markdown
---
espansr_packet: 1
title: Auth research handoff
artifact_type: evidence-report
workflow: evidence-research-cycle
created_from: research-report
requested_outcome: gap-review
---

# Objective
...

# Confirmed facts and evidence
...
```

The `:context` note (`context-reset`) writes its output in exactly these seven
`# ` sections — Objective, Confirmed facts and evidence, Decisions,
Assumptions, Material unknowns, Evidence references, Candidate capabilities —
with `(none)` under any section that has nothing to report and no front matter
of its own; the packet tooling adds the front-matter header when the note is
saved as a packet.

Rules the implementation guarantees:

- Preview never persists; only the explicit **Save packet** action writes a
  file, into `<config>/packets/` — outside the git-synced template store.
- Deleting requires an explicit action and touches only that one packet.
- No transcript, clipboard, or scratchpad capture by default; the "Create
  packet from scratchpad" button is an explicit selection.
- No secret fields, no current-step field. Newer user direction and current
  project evidence always outrank packet content.
- Unknown future front-matter keys survive round-trips (forward
  compatibility). Loading a packet never mutates templates or workflows.

Use `espansr packet list|show|validate|delete` from the CLI.

## Output contracts

A template may declare an `output_contract`: required sections, required
literal or regex markers with occurrence bounds, and forbidden markers.
`espansr check-output --template :adversary-review <path>` validates a saved model
output, reports **every** unmet obligation, and exits nonzero on failure.
Structural conformance never claims semantic quality — a boilerplate section
can pass structurally and still fail human review.

The bundled `:adversary-review` contract requires `ADVERSARY REVIEW`,
`SCOPE REVIEWED`, `STABILITY`, and exactly one PASS, PASS WITH FOLLOW-UPS, or
FAIL verdict. Other finding sections appear only when relevant; empty
categories and optional suggestions are not structural obligations.

`:feature` does not declare a universal output contract because its final
format follows the target project's native mechanism or the user's requested
handoff format. Check native specifications with the target's actual schema
and tools. `check-output` returns exit code 2 for a template without a contract;
that means no structural contract was declared, not that the output passed.

### Receiving-model samples

`scripts/verify_prompt_receiver.py` is a maintainer check, not product behavior,
and CI never runs its `run` command. `run` sends a bundled template's exact
content, one fixed isolation preface and one example to the installed Claude
Code CLI. It disables every tool, uses neither plan mode nor a fallback model,
and stops its owned process tree when the declared wall time (default five
minutes), public assistant text (64 KiB) or CLI-reported budget ($1) is reached.
Hidden reasoning is never written to its records, and a new run never replaces
an earlier one. `evaluate` keeps four verdicts apart:

- **run** — whether the sample completed, hit a limit, was interrupted or errored
- **execution** — actual tool calls from structured events only; text that
  imitates tool calls, results or approvals is flagged for review, never counted
- **structural** — the output contract, or N/A when the template declares none
- **semantic** — reviewer-recorded claims and expectations; a claimed listing,
  test, write, approval or delivery that the execution evidence rules out fails

Keyword-matched claim sentences only prompt review. A sample shows one
model's answer on one surface; it does not prove foreground expansion,
general reliability or a person's acceptance.

Each invocation establishes ownership before the CLI starts: a new session and
process group on POSIX, or a dedicated kill-on-close job on Windows. A Windows
launcher joins that job before starting the CLI, without breakaway flags or
changes to an enclosing app's restrictions. Cleanup includes ordinary descendants
after their leader exits, runs on success and exceptions as well as limits, and
is serialized and idempotent. It rejects processes not launched by this verifier,
never signals the caller's POSIX group, and bounds process/reader waits. POSIX
children must remain in their invocation's process group; this is lifecycle
cleanup, not a sandbox for deliberately escaping processes.

`evaluate` does not require a supervisor receipt. One structured result with
`subtype: success`, boolean `is_error: false` and a text `result` can retain
`NOT_RECORDED` and pass the other layers; that does not attest a process exit.
An error subtype, `is_error: true`, or a nonempty `errors` list prevents success,
even if another flag or a receipt says success. Budget error subtypes report
`LIMIT_REACHED`; other execution errors report `ERROR`. Missing, duplicate or
malformed terminal results (including nonboolean flags, unknown subtypes,
nontext success output or malformed errors/denials) report `ERROR` with a reason.
A stopped/error receipt cannot be upgraded by a successful result. The run layer
retains the receipt's status separately; a completed receipt with a recorded
nonzero or malformed exit code is also an error. Incomplete runs exit 3 and their
output is not structurally judged as a completed answer. No receipt is manufactured.

## The `:litmus` capability

`:litmus` (capability ID `human-litmus`) authors one paste-ready handoff for a
fresh model: a compact project and feature brief followed by unanswered,
binary checks of the intended human outcomes. It grounds the selected scope in
user decisions, native specifications, and relevant recent changes, preserving
real feature identifiers and consequential nuances. Checks can cover behavior,
rendered appearance, task completion, or artifact properties; they do not equate
code written or tests passed with the user's intended result.

The generated brief directs the receiving model to inspect the selected work,
exercise real workflows and bounded synthetic canaries, repair observed
in-scope failures and recheck by default, and clean up its temporary resources.
An explicit verify-only request omits repairs. Determined outcomes receive
Yes/No answers with evidence; missing evidence is reported as UNVERIFIED rather
than fabricated success or failure. Results stay in the console unless another
destination is requested.

The `:litmus` invocation itself only authors this handoff. It does not run the
checks, fix the implementation, or prefill acceptance. It clarifies material
ambiguity in the console when needed and includes the small brief automatically,
with an explicit criteria-only override. It remains independently invocable;
no workflow manifest, predecessor, or separate prompt command is required.

## What this layer never does

- No required linear sequence, universal workflow, or global current step.
- No numbered process commands, model router, or automatic prompt chain.
- No hosted service or model API for normal discovery.
- No mandatory manifest or packet for using any command.
- No transcript, clipboard, or silent scratchpad persistence.
- No workflow metadata in generated Espanso YAML.
