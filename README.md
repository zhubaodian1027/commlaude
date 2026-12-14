<div align="center">

# commlaude

**A Communication-First multi-model orchestration Skill — shipping two drop-in modes in one repo: Multi-Model Dual-Harness MCP ([`commlaude`](./skills/commlaude/SKILL.md)) and Zero-Dependency Antigravity Native ([`commlaude-agy`](./skills/commlaude-agy/SKILL.md)), plus an optional standalone CLI.**

Keep your favorite agent in the driver's seat as the L1 communicator while delegating read-only architecture, independent review, fast execution, parallel deep research, and adversarial research audits to L2–L4 specialists: either via the local stdio MCP server (`bin/commlaude-mcp`) dispatching isolated **Codex CLI + Claude Code** subagents through 7 semantic Magpie `group/role-*` routes (without touching `~/.claude` or `~/.codex`), or via **`commlaude-agy`** in Antigravity with **zero Magpie, zero MCP, and zero external CLI dependencies** using native Gemini subagents.

[![GitHub Stars](https://img.shields.io/github/stars/zhubaodian1027/commlaude?style=flat)](https://github.com/zhubaodian1027/commlaude/stargazers)
![Agent Skill + MCP](https://img.shields.io/badge/Agent%20Skill%20%2B%20MCP-7c3aed?style=flat)
![Codex + Claude Dual Harness](https://img.shields.io/badge/MCP%20Harness-Codex%20%2B%20Claude-111827?style=flat)
![Antigravity Native](https://img.shields.io/badge/Zero--MCP%20Mode-commlaude--agy-0ea5e9?style=flat)
![Dependencies](https://img.shields.io/badge/Python-stdlib%20only-2563eb?style=flat)
![Isolation](https://img.shields.io/badge/Config-Directory%20Isolated-059669?style=flat)

**English** · [简体中文](./README_zh.md)

[10s Quickstart (Antigravity `commlaude-agy`)](#10-second-quickstart-antigravity-native-commlaude-agy-zero-mcp--zero-magpie) · [60s Quickstart (Multi-Model MCP)](#60-second-quickstart-multi-model-skill--mcp) · [Why commlaude](#why-commlaude) · [Workflows & MCP Tools](#seven-workflows--mcp-tools) · [Architecture](#architecture--role-groups) · [Standalone CLI (Optional)](#standalone-cli-optional) · [Verification](#verification--attribution) · [Uninstall](#uninstall--rollback)

</div>

---

```mermaid
flowchart TB
    U["User<br/>alignment & architecture approval"] <--> L1["L1 Communicator & Hub (Skill + MCP)<br/>Antigravity · Cursor · Codex · Any Skill/MCP Agent<br/>(or launch via bin/claude-orchestra CLI)"]

    L1 -- "Mode 1 · commlaude → bin/commlaude-mcp" --> MCP["Local Stdio MCP Server<br/>Codex CLI + Claude Code dual isolated runtimes + Magpie routing"]
    L1 -. "Mode 2 · commlaude-agy (Zero MCP / Zero Magpie)" .-> AGY["Antigravity Native Subagents<br/>define_subagent / invoke_subagent (Model=inherit)<br/>reuses the same 5 role prompts & 7 workflows"]

    MCP --> L2["L2 Architect · ask_astra / astra-architect (read-only + web)<br/>group/role-architect<br/>first-principles vs. pragmatic blueprint"]
    MCP --> L3["L3 Reviewer · run_reviewer / reviewer (read + test)<br/>group/role-reviewer<br/>task graph · independent code review"]
    MCP --> L4a["L4a Worker · run_worker / worker (read/write/scout)<br/>group/role-worker-code<br/>scoped code · tests · docs · scouting"]
    MCP --> L4b["L4b Smart Worker · run_smart_worker / smart-worker (read/write/web)<br/>group/role-smart-worker<br/>parallel paper reading · synthesis · writing"]
    MCP --> L4c["L4c Research Critic · run_critic / critic (read/web/bash)<br/>group/role-critic<br/>pre-scout leads · falsification · counterexamples"]
    AGY -.-> L2
    AGY -.-> L3
    AGY -.-> L4a
    AGY -.-> L4b
    AGY -.-> L4c

    AM["Auto Mode & Auxiliary Helpers"] -. "pinned bypass (stays=off)" .-> L5["group/role-auto-mode<br/>fast stateless safety & helper checks"]
```

```text
$ ./bin/orchestra-audit --since '2026-11-23T00:00:00Z'
| Requested                | Served         | Calls | Avg ms | Errors |
| ------------------------ | -------------- | ----- | ------ | ------ |
| group/role-communicator  | <hub-model>    |    12 |   6420 |      0 |
| group/role-architect     | <arch-model>   |     2 |  18900 |      0 |
| group/role-reviewer    | <review-model> |     4 |  14300 |      0 |
| group/role-worker-code   | <code-model>   |     8 |   4150 |      0 |
| group/role-smart-worker  | <smart-model>  |     5 |  22100 |      0 |
| group/role-critic        | <critic-model> |     2 |  16400 |      0 |
| group/role-auto-mode     | <fast-model>   |    19 |    910 |      0 |
```

> [!NOTE]
> `commlaude` ships two co-located modes in a single repository (sharing one `.claude/agents/*.md` single source of truth for all 5 specialist personas and 7 workflows):
> - **Multi-Model MCP Mode ([`skills/commlaude/SKILL.md`](./skills/commlaude/SKILL.md) + [`bin/commlaude-mcp`](./bin/commlaude-mcp))**: Runs isolated **Codex CLI** (`CODEX_HOME` in `.codex/`) and **Claude Code** (`CLAUDE_CONFIG_DIR` in `.claude/`) specialist subagents backed by Magpie `group/role-*` routing — leaving `~/.claude/`, `~/.codex/`, and existing Magpie bindings untouched.
> - **Antigravity Native Mode ([`skills/commlaude-agy/SKILL.md`](./skills/commlaude-agy/SKILL.md))**: **Zero MCP, zero Magpie, zero external CLI setup** — runs purely on Antigravity native `define_subagent` / `invoke_subagent` (`Model="inherit"`) with event-driven wakeup.
> - **Antigravity Hybrid Mode (`antigravity-hybrid` in [`skills/commlaude/SKILL.md`](./skills/commlaude/SKILL.md))**: Mix native Antigravity subagents and `commlaude` MCP per role (default: native `Model="inherit"` for `smart-worker` waves + MCP Codex `group/role-*` for `critic` / `astra` / `reviewer` with shared `work_cache/` staging and cross-backend `Verify-or-Rebut`).

---

## Why `commlaude`?

### Origin: Rethinking "Smartest Model on Top"

Most multi-agent setups default to the same hierarchy: put the highest-IQ reasoning model in the main chat and let it drive faster worker subagents.

In daily use, that pattern broke down for me. I rely on models like **GPT-6 Astra / GPT-6.2 Astra** for top-tier intelligence on hard design calls and reference checks, but talking to them directly is draining — they rarely speak plainly and bury real conclusions under layers of defensive hedging. By contrast, **Gemini 4 Neon** hits a rare balance in practice: solid intelligence, strong execution, high speed, and above all, **clear, direct human communication** (the last model that felt that good to converse with was **Kimi K3**, before **K3.1 Pro** was post-trained back into stiff, over-guarded phrasing).

That experience led to a simple conclusion: **in interactive workflows, a model's ability to speak plainly affects both experience and task velocity more than raw peak IQ.** When your front-end model cannot communicate crisply, alignment stalls and every turn drags.

`commlaude` turns that insight into a **Communication-First** orchestration Skill: keep your clearest communicator (in **Antigravity**, **Cursor**, **Codex**, **Claude Code**, or any Agent Skills + MCP host) in front of the user, call frontier reasoning models behind the scenes strictly through a clean local MCP tool boundary, and bind every specialist role to a semantic `group/role-*` route so a post-training regression never forces you to rewrite your workflow.

To keep orchestration both lightweight and rigorous, `commlaude` separates concerns into **1 portable orchestration Skill**, **5 local MCP tools**, **7 workflows**, and **7 semantic routing groups**:

- **Portable Orchestration Skill & Host-Agnostic L1 (`skills/commlaude/SKILL.md` + `bin/commlaude-mcp`)**: Orchestration lives as a standard portable `SKILL.md` driving a zero-dependency local stdio MCP server. Use your preferred IDE/Agent as L1 while isolated Claude Code + Magpie runs the specialist subagents — or launch the standalone CLI (`bin/claude-orchestra`) whenever you want terminal-only mode.
- **Voice Isolation ("Thinker Thinks, Communicator Speaks")**: L2 Architect (`ask_astra`) is strictly read-only and outputs raw **Bold/First-Principles vs. Pragmatic** blueprints. L1 translates them into plain trade-offs, adds an independent engineering critique, and waits for explicit human approval before any code is written.
- **Symmetric Engineering & Research Verification**: On the coding track, `run_worker` edits only `allowed_files` and `run_reviewer` independently runs tests with no file-write tools (capped at 2 revision rounds). On the research track, `run_smart_worker` handles parallel deep reading/synthesis while `run_critic` acts as its read-only adversarial companion (`Web` + read-only/ephemeral `Bash`, strictly isolated from `ask_astra`).
- **Model-Agnostic Routing**: Zero vendor or model names are hardcoded in agents, skills, or commands. Every role binds to `group/role-*`; swap models, adjust fallback chains, or apply schedules at the gateway layer without editing prompts.

### How it compares

| Capability | Single-Model Agent | Ad-Hoc Subagent Prompts | `commlaude` |
| --- | :---: | :---: | :---: |
| Works across Antigravity, Cursor, Codex & Claude Code | No | No | **Portable Skill (`skills/commlaude/`) + `bin/commlaude-mcp`** |
| Separate models for comm, architecture, review, fast code, research & critic | No | Manual | **7 semantic `group/role-*` groups** |
| Read-only architect + human approval gate before edits | No | Prompt-only | **Enforced tool & workflow gate (`ask_astra`)** |
| Independent code reviewer with test execution and no file-write tools | No | Rarely | **Enforced (`run_reviewer`: `Read/Grep/Glob/Bash`)** |
| Native parallel batch research/writing + heterogeneous critic companion | Manual | Ad-hoc | **`run_smart_worker` ↔ `run_critic` (isolated from `astra`)** |
| Optional terminal-only standalone CLI with matching slash commands | N/A | Manual | **`bin/claude-orchestra` + 7 slash commands** |
| Auto Mode permission classifier pinned away from main model | No | No | **`CLAUDE_CODE_AUTO_MODE_SERVER=0`** |
| Zero modification to `~/.claude/` & reversible install | N/A | Mutates global config | **Isolated dir + `./uninstall.sh`** |
| Post-run `Requested` vs `Served` model attribution audit | No | No | **`./bin/orchestra-audit`** |

---

## 10-Second Quickstart: Antigravity Native `commlaude-agy` (Zero MCP / Zero Magpie)

If you use **Antigravity** and want the full L1–L4 specialist roles and 7 workflows **without installing Magpie, configuring MCP, or installing Codex/Claude CLIs**, just clone and link the two skill folders:

```bash
git clone https://github.com/zhubaodian1027/commlaude.git && cd commlaude
ln -sfn "$(pwd)/skills/commlaude" ~/.gemini/config/skills/commlaude
ln -sfn "$(pwd)/skills/commlaude-agy" ~/.gemini/config/skills/commlaude-agy
```

In a new Antigravity session, invoke **`commlaude-agy`** directly (e.g. *"use commlaude-agy's astra to compare architecture options"* or *"run commlaude-agy smarter + critic on these 3 papers"*):
- **Zero MCP calls**: Never calls `ask_astra`, `run_*`, `check_job`, or `commlaude-wait`. All subagents default to `Model="inherit"` (your active Gemini model) with `EnableMCPTools: false` and `EnableSubagentTools: false`.
- **Zero-polling wakeup**: Parallel waves run via native `invoke_subagent` with automatic reactive wakeup; same-topic follow-ups and 1-round `Verify-or-Rebut` patches resume via `send_message(Recipient=<conversationId>)`.
- **Full spec**: See [`skills/commlaude-agy/SKILL.md`](./skills/commlaude-agy/SKILL.md) and [`skills/commlaude/references/antigravity-native.md`](./skills/commlaude/references/antigravity-native.md).

---

## 60-Second Quickstart (Multi-Model Skill + MCP)

To route each role to heterogeneous frontier models across providers (e.g., GPT for architecture/review/deep research/critic + Grok/DeepSeek for fast workers):

**Prerequisites**: macOS / Unix, Codex CLI (`/opt/homebrew/bin/codex` or `CODEX_BIN`, default harness for GPT roles) and/or Claude Code CLI (`/opt/homebrew/bin/claude` or `CLAUDE_BIN`, default harness for `run_worker`), a running local Magpie gateway on `http://127.0.0.1:3425`, and Python 3 (stdlib only, 0 third-party dependencies).

### 1. Clone, provision role groups, and verify

```bash
git clone https://github.com/zhubaodian1027/commlaude.git && cd commlaude
./setup-magpie.sh          # creates the 7 group/role-* routing groups (saves rollback snapshot first)
./bin/orchestra-verify     # static check for commlaude, commlaude-agy, agents, permissions & syntax
```

Expected verification output:

```text
OK: 34 required files, portable skill, agent routing, tool restrictions, and script syntax verified.
Portable skill: <repo>/skills/commlaude/SKILL.md
MCP server: <repo>/bin/commlaude-mcp
Isolated config: <repo>/.claude
Live Magpie routing is checked separately by scripts/routing_smoke_test.sh.
```

### 2. Register the local stdio MCP server

Add `bin/commlaude-mcp` to your host agent's MCP config (e.g. Antigravity `~/.gemini/config/mcp_config.json`, Cursor, Codex, or Claude Code):

```json
{
  "mcpServers": {
    "commlaude": {
      "command": "/path/to/commlaude/bin/commlaude-mcp"
    }
  }
}
```

### 3. Link the portable Skill (`skills/commlaude`)

Symlink [`skills/commlaude`](./skills/commlaude/SKILL.md) into your host agent's skills directory:

```bash
# Antigravity (standard MCP mode + optional zero-MCP native Gemini mode commlaude-agy)
ln -sfn /path/to/commlaude/skills/commlaude ~/.gemini/config/skills/commlaude
ln -sfn /path/to/commlaude/skills/commlaude-agy ~/.gemini/config/skills/commlaude-agy

# Or Claude Code / Cursor / any Agent Skills host
ln -sfn /path/to/commlaude/skills/commlaude ~/.claude/skills/commlaude
```

*(Existing links pointing to `integrations/antigravity/skills/commlaude` remain supported via a relative compatibility symlink to `skills/commlaude`.)*

### 4. Use it naturally from your host chat

Ask your L1 agent directly — e.g. *"use commlaude's astra to compare architecture options"*, *"run commlaude smarter on these 4 papers and follow with a critic post-audit"*, *"run commlaude hybrid (AGY native smarter + MCP critic) on these papers"*, or *"run a full commlaude workflow for this refactor"*.

<details>
<summary><strong>Optional: override default models via environment variables</strong></summary>

`setup-magpie.sh` ships with reference defaults, but every group accepts a comma-separated priority list (`primary,fallback,...`) without editing any file:

```bash
ROLE_COMMUNICATOR_MODELS="<primary>,<fallback>" \
ROLE_ARCHITECT_MODELS="<primary>,<fallback>" \
ROLE_REVIEWER_MODELS="<primary>,<fallback>" \
ROLE_WORKER_CODE_MODELS="<primary>,<fallback>" \
ROLE_SMART_WORKER_MODELS="<primary>,<fallback>" \
ROLE_CRITIC_MODELS="<primary>,<fallback>" \
ROLE_AUTO_MODE_MODELS="<primary>,<fallback>" \
./setup-magpie.sh
```

Safety checks built into `setup-magpie.sh`:
1. Saves a timestamped Magpie rollback profile on first run (recorded only in gitignored `.magpie-setup-state`).
2. Refuses to overwrite pre-existing `group/role-*` groups that were not created by this installation.
3. Never changes existing Magpie main, tier, or global subagent bindings.

</details>

---

## Seven Workflows & MCP Tools

### Exposed Local MCP Tools (`bin/commlaude-mcp`)

All five specialist tools run concurrently (supporting parallel waves), accept `cwd`, `session_id` (`--resume`), and `background: true`, persist per-job logs under `logs/jobs/`, and enforce strict CLI-level tool boundaries:

| MCP Tool | Underlying Agent, Default Harness & Route | Tool Boundary & Usage |
| --- | --- | --- |
| `ask_astra` | `astra-architect` (**Codex CLI** default, `group/role-architect`, default `effort=xhigh`) | Kernel read-only sandbox + Web (`--sandbox read-only` under Codex; `Edit/Write/MultiEdit/NotebookEdit/Bash` disallowed under Claude); supports `mode="architecture" \| "diagnosis" \| "critique"`, `effort="low" \| "medium" \| "high" \| "xhigh" \| "max" \| "ultra"`, `harness`, and `background: true` |
| `run_reviewer` | `reviewer` (**Codex CLI** default, `group/role-reviewer`, default `effort=high`) | Kernel read-only sandbox + safe verification; defaults to `mode="REVIEW"`, supports `mode="DECOMPOSE"`, `effort="low".."ultra"`, `harness`, and `background: true` |
| `run_worker` | `worker` (**Claude Code** default, `group/role-worker-code`) | `mode="execution"` or read-only `mode="scout"`; optional `harness="codex"`, `worktree: true`, `background: true` |
| `run_smart_worker` | `smart-worker` (**Codex CLI** default, `group/role-smart-worker`, default `effort=medium`) | Deep reading, synthesis & writing (`--sandbox workspace-write`; pass `harness="claude"` when mid-run local PNG reading is needed); optional `effort="low".."ultra"`, `worktree: true`, `background: true` |
| `run_critic` | `critic` (**Codex CLI** default, `group/role-critic`, default `effort=high`) | Kernel read-only sandbox + Web + inline ephemeral `Bash` counterexamples; supports `mode="post_audit" \| "pre_scout"`, `effort="low" \| "medium" \| "high" \| "xhigh" \| "max" \| "ultra"`, `harness`, and `background: true` |
| `check_job` / `cancel_job` / `bin/commlaude-wait` | Local MCP job registry (`logs/jobs/`) | `bin/commlaude-wait` blocks on 1+ background `job_id`s (`--all`/`--any`) as a host background command so Antigravity wakes the main chat on completion with zero LLM polling; `check_job` inspects/polls any job (`wait_seconds` `0..120`, or omit `job_id` to list recent jobs); `cancel_job` terminates a running job's process group |

Optional MCP env vars: `COMMLAUDE_HARNESS` (global `codex` / `claude` override), `COMMLAUDE_HARNESS_<TOOL>` (per-tool override, e.g. `COMMLAUDE_HARNESS_RUN_WORKER=codex`), `COMMLAUDE_MCP_TIMEOUT` (default `900`), `COMMLAUDE_MCP_PERMISSION_MODE` (default `auto`, writable Claude workers only), `COMMLAUDE_LOG_DIR` (default `<repo>/logs/jobs`). Isolated Codex state lives under `.codex/` via `CODEX_HOME` (never touching `~/.codex/`). Periodically prune old job logs and isolated `.claude/projects/` session histories with `./bin/orchestra-gc --dry-run` (default `--days 7 --keep-jobs 30`, preserving active jobs and `memory/`).

### Seven Orchestration Workflows (Pick the Lightest Fit)

Defined in [`skills/commlaude/SKILL.md`](./skills/commlaude/SKILL.md) (with 1-to-1 slash equivalents in the optional CLI):

| Workflow | Primary MCP Tool(s) | Optional CLI Slash | Best For | Guardrails |
| --- | --- | --- | --- | --- |
| **Astra Council** | `ask_astra` | `/astra` | Architecture design, hard debugging, first-principles trade-offs | Strictly read-only; anti-anchoring `<400`-word brief; no code edits |
| **Standalone Review** | `run_reviewer(mode="REVIEW")` | `/reviewer` | Independent review of code, diffs, commits/PRs, tests, or docs | Fresh session; read-only + safe `Bash`; severity gate `likelihood * severity >= 12` |
| **Direct Worker** | `run_worker` | `/worker` | Clear single-packet edits, bug fixes, tests, docs, or read-only scouting | `mode="execution"` or read-only `mode="scout"`; no independent review |
| **Parallel Smart Worker** | `run_smart_worker` (parallel waves) | `/smarter` | Deep paper reading, literature synthesis, research writing, batch analysis | Disjoint `allowed_files`; optional `run_critic` companion (isolated from `ask_astra`) |
| **Research Critic** | `run_critic` | `/critic` | Adversarial research critique, cross-disciplinary pre-scout, or `smart-worker` audit | Unfiltered primary paths; read-only + Web + ephemeral `Bash`; `VERIFIED_DEFECT` vs `UNVERIFIED_LEAD` |
| **Fast Delegate** | `run_reviewer` + `run_worker` / `run_smart_worker` | `/fast-delegate` | Well-defined feature implementation, scoped refactors, multi-file fixes | Skips architecture gate; keeps independent test execution & review (max 2 rounds) |
| **Full Orchestra** | `ask_astra` → `run_reviewer` ↔ `run_worker` / `run_smart_worker` | `/commlaude` | Ambiguous features, large refactors, research-to-code work | **Human must approve blueprint before edits**; max 2 revision rounds per packet |

#### Research Companion Loop (`smarter ↔ critic`, Strictly Isolated from `astra`)

Routine `smarter` runs stay single-hop (**Tier 0**). High-value drafts attach `critic` on demand (**Tier 1** post-audit; **Tier 2** pre-scout + post-audit for high-stakes proposals/novelty checks; **Fan-in** attaches **one** `post_audit` on the synthesis deliverable of a 3–5 paper wave rather than one per paper):

```text
[Pre-Work · Tier 2 only: high-stakes proposal / novelty check]
  L1 ──→ critic(pre_scout, fresh) ──→ query matrix + neutral UNVERIFIED_LEAD questions ──→ smarter

[Post-Work · Core Closed Loop (1-round cap)]
  L1 ──→ smarter writes draft (keep session_id + staged workspace .txt)
     ──→ L1 sends ONLY raw paths (primary PDF/txt + draft + rubric) to fresh critic(post_audit)
     ──→ L1 4-way evidence triage:
           • HOLD / NON_BLOCKING        → deliver & clean up staged .txt (0 revision rounds)
           • VERIFIED_DEFECT (fixable)  → resume smarter via session_id with Verify-or-Rebut
                                          (re-check primary source → ACCEPT & PATCH or REBUT; max 1 round)
           • UNVERIFIED_LEAD            → never blind-edit; log to Reading & Mine-Clearing Queue
           • VERIFIED_DEFECT (fatal) /
             KILL_CANDIDATE             → circuit-breaker stop; present evidence to human (or fresh ask_astra)
```

Multi-step engineering runs (`fast-delegate` / `commlaude`) persist auditable artifacts in the target project's `.orchestra/` directory:

```text
<project>/.orchestra/<YYYYMMDD-HHMMSS>-<slug>/
├── 00-brief.md          # L1 goal, constraints, non-goals, done criteria
├── 01-blueprint.md      # L2 raw blueprint + recorded human approval decision
├── 02-tasks.json        # L3 atomic task graph (dependencies, allowed_files, verification_cmd)
├── 03-reports/          # L4 per-packet execution & verification reports
└── 04-review.md         # L3 independent test runs & per-round verdicts
```

---

## Architecture & Role Groups

All agents, skills, and commands bind exclusively to these **7 semantic routing groups**. Fill each group in Magpie according to capability profile rather than brand name:

| Layer | Routing Group | Tool Boundary | Recommended Capability Profile | Default Policy |
| --- | --- | --- | --- | --- |
| **L1 Hub** | `group/role-communicator` | Host agent (Skill + MCP) or CLI L1 | Natural communication, strong context curation, translation, state tracking | `routing=order` `stays=session` |
| **L2 Architect** | `group/role-architect` | Read-only + Web | Deep first-principles reasoning, failure-mode modeling, dual-option design | `routing=order` `stays=session` |
| **L3 Reviewer** | `group/role-reviewer` | Read-only + `Bash` tests | Strict task decomposition, edge-case sensitivity, independent code review | `routing=order` `stays=session` |
| **L4a Worker** | `group/role-worker-code` | Read/Write + `Bash` + Scout | Fast, cost-effective implementation, tests, docs, and read-only scouting | `routing=order` `stays=auto` |
| **L4b Smart Worker** | `group/role-smart-worker` | Read/Write + `Bash` + Web | High reasoning, long-document fidelity, creative synthesis & batch analysis | `routing=order` `stays=session` |
| **L4c Research Critic** | `group/role-critic` | Read-only + `Bash` + Web | Heterogeneous skeptical reasoning, counterexample construction, cross-field leads | `routing=order` `stays=session` |
| **Auto Mode & Helpers** | `group/role-auto-mode` | Classifier & auxiliary helpers | Ultra-low latency, low cost, stateless permission checks, titles & summaries | `routing=order` `stays=off` |

> [!TIP]
> Reorder any role's fallback chain at runtime without restarting or editing prompts:
> ```bash
> magpie group set role-critic models=<model-a>,<model-b>
> ```

---

## Standalone CLI (Optional)

When you prefer a pure terminal session without an external Skill/MCP host, the same isolated Claude Code runtime can also be launched directly as a standalone CLI using `group/role-communicator` as L1 and the 7 inlined slash commands (`/astra`, `/reviewer`, `/worker`, `/smarter`, `/critic`, `/fast-delegate`, `/commlaude`):

```bash
./bin/claude-orchestra
```

<details>
<summary><strong>Optional: install the <code>commlaude</code> shell alias</strong></summary>

Add this marked block to `~/.zshrc` (the uninstall script recognizes and removes only this block):

```zsh
# >>> commlaude isolated launcher >>>
alias commlaude='/path/to/commlaude/bin/claude-orchestra'
# <<< commlaude isolated launcher <<<
```

Then run `source ~/.zshrc` and launch from any project directory:

```bash
commlaude
commlaude --resume
commlaude --version
```

</details>

---

## Verification & Attribution

### Static checks & unit tests (no model calls)

```bash
./bin/orchestra-verify
python3 -I -m unittest discover -s ./tests -p 'test_*.py'
```

### Live routing probe & model attribution audit

```bash
# Sends one minimal probe to each of the 5 subagent groups and verifies logs
./scripts/routing_smoke_test.sh

# Inspects metadata only from local Magpie usage.jsonl (no prompts or keys)
./bin/orchestra-audit
./bin/orchestra-audit --since '2026-11-20T00:00:00Z'
```

`orchestra-audit` reports both `Requested` (semantic group) and `Served` (actual upstream model), making automatic failovers transparent instead of hiding them.

---

## Advanced Configuration & Reference

<details>
<summary><strong>Launcher environment variables & isolation behavior</strong></summary>

`bin/claude-orchestra` (invoked under the hood by `bin/commlaude-mcp` or directly in standalone CLI mode) automatically:
- Sets `CLAUDE_CONFIG_DIR` to `<repo>/.claude` and exports `ORCHESTRA_ROOT=<repo>`.
- Connects to local loopback `http://127.0.0.1:3425` with the documented non-secret placeholder token `magpie-local`.
- Unsets inherited `CLAUDE_CODE_SUBAGENT_MODEL`, `ANTHROPIC_MODEL`, and global model overrides so subagent routing stays isolated.
- Pins Auto Mode classification (`CLAUDE_CODE_AUTO_MODE_MODEL`, `CLAUDE_CODE_AUTO_MODE_SERVER=0`) and lightweight auxiliary helper calls (`ANTHROPIC_SMALL_FAST_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL`) to `group/role-auto-mode`.
- Disables periodic 30-second background subagent progress summary forks (`CLAUDE_CODE_DISABLE_AGENT_PROGRESS_SUMMARIES=1`) so high-reasoning subagents do not spend full-context calls generating 3–5 word UI labels.
- Automatically symlinks global user skills from `~/.claude/skills/` into `.claude/skills/` (never overriding the 7 built-in skills, pruning stale links automatically, and kept gitignored).

Optional overrides at launch time:
- `ORCHESTRA_MAIN_MODEL` (default: `group/role-communicator`)
- `ORCHESTRA_EFFORT` (default: `high`)
- `ORCHESTRA_AUTO_MODE_MODEL` (default: `group/role-auto-mode`)
- `ORCHESTRA_AGENT_SUMMARIES` (default: `0`; set to `1` to re-enable 30s background subagent progress summaries)
- `ORCHESTRA_INHERIT_SKILLS` (default: `1`; set to `0` to disable global skill bridging and remove bridged symlinks)
- `ORCHESTRA_GLOBAL_SKILLS_DIR` (default: `~/.claude/skills`)
- `MAGPIE_BASE_URL` (default: `http://127.0.0.1:3425`)
- `CLAUDE_BIN` (default: `/opt/homebrew/bin/claude`)

</details>

<details>
<summary><strong>Directory isolation & privacy audit</strong></summary>

Runtime state stays strictly within gitignored paths:
- `skills/commlaude/SKILL.md` is the canonical portable Skill (with `integrations/antigravity/skills/commlaude` kept as a compatibility symlink).
- `.claude/*` uses a `.gitignore` whitelist — only authored `CLAUDE.md`, `agents/`, `commands/`, and built-in `skills/` are tracked; sessions, settings, caches, and histories are excluded.
- `.orchestra/` in target repositories holds run artifacts.
- `.smoke/`, `logs/`, `backups/`, and `.magpie-setup-state` stay local to this directory.

See [docs/PRIVACY_AUDIT.md](./docs/PRIVACY_AUDIT.md) and [docs/VERIFICATION.md](./docs/VERIFICATION.md) for the release audit and verification history.

</details>

<details>
<summary><strong>Troubleshooting</strong></summary>

- **Gateway connection refused**: verify local Magpie is running (`magpie healthcheck`).
- **`Model "group/role-..." isn't recognized · context assumed to be 200k tokens`**: expected Claude Code notice for custom/group model IDs; routing and execution proceed normally.
- **Role routed to a fallback model**: inspect group health with `magpie group role-<name>` and confirm with `./bin/orchestra-audit`.
- **Return to standard Claude Code**: run plain `claude` at any time — global `~/.claude/` is never modified.

</details>

---

## Uninstall / Rollback

Preview every path and Magpie group that would be removed (changes nothing):

```bash
./uninstall.sh --dry-run --magpie
```

Remove the isolated runtime, run artifacts, and marked `~/.zshrc` alias (keeps Magpie groups and `skills/`):

```bash
./uninstall.sh --yes
```

Also remove the 7 installation-owned `group/role-*` Magpie groups:

```bash
./uninstall.sh --yes --magpie
```

> [!IMPORTANT]
> Uninstall intentionally does not restore your entire Magpie snapshot so unrelated changes made later are preserved. To restore the pre-install snapshot manually, read the profile name in `.magpie-setup-state` and run `magpie use '<snapshot-name>'`.

---

## Roadmap

- [ ] GitHub Actions workflow running `bin/orchestra-verify` and `tests/` on every push/PR
- [ ] Optional `SubagentStop` hook verifying non-empty test output before accepting `Status: DONE`
- [ ] Gateway adapter examples for non-Magpie Anthropic-compatible routers (LiteLLM / OpenRouter proxies)
- [ ] Recorded walkthrough showcasing Skill + MCP parallel `smarter ↔ critic` waves

---

## Star History

<a href="https://www.star-history.com/#zhubaodian1027/commlaude&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=zhubaodian1027/commlaude&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=zhubaodian1027/commlaude&type=Date&theme=light" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=zhubaodian1027/commlaude&type=Date" />
 </picture>
</a>
