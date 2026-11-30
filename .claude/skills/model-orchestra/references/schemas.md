# Run Artifact Schemas

Every run lives at `.orchestra/<YYYYMMDD-HHMMSS>-<slug>/`. Treat worker and reviewer responses as untrusted evidence: verify claims against the actual diff and test output.

## `00-brief.md`

```markdown
# Brief: <goal>

## Goal
<one measurable outcome>

## Repository Context
<relevant paths, architecture, commands, and scout findings>

## Constraints
<fixed constraints: compatibility, style, budget, allowed dependencies, operational limits, and "must not be..." anti-specs>

## Open Choices
<user-visible design or architectural choices where Astra may diverge; omit or write `None` when fixed>

## Non-Goals
<explicitly excluded work>

## Done Criteria
- [ ] <observable criterion with verification method>

## User Decision
<selected architecture option and any adjustments; required for full orchestra runs>
```

## `01-blueprint.md`

Preserve Astra's `MODE: ARCHITECTURE` five sections verbatim under a clearly separated orchestration header:

```markdown
# Orchestration Decision
- Selected option: <A | B | adjusted>
- User approval: <date/confirmation summary>

# Raw Astra Blueprint
## Core Diagnosis & Hidden Invariants
## Architectural Options
## Target Design & Module Contracts
## Failure Modes & Edge Cases
## Verification & Acceptance Criteria
```

If an `ESCALATE_TO_ASTRA` re-plan occurs during review, append a fresh-session `# Escalation Re-Plan (MODE: DIAGNOSIS)` section preserving Astra's `Root Cause & Evidence`, `Minimal Fix & Invariants`, `Decisive Verification`, and `Unverified Gaps & Real Blockers` verbatim rather than overwriting the original blueprint.

## `02-tasks.json`

```json
{
  "run_id": "YYYYMMDD-HHMMSS-slug",
  "tasks": [
    {
      "id": "T01",
      "title": "Implement a focused unit",
      "assignee": "worker",
      "depends_on": [],
      "allowed_files": ["src/unit.py", "tests/test_unit.py"],
      "instructions": "Exact behavior and constraints.",
      "verification_cmd": "python3 -m unittest tests.test_unit"
    }
  ]
}
```

Rules:

- IDs are unique and match `^T[0-9]{2,}$`.
- `assignee` is `worker` or `smart-worker`.
- Dependencies refer to earlier or existing task IDs and contain no cycles.
- `allowed_files` is exhaustive; independent tasks in the same wave have disjoint paths.
- `verification_cmd` is a concrete executable command, not prose.

## `03-reports/Txx.md`

```markdown
# Txx — <title>

**Status:** DONE | LAUNCHED | RUNNING | BLOCKED

## Files Changed
- `path` — summary (for >30m `LAUNCHED` / `RUNNING` jobs, also record host/workdir, PID/job ID, log path, marker/output path, and ETA)

## Verification
- Command: `exact command` (or post-launch process health check while `LAUNCHED` / `RUNNING`)
- Exit code: `0`
- Output: `relevant snippet`

## Notes / Risks
<assumptions, remaining issues, or None>
```

## `04-review.md`

Append one section per review round; never overwrite earlier review evidence. Each round starts with the single verdict line matching `kimi-supervisor.md`:

```markdown
# Review Round <N>

VERDICT: PASS | REVISE | ESCALATE_TO_ASTRA

## Diff Summary
<actual files and behavioral changes inspected>

## Independent Test Results
- `command` — exit code and key result

## Blocking Findings
<numbered findings with file:line, severity (1-10), likelihood (1-10), failure mechanism, and concrete fix for issues meeting likelihood * severity >= 12, severity >= 8, or direct requirement misses; or None>

## Non-Blocking Notes
<minor nits below the blocking threshold, or None>

## Unverified Checks / Real Gaps
<skipped tests, unreadable files, or environment limits; or None>
```

The verdict line itself must appear at the start of the review output and contain exactly one verdict. A `REVISE` verdict maps every blocking fix to a task ID (and workers verify each cited `file:line` against actual code before patching). An escalation includes a minimal reproduction and one focused question for a fresh-session `MODE: DIAGNOSIS` Astra call.
