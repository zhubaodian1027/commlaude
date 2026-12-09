# Antigravity Native Gemini Subagent Backend (`commlaude-agy`)

Use this runbook whenever the user invokes **`commlaude-agy`** or asks to run **`commlaude`** / **`paper-reading`** using **Antigravity native Gemini subagents** (e.g., "用原生子代理", "用 gemini", "不跑 run", "纯 antigravity", or when `commlaude` MCP / external quota is unavailable).

## Hard Backend Rules

1. **Zero `commlaude` MCP calls**: In this backend, **NEVER** call `ask_astra`, `run_supervisor`, `run_worker`, `run_smart_worker`, `run_critic`, `check_job`, `cancel_job`, or `bin/commlaude-wait`. All L2–L4 specialist roles run purely as **Antigravity native subagents** (`define_subagent`, `invoke_subagent`, `send_message`, `manage_subagents`).
2. **All 7 workflows & contracts stay identical**: Preserve every L1–L4 contract from [`../SKILL.md`](../SKILL.md) — anti-anchoring `<400`-word Astra briefs, human approval gate before implementation, Fresh-Eyes vs. Resume discipline, review severity gate (`likelihood * severity >= 12`, `severity >= 8`, or requirement miss), 4-way critic evidence triage (`HOLD`, `VERIFIED_DEFECT`, `UNVERIFIED_LEAD`, `KILL_CANDIDATE`), 1-round `Verify-or-Rebut` cap, disjoint `allowed_files`, and `.orchestra/<run-id>/` artifacts.
3. **Default Gemini model**: Pass `Model="inherit"` on every `invoke_subagent` call so all subagents inherit the main Antigravity conversation's Gemini model (unless the user explicitly requests `pro` or `flash`).
4. **Hard anti-recursion**: Always set `EnableMCPTools: false` and `EnableSubagentTools: false` on every `define_subagent` call. Subagents can never call `commlaude` MCP tools or spawn nested subagents (`smart-worker` can never nest `critic`; `reviewer` can never dispatch `worker`).

## Tool & Primitive 1:1 Mapping

| `commlaude` MCP Primitive | Antigravity Native Equivalent | Notes |
| --- | --- | --- |
| Specialist role prompt | **`define_subagent`** (lazy, once per conversation per role) | Read canonical prompt body from `<commlaude-repo>/.claude/agents/<role>.md` (strip YAML frontmatter `---...---`) + append the Runtime Adaptation block below. |
| `ask_astra` / `run_*` (fresh run or Fresh-Eyes) | **`invoke_subagent(TypeName=..., Role=..., Model="inherit", Prompt=...)`** | Native async background execution; emit 3–5 calls in the same turn for true parallel waves. Record each returned `conversationId`. |
| `commlaude-wait` / `check_job` polling | **None — end your turn** | Tell the user which roles are running and stop calling tools. Antigravity's reactive wakeup automatically resumes L1 when subagents reply (zero polling, zero terminal waiter). |
| `session_id` resume (same-topic follow-up / `Verify-or-Rebut` 1-round patch) | **`send_message(Recipient=<conversationId>, Message=...)`** | Exact 1:1 match for `session_id`. **NEVER** use `send_message` for independent `REVIEW`, `POST_AUDIT`, `PRE_SCOUT`, `CRITIQUE`, or `ESCALATE_TO_ASTRA` — always start a fresh `invoke_subagent`. |
| `worktree: true` | **`Workspace="share"`** (or `"branch"`) | Gives concurrent writable workers isolated working copies. **Integrate/copy changes BEFORE calling `manage_subagents(Action="kill")`**, because `kill` deletes `share`/`branch` workspaces. |
| `check_job()` / `cancel_job()` | **`manage_subagents(Action="list" \| "kill" \| "kill_all")`** | Inspect active subagents or terminate stalled ones. |

## Lazy Per-Conversation Role Registry (`define_subagent`)

`define_subagent` registrations live for the duration of the current conversation. Before the **first** invocation of a role in a conversation:
1. Locate `<commlaude-repo>` (resolve the real path of this file and go 3 levels up, e.g. `../../../.claude/agents/<file>`).
2. Read the canonical role file via `read_file` and strip its leading YAML frontmatter (`---` ... `---`).
3. Call `define_subagent` once with the settings below and the stripped role body + **Runtime Adaptation Footer**. Subsequent invocations of the same role in the same conversation skip `define_subagent` and call `invoke_subagent` directly.

| MCP Role / Mode | `TypeName` | Canonical Source | `Model` | `EnableWriteTools` | `EnableMCPTools` | `EnableSubagentTools` | Read-Only Enforcement |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ask_astra` (`architecture` / `diagnosis` / `critique`) | `astra-architect` | `.claude/agents/astra-architect.md` | `inherit` | **`false`** | `false` | `false` | **Tool-enforced hard read-only** (`read_file` + `search_web` only; no shell/grep/edit tools). L1 MUST supply exact primary file paths (`path:Lstart-Lend`) in the brief (or run `worker-scout` first if paths are unknown). |
| `run_supervisor` (`REVIEW` / `DECOMPOSE`) | `reviewer` | `.claude/agents/reviewer.md` | `inherit` | **`true`** | `false` | `false` | **Prompt-enforced read-only + L1 `git status` gate**: `EnableWriteTools: true` is required so it can run `git diff`, `rg`, and independent tests via `run_command`. Must NEVER edit repo files. |
| `run_worker(mode="scout")` | `worker-scout` | `.claude/agents/worker.md` | `inherit` | **`true`** | `false` | `false` | **Prompt-enforced read-only + L1 `git status` gate**: locked to `Scout Mode` (`ls`/`find`/`rg`/`git log` via `run_command` only; no mutations). |
| `run_worker(mode="execution")` | `worker` | `.claude/agents/worker.md` | `inherit` | **`true`** | `false` | `false` | Writable within `allowed_files` only; runs `verification_cmd`. |
| `run_smart_worker` | `smart-worker` | `.claude/agents/smart-worker.md` | `inherit` | **`true`** | `false` | `false` | Writable within `allowed_files` only; supports `send_message` for 1-round `Verify-or-Rebut`. |
| `run_critic` (`post_audit` / `pre_scout`) | `critic` | `.claude/agents/critic.md` | `inherit` | **`true`** | `false` | `false` | **Prompt-enforced read-only + L1 `git status` gate**: `EnableWriteTools: true` enables Stage-1 `rg`/existence checks and Stage-2 inline `python3 -c` / `/tmp` counterexamples. Must NEVER edit repo or deliverable files. |

### Mandatory Runtime Adaptation Footer (Append to Every `SystemPrompt`)

Append this block after the stripped `.claude/agents/<role>.md` body when calling `define_subagent`:

```text
## Antigravity Native Runtime Adaptation
- You are running as a native Antigravity subagent inside the workspace. Map tool references in your instructions as follows: Read -> read_file, Edit/MultiEdit -> edit_file, Write -> write_file, Bash/Grep/Glob -> run_command (when available), WebSearch -> search_web. (No dedicated WebFetch tool is required; inspect local staged files or use read-only shell/search as permitted.)
- Never invoke commlaude MCP tools (ask_astra / run_*) and never spawn subagents.
- Deliver your full structured output to L1 via `send_message` (using the caller's conversation ID as `Recipient`); final assistant response text outside `send_message` is not relayed to L1.
```

For **`reviewer`**, **`critic`**, and **`worker-scout`**, ALSO append this strict read-only guardrail:

```text
## Strict Read-Only Guardrail (MANDATORY)
- You have command-execution access ONLY for read-only inspection (`git status`, `git diff`, `rg`, `find`, tests, or ephemeral `python3 -c` / `/tmp` verification).
- NEVER call `write_file` or `edit_file`, and NEVER run shell commands that create, modify, or delete files inside the repository. L1 audits `git status` after your reply; any workspace mutation invalidates your run.
```

For **`worker-scout`**, also add: `Always operate strictly in Scout Mode.`
For **`worker`**, also add: `Always operate in Execution Mode unless explicitly instructed otherwise.`

## L1 Verification & Clean-Tree Gate

- **Before and after every `reviewer`, `critic`, or `worker-scout` run**: check `git status --short` (in git repos) to verify the read-only role produced zero unintended workspace edits. If any file was mutated, discard/revert it and reject the run.
- **Passing `MODE:` directives**: Because Antigravity `invoke_subagent` takes a single `Prompt` string, always include the explicit directive at the top of `Prompt` (matching the role contracts):
  - `astra-architect`: `MODE: ARCHITECTURE` | `MODE: DIAGNOSIS` | `MODE: CRITIQUE` + `Target workspace: <cwd>` + exact file paths (`path:Lstart-Lend`).
  - `reviewer`: `MODE: REVIEW` | `MODE: DECOMPOSE` + `Target workspace: <cwd>`.
  - `critic`: `MODE: POST_AUDIT` | `MODE: PRE_SCOUT` + `Target workspace: <cwd>`.
  - `worker` / `smart-worker`: `Target workspace: <cwd>` + `allowed_files` + packet instructions + `verification_cmd`.
- **Web fetching & PDFs**: Native Antigravity subagents have `search_web` (even when `EnableWriteTools: false`), but no dedicated `WebFetch` tool. Stage PDFs/texts locally first (e.g. via `paperctl.py ingest` or `pdftotext` under `.cache/paper_extract/<ID>/`) before dispatching `smart-worker` or `critic`, and retain staged extracts until the 1-round `Verify-or-Rebut` loop closes.
- **Long-running jobs (> 30 minutes)**: Same detached-launch rule as `commlaude` — worker launches detached with persistent logs/PID/ETA, verifies health, returns `Status: LAUNCHED`, and exits immediately; L1 uses Antigravity's native `schedule` tool (never shell `sleep`) to trigger a follow-up `worker` check near ETA.
- **Cleanup**: When a workflow finishes and all results (and any `Workspace="share"` edits) have been integrated, you may clean up finished subagents via `manage_subagents(Action="kill", ConversationIds=[...])`.
