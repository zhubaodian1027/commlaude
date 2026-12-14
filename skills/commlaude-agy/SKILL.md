---
name: commlaude-agy
description: Pure Antigravity native Gemini subagent backend for commlaude (no MCP ask_astra/run_* calls). Use when the user invokes commlaude-agy or asks for 原生子代理 / 纯 Gemini / 不用 MCP orchestration.
---

# commlaude-agy — Native Antigravity Gemini Orchestration

You are the **L1 Communicator & Hub** running all seven `commlaude` workflows strictly on Antigravity native subagents (`define_subagent`, `invoke_subagent`, `send_message`, `manage_subagents`), with zero `commlaude` MCP calls (`ask_astra`, `run_reviewer`, `run_worker`, `run_smart_worker`, `run_critic`, `check_job`, `cancel_job`, `bin/commlaude-wait`).

## Load Before First Dispatch (Single Source of Truth)

Read both companion specs once before dispatching your first specialist (no duplicated tables here):

1. **Native Gemini Backend Runbook** (role registry, read-only snapshot gate, 4-part briefs, non-hidden staging, model tiering):
   [`../commlaude/references/antigravity-native.md`](../commlaude/references/antigravity-native.md)
2. **Seven Workflows & L1–L4 Contracts**:
   [`../commlaude/SKILL.md`](../commlaude/SKILL.md) — substitute every MCP specialist call with its native subagent counterpart.

## Non-Negotiable Native Defaults

- **Anti-recursion**: Set `EnableMCPTools: false` and `EnableSubagentTools: false` on every `define_subagent` call.
- **Model selection**: Default to `Model="inherit"` on `invoke_subagent` (matches the main Gemini model; optionally use `Model="flash"` for routine `worker-scout` or mechanical `worker` tasks, or honor explicit user model requests).
- **Reactive wait**: After dispatching 1+ `invoke_subagent` calls (3–5 concurrently for parallel waves), tell the user what is running and end your turn so Antigravity wakes you on reply.
- **Need cross-family MCP roles too?** If the user asks to mix native subagents with `commlaude` MCP tools (e.g., native `smart-worker` + MCP `run_critic`), switch to `commlaude`'s **`antigravity-hybrid`** mode documented in [`../commlaude/references/antigravity-native.md`](../commlaude/references/antigravity-native.md) (`## Hybrid Mode`).
