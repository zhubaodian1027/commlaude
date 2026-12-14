# Antigravity Native Gemini Subagent Backend (`commlaude-agy`)

Use this runbook when the user invokes `commlaude-agy` or asks to run `commlaude` / `paper-reading` on Antigravity native Gemini subagents (`原生子代理`, `纯 Gemini`, `不用 MCP`, or when `commlaude` MCP / external quota is unavailable).

## Core Backend Rules

1. **Native tools only**: Do not call `ask_astra`, `run_reviewer`, `run_worker`, `run_smart_worker`, `run_critic`, `check_job`, `cancel_job`, or `bin/commlaude-wait`. Dispatch every L2–L4 specialist exclusively via `define_subagent`, `invoke_subagent`, `send_message`, and `manage_subagents`.
2. **Same 7 workflows & contracts**: Keep every L1–L4 contract from [`../SKILL.md`](../SKILL.md) (anti-anchoring `<400`-word Astra briefs, human approval gate before implementation, Fresh-Eyes vs. Resume, review severity gate `likelihood * severity >= 12` / `severity >= 8`, 4-way critic evidence triage, 1-round `Verify-or-Rebut`, disjoint `allowed_files`, and `.orchestra/<run-id>/` artifacts).
3. **Model tiering (`Model="inherit"` default)**: Use `Model="inherit"` on `invoke_subagent` so specialists match the main Gemini 4 Neon model. For routine, bounded scouting or mechanical edits (`worker-scout` or trivial `worker` packets), you may pass `Model="flash"` (or honor explicit user requests) to stretch quota while keeping `inherit` for planning, review, synthesis, and critique.
4. **Anti-recursion**: Always set `EnableMCPTools: false` and `EnableSubagentTools: false` in `define_subagent` so subagents stay strictly at depth 1.

## MCP → Antigravity Native Mapping

| `commlaude` MCP Primitive | Antigravity Native Equivalent | Notes |
| --- | --- | --- |
| Specialist role prompt | `define_subagent` (lazy, once per role per conversation) | Read canonical prompt body from `<commlaude-repo>/.claude/agents/<role>.md` (strip YAML frontmatter `---...---`) + append the Runtime Adaptation block below. |
| `ask_astra` / `run_*` (fresh run or Fresh-Eyes) | `invoke_subagent(TypeName=..., Role=..., Model="inherit", Prompt=...)` | Emit 3–5 calls in the same turn for parallel waves; record each returned `conversationId`. |
| `commlaude-wait` / `check_job` | End your turn | Report what is running and stop calling tools; Antigravity wakes L1 reactively when subagents reply. |
| `session_id` resume (same-topic follow-up / `Verify-or-Rebut`) | `send_message(Recipient=<conversationId>, Message=...)` | Use only for same-topic follow-ups. Start a fresh `invoke_subagent` for independent `REVIEW`, `POST_AUDIT`, `PRE_SCOUT`, `CRITIQUE`, or `ESCALATE_TO_ASTRA`. |
| `worktree: true` | `Workspace="share"` (or `"branch"`) | Gives concurrent writable workers isolated copies. Integrate edits **before** `manage_subagents(Action="kill")`, which deletes `share`/`branch` workspaces. |
| `check_job()` / `cancel_job()` | `manage_subagents(Action="list" \| "kill" \| "kill_all")` | Inspect live subagents or clean up finished/stalled ones. |

## Lazy Role Registry (`define_subagent`)

Before a role's first call in a conversation, resolve `<commlaude-repo>` (3 levels up from this file), read `.claude/agents/<file>`, strip its YAML frontmatter, append the Runtime Adaptation Footer, and register it once:

| MCP Role / Mode | `TypeName` | Source File | `Model` | `EnableWriteTools` | `EnableMCPTools` | `EnableSubagentTools` | Isolation Boundary |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ask_astra` (`architecture` / `diagnosis` / `critique`) | `astra-architect` | `.claude/agents/astra-architect.md` | `inherit` | `false` | `false` | `false` | Tool-enforced read-only (`read_file` + `search_web` only). Supply exact `path:Lstart-Lend` pointers in the brief (or run `worker-scout` first). |
| `run_reviewer` (`REVIEW` / `DECOMPOSE`) | `reviewer` | `.claude/agents/reviewer.md` | `inherit` | `true` | `false` | `false` | Prompt-enforced read-only + L1 before/after snapshot gate (`run_command` needed for `git diff`/`rg`/tests). Use `Workspace="share"` on committed high-risk repos. |
| `run_worker(mode="scout")` | `worker-scout` | `.claude/agents/worker.md` | `inherit` | `true` | `false` | `false` | Prompt-enforced read-only + L1 snapshot gate (locked to Scout Mode; `Model="flash"` optional for quick scans). |
| `run_worker(mode="execution")` | `worker` | `.claude/agents/worker.md` | `inherit` | `true` | `false` | `false` | Writable within `allowed_files` only; runs `verification_cmd`. |
| `run_smart_worker` | `smart-worker` | `.claude/agents/smart-worker.md` | `inherit` | `true` | `false` | `false` | Writable within `allowed_files` only; supports `send_message` for 1-round `Verify-or-Rebut`. |
| `run_critic` (`post_audit` / `pre_scout`) | `critic` *(or `critic-readonly`)* | `.claude/agents/critic.md` | `inherit` | `true` *(`false` for `critic-readonly`)* | `false` | `false` | Prompt-enforced read-only + L1 snapshot gate (allows inline `python3 -c`, `/tmp` checks, and `paperctl.py crop` into `work_cache/paper_extract/<ID>/pages/`). Use `critic-readonly` (`EnableWriteTools: false`) for text+web `pre_scout`. |

### Runtime Adaptation Footer (Append to Every `SystemPrompt`)

```text
## Antigravity Native Runtime Adaptation
- Tool mapping: Read -> read_file, Edit/MultiEdit -> edit_file, Write -> write_file, Bash/Grep/Glob -> run_command (when available), WebSearch -> search_web.
- Do not call commlaude MCP tools or spawn subagents.
- Return your complete structured output to L1 via `send_message` (using the caller's conversation ID as `Recipient`).
```

For `reviewer`, `critic`, and `worker-scout`, also append this read-only boundary:

```text
## Read-Only Workspace Boundary
- Use `run_command` strictly for read-only inspection (`git status`, `git diff`, `rg`, `find`, tests, or ephemeral `python3 -c` / `/tmp` checks).
- Keep the workspace untouched (do not call `write_file` or `edit_file`, and avoid mutating shell commands). The sole exception is `critic` running `paperctl.py crop` to render requested single-page PNGs into `work_cache/paper_extract/<ID>/pages/`. L1 checks before/after workspace snapshots on every reply.
```

Append `Operate strictly in Scout Mode.` for `worker-scout`, and `Operate in Execution Mode unless instructed otherwise.` for `worker`.

## Briefing, Verification & Context Hygiene (Gemini 4 Neon Best Practices)

- **4-Part Subagent Brief**: Structure each `Prompt` cleanly around **Goal** (exact outcome + `MODE:` directive at the top), **Scope & Inputs** (`Target workspace: <cwd>`, exact `path:Lstart-Lend` or `allowed_files`), **Constraints** (what to leave untouched, rubric/anti-specs), and **Verification** (runnable command, fidelity check, or visual inspection). State each tool constraint once without few-shot clutter.
- **Before/after snapshot gate for read-only roles (`reviewer`, `critic`, `worker-scout`)**: Because `EnableWriteTools: true` bundles `run_command` with write tools, capture a baseline snapshot before dispatch (`git status --porcelain`, `git diff | shasum`, and `shasum` on relevant untracked drafts) and verify exact equality on reply (ignoring only authorized `work_cache/paper_extract/<ID>/pages/*.png` crops from `critic`). Reject and revert on any unexpected mutation.
- **Non-hidden staging & direct visual checks**:
  - Stage extracted PDFs, URLs, and PNG crops inside a gitignored **non-hidden** directory (`work_cache/paper_extract/<ID>/`), never dot-prefixed `.cache/` (which triggers approval timeouts on subagent `read_file`).
  - Native subagents have `search_web` without a dedicated `WebFetch`; pre-stage external raw source URLs or supplementary PDFs via `paperctl.py stage-url` when line-level inspection is needed.
  - For UI layouts, diagrams, or paper figures, have the subagent inspect rendered PNGs directly with `read_file` rather than relying on text logs alone.
- **Explicit phase handoff over lossy compaction**: On multi-phase runs (`Full Orchestra` or multi-wave synthesis), persist verified decisions, key file paths, and open items in `.orchestra/<run-id>/` (or a brief handoff markdown) so a new phase can start cleanly instead of compacting a noisy thread.
- **Long-running jobs (> 30 minutes)**: Have `worker` launch detached with persistent logs/PID/ETA, verify initial health, return `Status: LAUNCHED`, and exit immediately; use Antigravity's native `schedule` tool (not shell `sleep`) for the follow-up check near ETA.
- **Cleanup**: Once results and any `Workspace="share"` changes are integrated, release finished subagents via `manage_subagents(Action="kill", ConversationIds=[...])`.
