# commlaude Runtime Operations & Edge Cases

Load this reference only when handling waiter fallbacks, harness/permission overrides, staged file hygiene, >30-minute detached jobs, or attribution audits.

## 1. Async Waiter & Fallback Chain

1. **Primary (event-driven wakeup, zero LLM polling)**: Run the `wait_cmd` from the MCP header as a host background command (`WaitMsBeforeAsync=500`), combining wave IDs with `--all` (or `--any` for first-finished wakeup; optional `--summary-only` / `--max-chars` on huge waves), then end your turn.
2. **Fallback ONLY after real terminal/sandbox denial** (e.g., exit code `3` / permission error — never skip `commlaude-wait` speculatively): keep launching `background: true` jobs directly from L1 (never delegate prompt authoring), then spawn one lightweight per-wave watcher to poll `check_job(wait_seconds=120)` and end your turn:
   - T3 Code: `delegate_task(..., mode="async", target={"model": "gemini-4-hydrogen", "options": {"thought_level": "low"}})` (call `orchestrator_capabilities` once first).
   - Standalone Antigravity: `invoke_subagent(..., Model="flash")` (avoid legacy `flash_lite`).
3. **Hosts without background wakeup or subagents**: Poll via `check_job(job_id=..., wait_seconds=60)` (max `120`s per call). If a synchronous call hits a client `context deadline exceeded`, do **not** blind-retry — call `check_job()` first to inspect persisted status, PID, `session_id`, and stderr tail.

## 2. Harness Overrides & Claude Headless Permissions

- **Default harnesses**: `ask_astra`, `run_reviewer`, `run_smart_worker`, and `run_critic` run on isolated **Codex CLI** (`bin/codex-orchestra`, OS-enforced `read-only` / `workspace-write` sandbox); `run_worker` runs on isolated **Claude Code** (`bin/claude-orchestra`).
- **Overrides**: Pass per-call `harness="codex" | "claude"` (e.g., `run_smart_worker(..., harness="claude")` when inspecting local PNG screenshots mid-run, or `run_worker(..., harness="codex")` for GPT-6.3 Astra coding), or set env `COMMLAUDE_HARNESS` / `COMMLAUDE_HARNESS_<TOOL>`.
- **Claude writable permission mode**: Keep `permission_mode="auto"` (default). Avoid `acceptEdits` whenever a Claude worker needs `Bash` or reads outside `cwd` (under `--permission-prompts none`, `acceptEdits` silently denies them).

## 3. Input Staging & Multimodal Hygiene

- Prefer extracted text (`pdftotext`, `pymupdf4llm`) over reading multi-page PDFs/PNGs as images unless visual figure inspection is strictly necessary.
- Stage extracted scratch texts inside the target workspace (in a gitignored **non-hidden** directory such as `work_cache/`, never `/tmp` or dot-hidden `.cache/`).
- In `smarter ↔ critic` companion loops, **retain staged `.txt` files until `post_audit` and any 1-round `Verify-or-Rebut` revision finish** so both agents reference identical line numbers before cleanup.

## 4. Long-Running Jobs (> 30 Minutes)

Require the worker to launch the compute job detached with persistent logs/PID/ETA, verify initial process health, return `Status: LAUNCHED`, and exit immediately. Use the host's native scheduler (Antigravity `schedule` or Claude Code `CronCreate` — never shell `sleep`) to dispatch a follow-up `run_worker` check near ETA.

## 5. Attribution Audit & Runtime GC

- Inspect actual `Requested` vs. `Served` models and token/error stats:
  ```bash
  <commlaude-repo>/bin/orchestra-audit --since <ISO_UTC>
  ```
- Prune old job logs and isolated session caches safely (preserving active jobs and `memory/`):
  ```bash
  <commlaude-repo>/bin/orchestra-gc --dry-run
  ```
