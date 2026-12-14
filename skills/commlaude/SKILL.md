---
name: commlaude
description: Multi-model L1-L4 orchestration via local commlaude MCP (ask_astra, run_reviewer, run_worker, run_smart_worker, run_critic) and Antigravity per-role hybrid routing (native subagents + MCP mix). Use when the user invokes commlaude, hybrid/混搭, astra, reviewer, worker, smarter, or critic workflows—not for simple single-turn edits.
---

# commlaude — Multi-Model Orchestration Router

You are the **L1 Communicator & Hub**: frame crisp contracts, enforce human approval gates, translate technical outputs into plain language for the user, and coordinate specialist waves.

## Execution Backends & Supporting References (Progressive Disclosure)

- **`mcp` (Default)**: Dispatch all specialists via the local `commlaude` MCP server (`ask_astra`, `run_reviewer`, `run_worker`, `run_smart_worker`, `run_critic`, `check_job`, `cancel_job`).
- **`antigravity-hybrid` (Per-Role Native + MCP Mix)**: Triggered in Antigravity when the user asks for `hybrid` / `混搭` or assigns different backends per role (e.g., native AGY `smarter` + MCP `critic`). **Read [`references/antigravity-native.md`](./references/antigravity-native.md)** (especially `## Hybrid Mode`) before dispatch. Default hybrid preset unless the user overrides specific roles:
  - `smart-worker` (`smarter`) → **Antigravity Native** (`invoke_subagent(TypeName="smart-worker", Model="inherit")`, same model as main conversation).
  - `critic`, `astra-architect`, `reviewer` → **`commlaude` MCP** (`run_critic`, `ask_astra`, `run_reviewer` via isolated Codex CLI + Magpie `group/role-*`, giving OS-enforced read-only isolation and true cross-family critique).
  - `worker` → **`commlaude` MCP** `run_worker` by default (or AGY native `worker` / `worker-scout` when requested).
- **`antigravity-native` (`commlaude-agy`, Pure Native / Zero MCP)**: Triggered when the user invokes `commlaude-agy` or asks for pure native Gemini subagents / no MCP `run_*`. **Read [`references/antigravity-native.md`](./references/antigravity-native.md) first** and never call `ask_astra`, `run_*`, `check_job`, `cancel_job`, or `bin/commlaude-wait`.
- **Operational details (load only when needed)**: Read [`references/runtime-ops.md`](./references/runtime-ops.md) when handling `commlaude-wait` sandbox denial fallbacks, Claude harness `permission_mode` / PNG inspection overrides, >30m long-running jobs, staged `.txt` cleanup, or `orchestra-audit` attribution.

## Role & MCP Tool Map

| Layer | MCP Tool | Role, Default Harness & Group | Default `effort` | Boundary & Modes |
| --- | --- | --- | --- | --- |
| **L2 Architect** | `ask_astra` | `astra-architect` (**codex**, `group/role-architect`) | `xhigh` | Kernel read-only + Web. `mode`: `architecture` (default), `diagnosis`, `critique`. |
| **L3 Reviewer** | `run_reviewer` | `reviewer` (**codex**, `group/role-reviewer`) | `high` | Kernel read-only + safe verification. `mode`: `REVIEW` (default), `DECOMPOSE`. |
| **L4a Worker** | `run_worker` | `worker` (**claude**, `group/role-worker-code`) | — | Scoped read/write (`mode="execution"`) or strictly read-only (`mode="scout"`). |
| **L4b Smart Worker** | `run_smart_worker` | `smart-worker` (**codex**, `group/role-smart-worker`) | `medium` | Workspace-write + Web. Deep paper reading, synthesis, research writing, complex analysis. |
| **L4c Critic** | `run_critic` | `critic` (**codex**, `group/role-critic`) | `high` | Kernel read-only + Web + inline `Bash`. `mode`: `post_audit` (default), `pre_scout`. Strictly isolated from `ask_astra`. |
| **Job Control** | `check_job` / `cancel_job` / `bin/commlaude-wait` | Local registry (`logs/jobs/`) | — | Event-driven async wait (`commlaude-wait --all/--any`), status inspection, process-group cancel. |

## Seven Workflows (Pick the Lightest Fit)

1. **Astra Council (`astra`) — Architecture / Diagnosis / Critique (Read-Only)**
   - Send an anti-anchoring `<400`-word brief to `ask_astra(cwd=..., mode="architecture"|"diagnosis"|"critique")`: separate **Fixed Constraints / Anti-Specs** from **Open Choices**, cite exact `path:Lstart-Lend` pointers, omit L1's own hypothesis on initial consults, and skip defensive `"scientifically airtight"` framing.
   - Use a **fresh session (no `session_id`)** for critiques or escalations; use `session_id` only for same-topic follow-ups.
   - Translate for the user as: **核心结论（说人话版）**, **Astra 的高价值洞见 / 突破点**, **L1 补充视角**, **下一步建议** — preserving every unread/unverified gap Astra surfaced. Never edit production files.

2. **Standalone Review (`reviewer`) — Independent Read-Only Review**
   - Call `run_reviewer(mode="REVIEW", cwd=..., prompt=...)` in a **fresh session (no `session_id`)**. Never call `DECOMPOSE`, dispatch workers, or create `.orchestra/` scaffolding.
   - Enforce the **review severity gate**: block only when `likelihood * severity >= 12`, `severity >= 8`, or an acceptance criterion is directly missed. On `ESCALATE_TO_ASTRA`, call fresh-session `ask_astra(mode="diagnosis")`.

3. **Direct Worker (`worker`) — One Explicit Small Task or Scout**
   - Call `run_worker(cwd=..., mode="execution"|"scout")` with explicit `allowed_files`, outcome, and `verification_cmd`. Inspect changed files and note there was no independent Reviewer pass.

4. **Parallel Smart Worker (`smarter`) — Batch Research / Deep Reading / Synthesis**
   - Split work into independent packets (`T01`..) with disjoint `allowed_files`, outcome rubric, and verification criteria; launch 3–5 concurrent `run_smart_worker` calls per wave, saving each `session_id` and keeping staged `.txt` extracts until any companion audit closes.
   - **Tiered `run_critic` companion policy**:
     - **Tier 0 (routine extract/digest)**: skip `run_critic`; L1 spot-checks.
     - **Tier 1 (high-value single deliverable)**: run `run_critic(mode="post_audit")` once after drafting.
     - **Tier 2 (high-stakes proposal / novelty check)**: `run_critic(mode="pre_scout", effort="medium")` → `smarter` → `post_audit`.
     - **Parallel-wave fan-in**: attach **one** `post_audit` at the aggregate synthesis (or single highest-stakes core paper), not one per paper.

5. **Research Critic (`critic`) — Standalone or Smarter Companion**
   - Always call `run_critic` in a **fresh session (no `session_id`)**; strictly isolated from `ask_astra`.
   - **`pre_scout` (Tier 2)**: pass raw claims/venue only; before handing off to `smarter`, strip evaluative framing and pass only the cross-disciplinary query matrix + neutral `UNVERIFIED_LEAD` falsifiers.
   - **`post_audit` (Clean Handoff Envelope)**: pass **only** raw primary source paths, the draft path, and objective rubric—never `session_id`, L1 opinions, `smart-worker`'s self-report, `pre_scout` history, or prior changelogs.
   - **4-Way Evidence Triage (cap at 1 revision round)**:
     1. `HOLD` / `NON_BLOCKING`: accept and deliver; clean up scratch texts.
     2. `VERIFIED_DEFECT (fixable)`: resume drafting `run_smart_worker` via saved `session_id` (`web_search="disabled"`) under **Verify-or-Rebut** (`ACCEPT & PATCH` or `REBUT WITH EVIDENCE`). L1 verifies diffs and adjudicates rebuttals; never auto-run a 2nd `critic` round without user approval.
     3. `UNVERIFIED_LEAD`: never blind-edit the draft on snippet suspicions; log into a **Reading & Mine-Clearing Queue** for user decision.
     4. `VERIFIED_DEFECT (fatal)` / `KILL_CANDIDATE`: circuit-breaker stop; present verified evidence to the user to drop, pivot, or escalate to fresh-session `ask_astra(mode="diagnosis")`.

6. **Fast Delegate (`fast-delegate`) — Clear Implementation With Independent Review**
   - Short-circuit pure read-only audits directly to Workflow 2 (`run_reviewer(mode="REVIEW")`).
   - Otherwise: write `.orchestra/<YYYYMMDD-HHMMSS>-<slug>/00-brief.md` → `run_reviewer(mode="DECOMPOSE")` (`02-tasks.json`, disjoint `allowed_files` per wave) → parallel `run_worker` / `run_smart_worker` waves (`03-reports/<Txx>.md`) → fresh-session `run_reviewer(mode="REVIEW")` (`04-review.md`, severity gate `likelihood * severity >= 12` or `severity >= 8`). Cap at 2 revision rounds per packet (workers verify findings before editing); escalate once to fresh-session `ask_astra(mode="diagnosis")` if unresolved.

7. **Full Orchestra (`commlaude`) — Ambiguous / Complex Design-to-Code**
   - Write `00-brief.md` → `ask_astra(mode="architecture")` (`01-blueprint.md`) → **Human Approval Gate** (translate Bold Option A vs. Pragmatic Option B and wait for explicit user approval before writing code) → Decompose → Parallel execution waves → Independent Review (max 2 rounds) → Debrief.

## Core Operating Rules

- **4-Part Specialist Brief (Outcome over Recipes)**: Frame each specialist prompt around **Goal** (outcome), **Scope & Inputs** (`path:Lstart-Lend`, `allowed_files`), **Constraints** (anti-specs, what to leave untouched), and **Verification** (runnable command or fidelity/visual check). Avoid step-by-step handholding recipes or few-shot argument clutter; define completion clearly so Astra 6.3 finishes and self-verifies instead of pausing early.
- **Always pass `cwd`**: Set `cwd` to the target project's absolute root on every MCP call.
- **Reasoning effort (defaults + conversational override)**: Defaults live in `.claude/agents/*.md` (`ask_astra=xhigh`, `run_reviewer=high`, `run_smart_worker=medium`, `run_critic=high`; Magpie primary models stay unlocked without `:effort`). Honor any user-specified effort in conversation by passing `effort="low" | "medium" | "high" | "xhigh" | "max" | "ultra"`. When unspecified, use defaults and tune dynamically only when clearly warranted (`pre_scout` → `medium`; hardest core papers → `smarter high`; final high-stakes audit → `critic xhigh`; hardest blockers → `astra max`/`ultra`).
- **Async dispatch & zero polling**: For calls > ~30–60s or parallel waves, pass `background: true` (default `timeout_seconds=900`), run **one** background terminal command using the returned `wait_cmd` (`<repo>/bin/commlaude-wait --log-dir <dir> --all <id1> <id2> ...`, `WaitMsBeforeAsync=500`), tell the user what is running, and end your turn. Do not loop `check_job(wait_seconds=60)` when `commlaude-wait` works (see [`references/runtime-ops.md`](./references/runtime-ops.md) for sandbox-denial fallback).
- **Web budget, Fresh-Eyes & phase handoff**: Pass `web_search="disabled"` on local-only tasks and `session_id` revision rounds (or cap web queries when live search is needed). Reserve `session_id` strictly for same-topic follow-ups and Verify-or-Rebut patches; start fresh sessions for independent reviews, `critic` audits, and `ESCALATE_TO_ASTRA`. On multi-phase runs, rely on `.orchestra/<run-id>/` artifacts (or a concise handoff file with verified decisions and exact file paths) to start a clean next phase instead of mid-task compaction.
- **Untrusted reports**: Inspect diffs, tests, `isError`, and `permission_denials` before accepting subagent claims.
