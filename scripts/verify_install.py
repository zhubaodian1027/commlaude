#!/usr/bin/env python3
"""Static checks for the isolated orchestration installation."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS = {
    "astra-architect": "group/role-architect",
    "reviewer": "group/role-reviewer",
    "worker": "group/role-worker-code",
    "smart-worker": "group/role-smart-worker",
    "critic": "group/role-critic",
}
COMMANDS = {
    "commlaude": ("astra-architect", "reviewer", "worker", "smart-worker"),
    "astra": ("astra-architect",),
    "reviewer": ("reviewer",),
    "fast-delegate": ("reviewer", "worker", "smart-worker"),
    "worker": ("worker",),
    "smarter": ("smart-worker",),
    "critic": ("critic",),
}
REQUIRED = [
    ROOT / "skills/commlaude/SKILL.md",
    ROOT / "skills/commlaude/references/antigravity-native.md",
    ROOT / "skills/commlaude/references/runtime-ops.md",
    ROOT / "skills/commlaude-agy/SKILL.md",
    *(ROOT / ".claude/agents" / f"{name}.md" for name in AGENTS),
    ROOT / ".claude/skills/model-orchestra/SKILL.md",
    ROOT / ".claude/skills/model-orchestra/references/schemas.md",
    ROOT / ".claude/skills/model-orchestra/scripts/audit_run.py",
    ROOT / ".claude/skills/astra-council/SKILL.md",
    ROOT / ".claude/skills/fast-delegate/SKILL.md",
    ROOT / ".claude/skills/reviewer-direct/SKILL.md",
    ROOT / ".claude/skills/worker-direct/SKILL.md",
    ROOT / ".claude/skills/smart-worker-direct/SKILL.md",
    ROOT / ".claude/skills/critic-direct/SKILL.md",
    ROOT / ".claude/commands/commlaude.md",
    ROOT / ".claude/commands/astra.md",
    ROOT / ".claude/commands/reviewer.md",
    ROOT / ".claude/commands/fast-delegate.md",
    ROOT / ".claude/commands/worker.md",
    ROOT / ".claude/commands/smarter.md",
    ROOT / ".claude/commands/critic.md",
    ROOT / "bin/claude-orchestra",
    ROOT / "bin/codex-orchestra",
    ROOT / "bin/commlaude-mcp",
    ROOT / "bin/commlaude-wait",
    ROOT / "bin/orchestra-gc",
    ROOT / "scripts/mcp_server.py",
    ROOT / "scripts/wait_jobs.py",
    ROOT / "scripts/gc_runtime.py",
    ROOT / "setup-magpie.sh",
    ROOT / "uninstall.sh",
]


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        raise ValueError(f"{path}: missing YAML frontmatter")
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if not line or line.startswith((" ", "#")):
            continue
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip()] = value.strip()
    return fields


def main() -> int:
    errors: list[str] = []
    for path in REQUIRED:
        if not path.is_file():
            errors.append(f"missing: {path.relative_to(ROOT)}")

    for obsolete in ("council.md", "delegate.md", "orchestra.md", "myclaude.md", "kimi.md"):
        path = ROOT / ".claude/commands" / obsolete
        if path.exists():
            errors.append(f"obsolete command still present: {path.relative_to(ROOT)}")

    for obsolete_agent in ("worker-deepseek.md", "worker-hydrogen.md", "kimi-supervisor.md"):
        path = ROOT / ".claude/agents" / obsolete_agent
        if path.exists():
            errors.append(f"obsolete agent still present: {path.relative_to(ROOT)}")

    for name, model in AGENTS.items():
        path = ROOT / ".claude/agents" / f"{name}.md"
        if not path.is_file():
            continue
        try:
            fields = frontmatter(path)
            if fields.get("name") != name:
                errors.append(f"{path.name}: name must be {name}")
            if fields.get("model") != model:
                errors.append(f"{path.name}: model must be {model}")
            tools = {item.strip() for item in fields.get("tools", "").split(",")}
            if name in {"astra-architect", "reviewer", "critic"}:
                forbidden = tools & {"Edit", "Write", "MultiEdit", "NotebookEdit"}
                if forbidden:
                    errors.append(f"{path.name}: read-only agent has {sorted(forbidden)}")
            if name == "reviewer" and "Bash" not in tools:
                errors.append("reviewer: Bash is required for independent tests")
            if name == "critic":
                for required_tool in ("Bash", "WebSearch", "WebFetch"):
                    if required_tool not in tools:
                        errors.append(f"critic: {required_tool} is required for verification and prior-art probes")
            if not fields.get("description"):
                errors.append(f"{path.name}: description is empty")
        except ValueError as error:
            errors.append(str(error))

    for directory, skill in (
        ("model-orchestra", "model-orchestra"),
        ("astra-council", "astra-council"),
        ("fast-delegate", "fast-delegate"),
        ("reviewer-direct", "reviewer-direct"),
        ("worker-direct", "worker-direct"),
        ("smart-worker-direct", "smart-worker-direct"),
        ("critic-direct", "critic-direct"),
    ):
        path = ROOT / ".claude/skills" / directory / "SKILL.md"
        if path.is_file():
            try:
                fields = frontmatter(path)
                if fields.get("name") != skill:
                    errors.append(f"{path.relative_to(ROOT)}: wrong skill name")
                if not fields.get("description"):
                    errors.append(f"{path.relative_to(ROOT)}: description is empty")
            except ValueError as error:
                errors.append(str(error))

    for command, required_agents in COMMANDS.items():
        path = ROOT / ".claude/commands" / f"{command}.md"
        if not path.is_file():
            continue
        try:
            fields = frontmatter(path)
            if not fields.get("description"):
                errors.append(f"{path.relative_to(ROOT)}: description is empty")
            if not fields.get("argument-hint"):
                errors.append(f"{path.relative_to(ROOT)}: argument-hint is empty")
            body = path.read_text(encoding="utf-8")
            if "$ARGUMENTS" not in body:
                errors.append(f"{path.relative_to(ROOT)}: missing $ARGUMENTS placeholder")
            if "Use the Skill tool to invoke" in body:
                errors.append(
                    f"{path.relative_to(ROOT)}: uses two-hop Skill forwarding instead of inline workflow"
                )
            for agent_name in required_agents:
                if agent_name not in body:
                    errors.append(
                        f"{path.relative_to(ROOT)}: missing expected subagent reference {agent_name}"
                    )
        except ValueError as error:
            errors.append(str(error))

    for py_script in (
        ROOT / ".claude/skills/model-orchestra/scripts/audit_run.py",
        ROOT / "scripts/mcp_server.py",
        ROOT / "scripts/wait_jobs.py",
        ROOT / "scripts/gc_runtime.py",
    ):
        if py_script.is_file():
            try:
                ast.parse(py_script.read_text(encoding="utf-8"), filename=str(py_script))
            except SyntaxError as error:
                errors.append(f"{py_script.name}: {error}")

    for script in (
        ROOT / "bin/claude-orchestra",
        ROOT / "bin/codex-orchestra",
        ROOT / "bin/commlaude-mcp",
        ROOT / "bin/commlaude-wait",
        ROOT / "bin/orchestra-audit",
        ROOT / "bin/orchestra-gc",
        ROOT / "bin/orchestra-verify",
        ROOT / "setup-magpie.sh",
        ROOT / "uninstall.sh",
    ):
        if script.is_file():
            if not os.access(script, os.X_OK):
                errors.append(f"{script.relative_to(ROOT)}: missing executable bit")
            result = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True, check=False
            )
            if result.returncode:
                errors.append(f"{script.relative_to(ROOT)}: {result.stderr.strip()}")

    launcher = ROOT / "bin/claude-orchestra"
    if launcher.is_file():
        text = launcher.read_text(encoding="utf-8")
        for required in (
            "ORCHESTRA_ROOT",
            "CLAUDE_CONFIG_DIR",
            "CLAUDE_CODE_SUBAGENT_MODEL",
            "CLAUDE_CODE_AUTO_MODE_MODEL",
            "CLAUDE_CODE_AUTO_MODE_SERVER",
            "ANTHROPIC_SMALL_FAST_MODEL",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL",
            "CLAUDE_CODE_DISABLE_AGENT_PROGRESS_SUMMARIES",
            "127.0.0.1:3425",
        ):
            if required not in text:
                errors.append(f"launcher missing isolation setting: {required}")

    codex_launcher = ROOT / "bin/codex-orchestra"
    if codex_launcher.is_file():
        codex_text = codex_launcher.read_text(encoding="utf-8")
        for required in (
            "ORCHESTRA_ROOT",
            "CODEX_HOME",
            "model_catalog.json",
            "approval_policy",
            "127.0.0.1:3425",
        ):
            if required not in codex_text:
                errors.append(f"codex launcher missing isolation setting: {required}")

    global_rules = ROOT / ".claude/CLAUDE.md"
    if not global_rules.is_file():
        errors.append("missing: .claude/CLAUDE.md")
    else:
        rules_text = global_rules.read_text(encoding="utf-8")
        for token in ("30", "LAUNCHED", "/worker", "CronCreate", "sleep"):
            if token not in rules_text:
                errors.append(f".claude/CLAUDE.md: missing long-task rule token {token}")

    worker_agent = ROOT / ".claude/agents/worker.md"
    if worker_agent.is_file() and "LAUNCHED" not in worker_agent.read_text(encoding="utf-8"):
        errors.append("worker.md: missing LAUNCHED status for >30m long-task release")

    valid_efforts = {"low", "medium", "high", "xhigh", "max", "ultra"}

    astra_agent = ROOT / ".claude/agents/astra-architect.md"
    if astra_agent.is_file():
        astra_fields = frontmatter(astra_agent)
        if astra_fields.get("effort") not in valid_efforts:
            errors.append("astra-architect.md: frontmatter effort must be one of low|medium|high|xhigh|max|ultra")
        astra_text = astra_agent.read_text(encoding="utf-8")
        for mode_token in ("MODE: ARCHITECTURE", "MODE: DIAGNOSIS", "MODE: CRITIQUE"):
            if mode_token not in astra_text:
                errors.append(f"astra-architect.md: missing contract section {mode_token}")

    reviewer_agent = ROOT / ".claude/agents/reviewer.md"
    if reviewer_agent.is_file():
        reviewer_fields = frontmatter(reviewer_agent)
        if reviewer_fields.get("effort") not in valid_efforts:
            errors.append("reviewer.md: frontmatter effort must be one of low|medium|high|xhigh|max|ultra")
        reviewer_text = reviewer_agent.read_text(encoding="utf-8")
        for token in ("MODE: DECOMPOSE", "MODE: REVIEW", "likelihood * severity >= 12"):
            if token not in reviewer_text:
                errors.append(f"reviewer.md: missing contract token {token}")

    critic_agent = ROOT / ".claude/agents/critic.md"
    if critic_agent.is_file():
        critic_fields = frontmatter(critic_agent)
        if critic_fields.get("effort") not in valid_efforts:
            errors.append("critic.md: frontmatter effort must be one of low|medium|high|xhigh|max|ultra")
        critic_text = critic_agent.read_text(encoding="utf-8")
        for token in ("MODE: PRE_SCOUT", "MODE: POST_AUDIT", "VERIFIED_DEFECT", "UNVERIFIED_LEAD", "Counterexample Pass"):
            if token not in critic_text:
                errors.append(f"critic.md: missing contract token {token}")

    smart_worker_agent = ROOT / ".claude/agents/smart-worker.md"
    if smart_worker_agent.is_file():
        smart_fields = frontmatter(smart_worker_agent)
        if smart_fields.get("effort") not in valid_efforts:
            errors.append("smart-worker.md: frontmatter effort must be one of low|medium|high|xhigh|max|ultra")
        if "Verify-or-Rebut" not in smart_worker_agent.read_text(encoding="utf-8"):
            errors.append("smart-worker.md: missing Verify-or-Rebut revision discipline")

    command_skill_sync = (
        ("astra", "astra-council", ("READ-ONLY CONSULTATION", "MODE:")),
        ("commlaude", "model-orchestra", ("MODE: ARCHITECTURE", "MODE: DIAGNOSIS", "likelihood * severity >= 12")),
        ("fast-delegate", "fast-delegate", ("MODE: DIAGNOSIS", "likelihood * severity >= 12")),
        ("reviewer", "reviewer-direct", ("MODE: REVIEW", "likelihood * severity >= 12")),
        ("smarter", "smart-worker-direct", ("allowed_files", "Verify-or-Rebut", "KILL_CANDIDATE")),
        ("critic", "critic-direct", ("MODE: PRE_SCOUT", "MODE: POST_AUDIT", "UNVERIFIED_LEAD", "VERIFIED_DEFECT", "Verify-or-Rebut", "KILL_CANDIDATE")),
    )
    for cmd_name, skill_dir, tokens in command_skill_sync:
        cmd_path = ROOT / ".claude/commands" / f"{cmd_name}.md"
        skill_path = ROOT / ".claude/skills" / skill_dir / "SKILL.md"
        if cmd_path.is_file() and skill_path.is_file():
            cmd_text = cmd_path.read_text(encoding="utf-8")
            skill_text = skill_path.read_text(encoding="utf-8")
            for token in tokens:
                if token not in cmd_text:
                    errors.append(f"{cmd_path.relative_to(ROOT)}: missing synced contract token {token!r}")
                if token not in skill_text:
                    errors.append(f"{skill_path.relative_to(ROOT)}: missing synced contract token {token!r}")

    portable_skill = ROOT / "skills/commlaude/SKILL.md"
    if portable_skill.is_file():
        try:
            portable_fields = frontmatter(portable_skill)
            if portable_fields.get("name") != "commlaude":
                errors.append("skills/commlaude/SKILL.md: name must be commlaude")
            if not portable_fields.get("description"):
                errors.append("skills/commlaude/SKILL.md: description is empty")
        except ValueError as error:
            errors.append(str(error))
        portable_text = portable_skill.read_text(encoding="utf-8")
        for token in (
            "ask_astra",
            "run_reviewer",
            "run_worker",
            "run_smart_worker",
            "run_critic",
            "check_job",
            "cancel_job",
            "commlaude-wait",
            "background",
            "effort",
            "diagnosis",
            "critique",
            "UNVERIFIED_LEAD",
            "VERIFIED_DEFECT",
            "Verify-or-Rebut",
            "KILL_CANDIDATE",
            "likelihood * severity >= 12",
            "antigravity-native.md",
            "antigravity-hybrid",
            "commlaude-agy",
        ):
            if token not in portable_text:
                errors.append(f"skills/commlaude/SKILL.md: missing contract token {token!r}")

    agy_ref = ROOT / "skills/commlaude/references/antigravity-native.md"
    if agy_ref.is_file():
        agy_ref_text = agy_ref.read_text(encoding="utf-8")
        for token in (
            "define_subagent",
            "invoke_subagent",
            "send_message",
            "manage_subagents",
            "EnableMCPTools: false",
            "EnableSubagentTools: false",
            'Model="inherit"',
            "git status",
            "astra-architect",
            "reviewer",
            "worker-scout",
            "smart-worker",
            "critic",
            "Hybrid Mode",
            "antigravity-hybrid",
            "work_cache/",
        ):
            if token not in agy_ref_text:
                errors.append(f"skills/commlaude/references/antigravity-native.md: missing token {token!r}")

    agy_skill = ROOT / "skills/commlaude-agy/SKILL.md"
    if agy_skill.is_file():
        try:
            agy_fields = frontmatter(agy_skill)
            if agy_fields.get("name") != "commlaude-agy":
                errors.append("skills/commlaude-agy/SKILL.md: name must be commlaude-agy")
            if not agy_fields.get("description"):
                errors.append("skills/commlaude-agy/SKILL.md: description is empty")
        except ValueError as error:
            errors.append(str(error))
        agy_skill_text = agy_skill.read_text(encoding="utf-8")
        for token in (
            "define_subagent",
            "invoke_subagent",
            "send_message",
            "manage_subagents",
            "EnableMCPTools: false",
            "EnableSubagentTools: false",
            'Model="inherit"',
            "antigravity-native.md",
            "../commlaude/SKILL.md",
        ):
            if token not in agy_skill_text:
                errors.append(f"skills/commlaude-agy/SKILL.md: missing contract token {token!r}")

    legacy_skill = ROOT / "integrations/antigravity/skills/commlaude/SKILL.md"
    if not legacy_skill.is_file():
        errors.append("missing compatibility link: integrations/antigravity/skills/commlaude/SKILL.md")
    elif portable_skill.is_file() and legacy_skill.resolve() != portable_skill.resolve():
        errors.append("integrations/antigravity/skills/commlaude/SKILL.md must resolve to skills/commlaude/SKILL.md")

    legacy_agy_skill = ROOT / "integrations/antigravity/skills/commlaude-agy/SKILL.md"
    if not legacy_agy_skill.is_file():
        errors.append("missing compatibility link: integrations/antigravity/skills/commlaude-agy/SKILL.md")
    elif agy_skill.is_file() and legacy_agy_skill.resolve() != agy_skill.resolve():
        errors.append("integrations/antigravity/skills/commlaude-agy/SKILL.md must resolve to skills/commlaude-agy/SKILL.md")

    if errors:
        print("Configuration verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print(f"OK: {len(REQUIRED)} required files, portable skill, agent routing, tool restrictions, and script syntax verified.")
    print(f"Portable skill: {portable_skill}")
    print(f"MCP server: {ROOT / 'bin/commlaude-mcp'}")
    print(f"Isolated config: {ROOT / '.claude'}")
    print("Live Magpie routing is checked separately by scripts/routing_smoke_test.sh.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
