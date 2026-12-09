---
name: smart-worker-direct
description: Direct high-reasoning single or parallel batch dispatch to smart-worker (group/role-smart-worker) for creative, judgment-heavy, or synthesis-intensive work such as deep paper reading, literature digests, nuanced research writing, and complex analysis without full architecture ceremony. (Slash command /smarter already inlines this workflow; do not re-invoke this skill when /smarter is active.)
---

# Smart Worker Direct

Use `smart-worker` (bound to `group/role-smart-worker`) for creative, judgment-heavy, or batch research and synthesis tasks — such as deep paper reading, literature reviews, structured technical writing, comparative analysis, or nuanced content generation — where higher reasoning quality matters more than lowest-cost mechanical execution.

Neon remains the sole coordinator at depth 1 and dispatches native `Agent` calls directly (so tasks appear and track cleanly as native subagents rather than background `claude -p` shell scripts). For mechanical code edits or quick read-only scouting, use `/worker`; for standalone read-only review, use `/reviewer`; for multi-file software engineering that requires independent code review or architecture approval, use `/fast-delegate` or `/commlaude`.

1. **Frame & Scope**: Confirm the goal, explicit source paths (for source-first inspection), exact output paths (`allowed_files`), fixed rubric/constraints separated from open synthesis choices (such as a project's `CLAUDE.md`), and any verification checks. Ask a concise question only when ambiguity materially affects goals, scope, safety, or cost.
2. **Partition & Dispatch in Parallel Waves**:
   - For a single deliverable, invoke `smart-worker` with one inline `T01` packet containing explicit source paths, fixed rubric/constraints separated from open synthesis choices, `allowed_files`, and verification checks.
   - For a batch task (such as multiple papers, sections, or reports), partition into independent packets (`T01`, `T02`, ...) with strictly **disjoint `allowed_files`**, explicit source paths, and clearly separated fixed constraints vs. open synthesis choices.
   - Rely on `smart-worker`'s authorized autonomy to resolve routine, reversible formatting and structural choices from project conventions without unnecessary mid-packet pauses; expect `BLOCKED` only on material goal, scope, or `allowed_files` gaps.
   - Dispatch independent packets concurrently in bounded waves (typically 3–5 parallel native `Agent` calls with `subagent_type: "smart-worker"` per wave) to balance throughput with upstream rate limits and quality oversight.
   - Do not shell out to background `claude -p` scripts when native `Agent` calls can execute directly.
   - **Long-running jobs (> 30 minutes)**: If any packet launches a compute or pipeline job estimated > 30 minutes, require the subagent to start it detached, verify process health, report `Status: LAUNCHED` with PID/logs/ETA, and exit immediately so the subagent is released; create a native one-shot scheduled task near ETA (`ToolSearch` → `CronCreate` with `recurring: false`, avoiding terminal `sleep` timers or shell polling loops) to run `/worker` and check completion.
3. **Inspect & Aggregate**: Do not author the delegated deliverables yourself during execution. After each wave finishes, verify that every target file exists, is non-empty, and satisfies the required rubric before launching the next wave or updating any shared index/summary file. Retain any staged workspace `.txt` extracts (such as `pdftotext` dumps) until any companion `/critic` loop closes.
4. **Debrief & Tiered Critic Companion**: Report per-item status, written file paths, key findings or caveats, and optionally audit upstream routing with `"$ORCHESTRA_ROOT/bin/orchestra-audit" --since <run_start_iso>`. Note briefly that this path stays single-hop with **no automatic Reviewer code-review loop**. For research deliverables, pair with `/critic` (strictly isolated from `/astra`) by tier:
   - **Tier 0 (routine single-hop)**: standard digests/extracts → skip `/critic`.
   - **Tier 1 (high-value deliverable — post-audit closed loop, 1 round max)**: after drafting (retaining the drafting `smart-worker` session/agent context and staged `.txt`), pass **only** raw primary paths + draft path + objective rubric to a fresh `/critic` (`MODE: POST_AUDIT`), then run 4-way evidence triage:
     - `HOLD` / `NON_BLOCKING` only → deliver and clean up staged texts.
     - `VERIFIED_DEFECT (fixable)` → resume the drafting `smart-worker` with **Verify-or-Rebut** instructions (re-check against primary PDF/text, then `ACCEPT & PATCH` or `REBUT WITH EVIDENCE` with verbatim quotes; **1 round max**, followed by L1 diff verification without auto-running a 2nd `/critic`).
     - `UNVERIFIED_LEAD` → do **not** blind-edit the draft; record into a separate **Reading & Mine-Clearing Queue** for optional full-text follow-up reading.
     - `VERIFIED_DEFECT (fatal)` / `KILL_CANDIDATE` → **circuit-breaker stop**; do not let `smart-worker` smooth over a broken thesis—surface verified evidence to the user to pivot, drop, or (with approval) escalate to a fresh `/astra` diagnosis.
   - **Tier 2 (high-stakes proposal / novelty check)**: run `/critic` (`MODE: PRE_SCOUT`) first, then hand `smart-worker` only the stripped cross-disciplinary query matrix + neutral open `UNVERIFIED_LEAD` questions before drafting and running Tier 1 `POST_AUDIT`.
   - **Parallel-wave Fan-in**: for 3–5 concurrent paper-reading packets, do **not** attach one `/critic` per paper; attach **one** `/critic` (`MODE: POST_AUDIT`) at the aggregate synthesis deliverable (or the single highest-stakes core paper).
