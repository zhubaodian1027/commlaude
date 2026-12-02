---
description: Run an adversarial research critique or smart-worker companion audit via critic (isolated from astra-architect)
argument-hint: [pre-scout|post-audit] <files, claims, or research artifact to critique>
---

# Research Critic Direct

Execute this workflow directly — its complete instructions are already loaded below. Do **not** invoke the `Skill` tool for `critic-direct`.

Use `critic` (bound to `group/role-critic`) for standalone adversarial research audits or as `smart-worker`'s research companion — strictly isolated from `astra-architect`. Neon stays the sole coordinator at depth 1 and dispatches `critic` directly.

## Hard Guardrails

- **Never** modify production or deliverable files yourself or ask `critic` to rewrite reports.
- **Never** invoke `astra-architect`, `kimi-supervisor`, or `worker` inside this workflow.
- **Never** create `.orchestra/` scaffolding.
- **Bounded loop**: never auto-loop `smart-worker` ↔ `critic` beyond **1 bounded post-audit round** without explicit human approval.

## Steps

1. **Confirm Scope, Tier & Mode**:
   - Select `MODE: PRE_SCOUT` (**Tier 2 high-stakes proposal / novelty check only**) before `/smarter` deep reading to expand cross-disciplinary terminology, surface `UNVERIFIED_LEAD` prior-art collisions, and stress-test kill criteria.
   - Select `MODE: POST_AUDIT` (default; **Tier 1 / Tier 2 core closed loop**, or **Fan-in audit** on a parallel `/smarter` synthesis deliverable rather than one critic per paper) to audit deliverables, research notes, derivations, or experimental designs via Stage-1 mechanical pre-checks, epistemic lenses, and executable `/tmp`/inline counterexamples.
   - Ask a concise question only when the target artifacts, core claims, or mode are materially ambiguous.
2. **Clean Handoff Envelope (Unfiltered, Fresh-Eyes Dispatch)**: Call the native `Agent` tool (`subagent_type: "critic"`) once in a **fresh session** passing **only**:
   - Explicit header `MODE: PRE_SCOUT` or `MODE: POST_AUDIT`.
   - Raw primary paths (original PDF / staged `.txt` / tables / scripts with `path:Lstart-Lend` or directory pointers), draft deliverable path, exact target claims, and objective rubric/venue constraints.
   - **Do NOT** pass `session_id`, L1's own summaries or opinions, `smart-worker`'s `Key Takeaways` self-report, prior `PRE_SCOUT` chat history, author self-justifications, or prior-round changelogs (`"we fixed X, Y, Z"`).
3. **Verify & 4-Way Evidence Triage**: Treat `critic`'s report as auditable evidence — spot-check cited `file:line` locations or `/tmp` counterexample commands where warranted, then route by evidence tier:
   - **Pre-scout handoff (`MODE: PRE_SCOUT`)**: strip evaluative tone and pass `/smarter` only the **cross-disciplinary query matrix** + **neutral open falsifier questions tagged `UNVERIFIED_LEAD`** (so `smart-worker` verifies from full text without pre-emptive hedging).
   - **Post-audit 4-way triage (`MODE: POST_AUDIT`)**:
     1. **`HOLD` / `NON_BLOCKING` only** → accept deliverable (0 revision rounds) and clean up staged `.txt` extracts.
     2. **`VERIFIED_DEFECT (fixable)`** → resume the drafting `smart-worker` (retaining its prior context so it avoids re-reading long PDFs) with **Verify-or-Rebut** instructions: verify each item against the primary PDF/text, then either `ACCEPT & PATCH` or `REBUT WITH EVIDENCE` (verbatim primary quote). **Cap at 1 round**; L1 checks the diff and adjudicates rebuttals directly without auto-running a 2nd `critic` round.
     3. **`UNVERIFIED_LEAD`** → **never** trigger blind edits on the current draft; file into a separate **Reading & Mine-Clearing Queue** for the user to decide whether to launch a fresh `/smarter` full-text reading wave.
     4. **`VERIFIED_DEFECT (fatal)` / `KILL_CANDIDATE`** → **circuit-breaker stop**; do not let `smart-worker` paper over a structurally broken thesis. Present the verified evidence to the user to drop, pivot, or (with explicit approval) escalate to a fresh `/astra` diagnosis.
   - Report **Claim Status & Verdict** (`HOLD`, `REVISE`, `KILL_CANDIDATE`, or `BLOCKED`; `SUPPORTED AS STATED`, `SUPPORTED AFTER WEAKENING / EXTRA ASSUMPTION`, or `NOT CURRENTLY JUSTIFIED`), Stage-1 pre-check & `Counterexample Pass` results, `VERIFIED_DEFECT` vs. `UNVERIFIED_LEAD` separation, and optionally audit upstream routing with `"$ORCHESTRA_ROOT/bin/orchestra-audit" --since <run_start_iso>`.

## User Request

$ARGUMENTS
