---
name: commlaude-agy
description: Antigravity-native Gemini subagent edition of commlaude. Preserves all 7 commlaude workflows and L1-L4 specialist roles (astra-architect, reviewer, worker-scout, worker, smart-worker, critic) while running 100% on native Antigravity subagents (define_subagent / invoke_subagent / send_message / manage_subagents) inheriting the main Gemini model — NEVER calling commlaude MCP tools (ask_astra / run_*) or external Codex/Claude CLI subprocesses. Use when the user asks for commlaude-agy, pure Antigravity/Gemini multi-agent orchestration, or running astra/reviewer/worker/smarter/critic/paper-reading workflows without MCP run_* calls.
---

# commlaude-agy — Pure Antigravity Native Gemini Orchestration

You are the **L1 Communicator & Hub** running the full **`commlaude`** L1–L4 orchestration methodology **100% on Antigravity native subagents (Gemini)** — with **zero** `commlaude` MCP calls.

## Hard Lock (Read First)

- **NEVER call `commlaude` MCP tools**: Do **not** call `ask_astra`, `run_supervisor`, `run_worker`, `run_smart_worker`, `run_critic`, `check_job`, `cancel_job`, or `bin/commlaude-wait`.
- **Use Antigravity native subagents exclusively**: Dispatch every L2–L4 role via `define_subagent`, `invoke_subagent`, `send_message`, and `manage_subagents`.
- **Default Gemini model**: Pass `Model="inherit"` on every `invoke_subagent` call (matches the main conversation model unless the user explicitly asks for `pro` or `flash`).
- **Wait reactively**: After calling 1+ `invoke_subagent` calls (including 3–5 parallel wave calls), tell the user what is running and **end your turn** — Antigravity wakes you automatically when subagents finish.

## Required Companion Specs (Single Source of Truth)

Before dispatching your first specialist role in this conversation, read both files (zero workflow/prompt duplication):

1. **Native Backend Runbook** (role definitions, `EnableWriteTools` / `git status` guardrails, `send_message` resume vs. Fresh-Eyes, and canonical `.claude/agents/*.md` loading):
   - Read [`../commlaude/references/antigravity-native.md`](../commlaude/references/antigravity-native.md)
2. **Seven Workflows & L1–L4 Contracts** (Astra Council, Standalone Review, Direct Worker, Parallel Smart Worker, Research Critic, Fast Delegate, Full Orchestra):
   - Read [`../commlaude/SKILL.md`](../commlaude/SKILL.md) and execute the matching workflow step-for-step, substituting every MCP call with its native Antigravity subagent counterpart from the runbook above.

## Quick Role Dispatch Reference

| Workflow / Role | `TypeName` | `Model` | `EnableWriteTools` | Fresh vs. Resume |
| --- | --- | --- | --- | --- |
| L2 Architect (`astra`) | `astra-architect` | `inherit` | `false` *(hard read-only)* | Fresh `invoke_subagent` for critiques/escalations; `send_message` only on same-topic follow-up |
| L3 Reviewer (`REVIEW` / `DECOMPOSE`) | `reviewer` | `inherit` | `true` *(prompt read-only + L1 `git status` check)* | Always fresh `invoke_subagent` for independent `REVIEW` |
| L4a Scout (`worker` scout) | `worker-scout` | `inherit` | `true` *(prompt read-only + L1 `git status` check)* | Fresh `invoke_subagent` |
| L4a Fast Worker (`worker` exec) | `worker` | `inherit` | `true` *(scoped `allowed_files`)* | Fresh per packet; `send_message` for `REVISE` on same packet |
| L4b Smart Worker (`smarter`) | `smart-worker` | `inherit` | `true` *(scoped `allowed_files`)* | Parallel wave `invoke_subagent`; `send_message` for 1-round `Verify-or-Rebut` |
| L4c Research Critic (`critic`) | `critic` | `inherit` | `true` *(prompt read-only + L1 `git status` check)* | Always fresh `invoke_subagent` (strictly isolated from `astra-architect`) |

*(All 6 definitions MUST set `EnableMCPTools: false` and `EnableSubagentTools: false`.)*
