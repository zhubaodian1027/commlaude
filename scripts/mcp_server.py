#!/usr/bin/env python3
"""Minimal stdlib-only stdio MCP server exposing commlaude's isolated subagents."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = Path(os.environ.get("COMMLAUDE_LAUNCHER", str(ROOT / "bin/claude-orchestra")))
AGENTS_DIR = ROOT / ".claude/agents"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_TIMEOUT = int(os.environ.get("COMMLAUDE_MCP_TIMEOUT", "600"))
DEFAULT_WRITE_PERM = os.environ.get("COMMLAUDE_MCP_PERMISSION_MODE", "auto")
READ_ONLY_DENY = ("Edit", "Write", "MultiEdit", "NotebookEdit")
STRICT_READ_ONLY_DENY = (*READ_ONLY_DENY, "Bash")
VALID_WRITE_PERMS = ("auto", "acceptEdits", "bypassPermissions")
VALID_ASTRA_MODES = ("architecture", "diagnosis", "critique")
VALID_CRITIC_MODES = ("post_audit", "pre_scout")
VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max")
MAX_WAIT_SECONDS = 120
MAX_LIST_LIMIT = 50
MAX_TAIL_CHARS = 16000
JOB_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class _JobHandle:
    def __init__(self, job_id: str, proc: subprocess.Popen[bytes], meta_path: Path) -> None:
        self.job_id = job_id
        self.proc = proc
        self.meta_path = meta_path
        self.done_event = threading.Event()
        self.canceled = threading.Event()
        self.result: dict[str, Any] | None = None


_JOBS_LOCK = threading.Lock()
_ACTIVE_JOBS: dict[str, _JobHandle] = {}


def _log_dir() -> Path:
    raw = os.environ.get("COMMLAUDE_LOG_DIR", "").strip()
    path = Path(raw).expanduser() if raw else (ROOT / "logs/jobs")
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(ts: str | None) -> float | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _read_tail(path: Path, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    text = _read_text_safe(path).strip()
    if len(text) <= max_chars:
        return text
    return text[-max_chars:]


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _pid_alive(pid: int | None) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _terminate_process_group(pid: int, pgid: int | None = None, proc: subprocess.Popen[bytes] | None = None) -> None:
    target_pgid = pgid if isinstance(pgid, int) and pgid > 0 else pid

    def _signal_group(sig: int) -> None:
        if hasattr(os, "killpg"):
            try:
                os.killpg(target_pgid, sig)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        if proc is not None:
            try:
                if sig == signal.SIGKILL:
                    proc.kill()
                else:
                    proc.terminate()
                return
            except OSError:
                pass
        try:
            os.kill(pid, sig)
        except OSError:
            pass

    _signal_group(signal.SIGTERM)
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if proc is not None:
            if proc.poll() is not None:
                return
        elif not _pid_alive(pid):
            return
        time.sleep(0.05)

    _signal_group(signal.SIGKILL)
    if proc is not None:
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass


def _load_agent_meta(agent: str) -> dict[str, str]:
    path = AGENTS_DIR / f"{agent}.md"
    if not path.is_file():
        return {}
    match = re.match(r"\A---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.DOTALL)
    if not match:
        return {}
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if not line or line.startswith((" ", "#")):
            continue
        key, sep, val = line.partition(":")
        if sep:
            meta[key.strip()] = val.strip()
    return meta


def _common_props(*, writable: bool = False) -> dict[str, Any]:
    props: dict[str, Any] = {
        "prompt": {"type": "string", "description": "Task or review prompt for the subagent."},
        "cwd": {"type": "string", "description": "Optional working directory (project root)."},
        "session_id": {"type": "string", "description": "Optional session_id from a prior call to --resume."},
        "timeout_seconds": {"type": "integer", "minimum": 10, "description": "Optional execution timeout in seconds."},
        "background": {
            "type": "boolean",
            "default": False,
            "description": (
                "If true, launch asynchronously and return immediately with job_id, pid, and log paths "
                "(avoids ~180s MCP client timeouts on long runs). Poll with check_job or stop with cancel_job."
            ),
        },
    }
    if writable:
        props["worktree"] = {
            "type": "boolean",
            "description": "Run the subagent in an isolated git worktree (--worktree).",
        }
        props["permission_mode"] = {
            "type": "string",
            "enum": list(VALID_WRITE_PERMS),
            "description": "Claude Code headless permission mode (default: auto).",
        }
    return props


TOOLS: list[dict[str, Any]] = [
    {
        "name": "ask_astra",
        "description": (
            "Invoke astra-architect (group/role-architect, strictly read-only + Web) "
            "for first-principles vs. pragmatic architectural blueprints, deep root-cause diagnosis, or critique. "
            "Supports mode ('architecture' default, 'diagnosis', 'critique'), "
            "effort ('low'..'max', default from astra-architect.md, i.e. 'xhigh'), and optional background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(),
                "mode": {
                    "type": "string",
                    "enum": list(VALID_ASTRA_MODES),
                    "default": "architecture",
                    "description": "Astra consultation mode: architecture (default), diagnosis, or critique.",
                },
                "effort": {
                    "type": "string",
                    "enum": list(VALID_EFFORTS),
                    "description": (
                        "Optional reasoning effort override (low, medium, high, xhigh, max); "
                        "overrides agent frontmatter default (xhigh). Note: if Magpie pins an explicit "
                        ":effort suffix on the upstream model ID, Magpie's suffix may take precedence "
                        "unless omitted in the group config."
                    ),
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "run_supervisor",
        "description": (
            "Invoke kimi-supervisor (group/role-supervisor, read-only + safe Bash verification). "
            "Defaults to MODE: REVIEW for standalone or pipeline review; pass mode='DECOMPOSE' for 02-tasks.json. "
            "Supports optional background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(),
                "mode": {
                    "type": "string",
                    "enum": ["REVIEW", "DECOMPOSE"],
                    "description": "Supervisor mode (default: REVIEW).",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "run_worker",
        "description": (
            "Invoke worker (group/role-worker-code) for scoped implementation, tests, docs, "
            "long-task launch/checks, or read-only scouting (mode='scout'). Supports optional background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(writable=True),
                "mode": {
                    "type": "string",
                    "enum": ["execution", "scout"],
                    "description": "Execution Mode (default) or strictly read-only Scout Mode.",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "run_smart_worker",
        "description": (
            "Invoke smart-worker (group/role-smart-worker, effort=high, read/write + Web) "
            "for deep paper reading, literature synthesis, research writing, and complex analysis. "
            "Pass background=true for tasks expected to exceed ~2 minutes, then poll with check_job."
        ),
        "inputSchema": {
            "type": "object",
            "properties": _common_props(writable=True),
            "required": ["prompt"],
        },
    },
    {
        "name": "run_critic",
        "description": (
            "Invoke critic (group/role-critic, effort=high, read-only + Web + read-only/ephemeral Bash) "
            "as smart-worker's adversarial research companion (isolated from astra-architect). "
            "Supports mode ('post_audit' default, 'pre_scout'), optional effort ('low'..'max'), and background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(),
                "mode": {
                    "type": "string",
                    "enum": list(VALID_CRITIC_MODES),
                    "default": "post_audit",
                    "description": "Critic workflow mode: post_audit (default) or pre_scout.",
                },
                "effort": {
                    "type": "string",
                    "enum": list(VALID_EFFORTS),
                    "description": (
                        "Optional reasoning effort override (low, medium, high, xhigh, max); "
                        "overrides agent frontmatter default (high)."
                    ),
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "check_job",
        "description": (
            "Inspect status, persisted logs, or completed result of any commlaude-mcp job (sync or background). "
            "Omit job_id to list recent jobs. Pass wait_seconds (0..120) to safely long-poll without hitting "
            "~180s MCP client timeouts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {
                    "type": "string",
                    "description": "Job ID returned by a prior call (omit to list recent jobs).",
                },
                "wait_seconds": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": MAX_WAIT_SECONDS,
                    "default": 0,
                    "description": "Optional seconds (0..120) to wait for a running job to finish before returning.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIST_LIMIT,
                    "default": 10,
                    "description": "When job_id is omitted, maximum number of recent jobs to list (default: 10).",
                },
                "tail_chars": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": MAX_TAIL_CHARS,
                    "default": 2000,
                    "description": "When a job is still running, max trailing stderr characters to include (default: 2000).",
                },
            },
        },
    },
    {
        "name": "cancel_job",
        "description": (
            "Terminate a running commlaude-mcp job by job_id (signals its entire process group) "
            "and record its canceled status in logs/jobs/."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {
                    "type": "string",
                    "description": "Job ID of the running job to cancel.",
                },
            },
            "required": ["job_id"],
        },
    },
]

TOOL_SPECS: dict[str, dict[str, Any]] = {
    "ask_astra": {"agent": "astra-architect", "default_model": "group/role-architect", "writable": False},
    "run_supervisor": {"agent": "kimi-supervisor", "default_model": "group/role-supervisor", "writable": False},
    "run_worker": {"agent": "worker", "default_model": "group/role-worker-code", "writable": True},
    "run_smart_worker": {"agent": "smart-worker", "default_model": "group/role-smart-worker", "writable": True},
    "run_critic": {"agent": "critic", "default_model": "group/role-critic", "writable": False},
}


def _parse_claude_json(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        candidate = line.strip()
        if not candidate.startswith("{"):
            continue
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict) and ("result" in parsed or parsed.get("type") == "result"):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def _validate_effort(args: dict[str, Any]) -> str | None:
    effort_arg = args.get("effort")
    if effort_arg is None:
        return None
    if not isinstance(effort_arg, str) or effort_arg not in VALID_EFFORTS:
        raise ValueError(f"`effort` must be one of {VALID_EFFORTS}.")
    return effort_arg


def _validate_background(args: dict[str, Any]) -> bool:
    bg = args.get("background", False)
    if not isinstance(bg, bool):
        raise ValueError("`background` must be a boolean.")
    return bg


def _validate_job_id(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("`job_id` must be a non-empty string.")
    job_id = raw.strip()
    if not JOB_ID_RE.match(job_id) or ".." in job_id:
        raise ValueError(f"Invalid `job_id`: {job_id!r}")
    return job_id


def _build_invocation(tool_name: str, args: dict[str, Any]) -> tuple[list[str], dict[str, str], str, Path, int, str]:
    spec = TOOL_SPECS[tool_name]
    agent = spec["agent"]
    meta = _load_agent_meta(agent)
    model = meta.get("model") or spec["default_model"]

    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("`prompt` must be a non-empty string.")

    cwd_arg = args.get("cwd")
    cwd = Path(cwd_arg).expanduser().resolve() if cwd_arg else Path.cwd()
    if not cwd.is_dir():
        raise ValueError(f"`cwd` is not an existing directory: {cwd}")

    timeout = args.get("timeout_seconds", DEFAULT_TIMEOUT)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 10:
        raise ValueError("`timeout_seconds` must be an integer >= 10.")

    session_id = args.get("session_id")
    if session_id is not None and (not isinstance(session_id, str) or not session_id.strip()):
        raise ValueError("`session_id` must be a non-empty string when provided.")

    effective_prompt = prompt
    disallowed: tuple[str, ...] = ()
    perm_mode = "auto"
    effort_override: str | None = None

    if tool_name == "ask_astra":
        mode = args.get("mode", "architecture")
        if not isinstance(mode, str) or mode not in VALID_ASTRA_MODES:
            raise ValueError(f"`mode` must be one of {VALID_ASTRA_MODES}.")
        effort_override = _validate_effort(args)
        disallowed = STRICT_READ_ONLY_DENY
        if not re.search(r"\bMODE:\s*(ARCHITECTURE|DIAGNOSIS|CRITIQUE)\b", effective_prompt, re.IGNORECASE):
            first_line = effective_prompt.lstrip().splitlines()[0] if effective_prompt.strip() else ""
            if "read-only consultation" in first_line.lower():
                effective_prompt = f"MODE: {mode.upper()}\n\n{effective_prompt}"
            else:
                effective_prompt = (
                    "READ-ONLY CONSULTATION — review and diagnosis only, no edits.\n"
                    f"MODE: {mode.upper()}\n\n{effective_prompt}"
                )
    elif tool_name == "run_supervisor":
        mode = args.get("mode", "REVIEW")
        if mode not in ("REVIEW", "DECOMPOSE"):
            raise ValueError("`mode` must be 'REVIEW' or 'DECOMPOSE'.")
        disallowed = READ_ONLY_DENY
        if not re.search(r"\bMODE:\s*(REVIEW|DECOMPOSE)\b", effective_prompt):
            effective_prompt = f"MODE: {mode}\n\n{effective_prompt}"
    elif tool_name == "run_worker":
        mode = args.get("mode", "execution")
        if mode not in ("execution", "scout"):
            raise ValueError("`mode` must be 'execution' or 'scout'.")
        if mode == "scout":
            disallowed = READ_ONLY_DENY
            if "scout mode" not in effective_prompt.lower():
                effective_prompt = f"Scout Mode (strictly read-only)\n\n{effective_prompt}"
        else:
            perm_mode = args.get("permission_mode", DEFAULT_WRITE_PERM)
    elif tool_name == "run_smart_worker":
        perm_mode = args.get("permission_mode", DEFAULT_WRITE_PERM)
    elif tool_name == "run_critic":
        mode = args.get("mode", "post_audit")
        if not isinstance(mode, str) or mode not in VALID_CRITIC_MODES:
            raise ValueError(f"`mode` must be one of {VALID_CRITIC_MODES}.")
        effort_override = _validate_effort(args)
        disallowed = READ_ONLY_DENY
        if not re.search(r"\bMODE:\s*(PRE_SCOUT|POST_AUDIT)\b", effective_prompt, re.IGNORECASE):
            effective_prompt = f"MODE: {mode.upper()}\n\n{effective_prompt}"

    if perm_mode not in VALID_WRITE_PERMS:
        raise ValueError(f"`permission_mode` must be one of {VALID_WRITE_PERMS}.")

    cmd = [
        str(LAUNCHER),
        "-p",
        "--agent",
        agent,
        "--output-format",
        "json",
        "--permission-mode",
        perm_mode,
        "--permission-prompts",
        "none",
    ]
    if disallowed:
        cmd.extend(["--disallowedTools", ",".join(disallowed)])
    if spec["writable"] and args.get("worktree") is True:
        cmd.append("--worktree")
    if session_id:
        cmd.extend(["--resume", session_id.strip()])

    env = os.environ.copy()
    env["ORCHESTRA_MAIN_MODEL"] = model
    effective_effort = effort_override or meta.get("effort")
    if effective_effort:
        env["ORCHESTRA_EFFORT"] = effective_effort

    return cmd, env, effective_prompt, cwd, timeout, model


def _format_completed_result(
    *,
    job_id: str,
    agent: str,
    model: str,
    effort: str | None,
    returncode: int | None,
    stdout_text: str,
    stderr_text: str,
    timed_out: bool = False,
    canceled: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Build (status, metadata_updates, mcp_result_dict)."""
    if canceled:
        tail = (stderr_text or stdout_text).strip()[-2000:]
        body = f"{agent} job {job_id} was canceled."
        if tail:
            body += f"\n\nLast output:\n{tail}"
        text = f"[commlaude-mcp]\njob_id: {job_id}\nstatus: canceled\nagent: {agent}\nmodel: {model}\n---\n{body}"
        updates = {"exit_code": returncode, "is_error": True, "error_summary": "canceled"}
        return "canceled", updates, {"content": [{"type": "text", "text": text}], "isError": True}

    if timed_out:
        tail = (stderr_text or stdout_text).strip()[-2000:]
        body = f"{agent} timed out after {timeout}s."
        if tail:
            body += f"\n\nLast stderr/stdout:\n{tail}"
        text = f"[commlaude-mcp]\njob_id: {job_id}\nstatus: timeout\nagent: {agent}\nmodel: {model}\n---\n{body}"
        updates = {"exit_code": returncode, "is_error": True, "error_summary": f"timed out after {timeout}s"}
        return "timeout", updates, {"content": [{"type": "text", "text": text}], "isError": True}

    payload = _parse_claude_json(stdout_text)
    if payload is None:
        detail = (stderr_text or stdout_text or f"exit code {returncode}").strip()
        summary = detail.splitlines()[-1][:240] if detail else f"exit code {returncode}"
        text = f"{agent} failed (exit {returncode}, job_id={job_id}):\n{detail[-4000:]}"
        updates = {"exit_code": returncode, "is_error": True, "error_summary": summary}
        return "error", updates, {"content": [{"type": "text", "text": text}], "isError": True}

    is_error = bool(payload.get("is_error")) or (returncode is not None and returncode != 0)
    session_id = str(payload.get("session_id") or "")
    duration_ms = payload.get("duration_ms", 0)
    num_turns = payload.get("num_turns", 0)
    denials = payload.get("permission_denials") or []

    header = [
        f"job_id: {job_id}",
        f"agent: {agent}",
        f"model: {model}",
        f"session_id: {session_id}",
        f"duration_ms: {duration_ms}",
        f"num_turns: {num_turns}",
    ]
    if effort:
        header.insert(3, f"effort: {effort}")
    if denials:
        header.append(f"permission_denials: {json.dumps(denials, ensure_ascii=False)}")
    body = str(payload.get("result") or "").strip()
    if is_error and not body and stderr_text.strip():
        body = stderr_text.strip()[-2000:]
    text = "[commlaude-mcp]\n" + "\n".join(header) + f"\n---\n{body}"
    status = "error" if is_error else "done"
    err_summary = (body.splitlines()[0][:240] if (is_error and body) else (f"exit code {returncode}" if is_error else ""))
    updates = {
        "exit_code": returncode,
        "is_error": is_error,
        "session_id": session_id,
        "duration_ms": duration_ms,
        "num_turns": num_turns,
        "permission_denials": denials,
        "error_summary": err_summary,
    }
    return status, updates, {"content": [{"type": "text", "text": text}], "isError": is_error}


def _new_job_id(agent: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe_agent = re.sub(r"[^A-Za-z0-9_-]+", "-", agent).strip("-") or "agent"
    return f"{ts}-{safe_agent}-{uuid.uuid4().hex[:6]}"


def _start_job(
    tool_name: str,
    cmd: list[str],
    env: dict[str, str],
    effective_prompt: str,
    cwd: Path,
    timeout: int,
    model: str,
    *,
    background: bool,
) -> tuple[_JobHandle, dict[str, Any]]:
    agent = TOOL_SPECS[tool_name]["agent"]
    effort = env.get("ORCHESTRA_EFFORT")
    perm_mode = cmd[cmd.index("--permission-mode") + 1] if "--permission-mode" in cmd else DEFAULT_WRITE_PERM

    log_dir = _log_dir()
    job_id = _new_job_id(agent)
    meta_path = log_dir / f"{job_id}.json"
    stdout_path = log_dir / f"{job_id}.stdout.log"
    stderr_path = log_dir / f"{job_id}.stderr.log"
    result_path = log_dir / f"{job_id}.result.txt"

    prompt_tmp = tempfile.TemporaryFile()
    prompt_tmp.write(effective_prompt.encode("utf-8"))
    prompt_tmp.seek(0)

    stdout_f = stdout_path.open("wb")
    stderr_f = stderr_path.open("wb")
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=prompt_tmp,
            stdout=stdout_f,
            stderr=stderr_f,
            cwd=str(cwd),
            env=env,
            start_new_session=True,
        )
    except Exception:
        prompt_tmp.close()
        stdout_f.close()
        stderr_f.close()
        for p in (stdout_path, stderr_path):
            try:
                p.unlink()
            except OSError:
                pass
        raise

    # Child inherits the file descriptors; close parent copies immediately.
    prompt_tmp.close()
    stdout_f.close()
    stderr_f.close()

    started_at = _utc_now()
    t0 = time.monotonic()
    pgid = proc.pid
    if hasattr(os, "getpgid"):
        try:
            pgid = os.getpgid(proc.pid)
        except OSError:
            pgid = proc.pid

    meta: dict[str, Any] = {
        "job_id": job_id,
        "tool": tool_name,
        "agent": agent,
        "model": model,
        "effort": effort or "",
        "cwd": str(cwd),
        "permission_mode": perm_mode,
        "timeout_seconds": timeout,
        "background": background,
        "pid": proc.pid,
        "pgid": pgid,
        "status": "running",
        "started_at": started_at,
        "finished_at": None,
        "elapsed_s": 0.0,
        "exit_code": None,
        "is_error": False,
        "session_id": "",
        "duration_ms": 0,
        "num_turns": 0,
        "permission_denials": [],
        "error_summary": "",
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "result_path": str(result_path),
    }
    _atomic_write_json(meta_path, meta)

    handle = _JobHandle(job_id, proc, meta_path)
    with _JOBS_LOCK:
        _ACTIVE_JOBS[job_id] = handle

    def _watch() -> None:
        timed_out = False
        returncode: int | None = None
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _terminate_process_group(proc.pid, pgid=pgid, proc=proc)
            returncode = proc.poll()

        canceled = handle.canceled.is_set()
        elapsed_s = round(time.monotonic() - t0, 2)
        stdout_text = _read_text_safe(stdout_path)
        stderr_text = _read_text_safe(stderr_path)
        status, updates, mcp_res = _format_completed_result(
            job_id=job_id,
            agent=agent,
            model=model,
            effort=effort,
            returncode=returncode,
            stdout_text=stdout_text,
            stderr_text=stderr_text,
            timed_out=timed_out and not canceled,
            canceled=canceled,
            timeout=timeout,
        )

        result_text = mcp_res["content"][0]["text"]
        try:
            result_path.write_text(result_text, encoding="utf-8")
            try:
                os.chmod(result_path, 0o600)
            except OSError:
                pass
        except OSError:
            pass

        final_meta = dict(meta)
        final_meta.update(updates)
        final_meta["status"] = status
        final_meta["finished_at"] = _utc_now()
        final_meta["elapsed_s"] = elapsed_s
        try:
            _atomic_write_json(meta_path, final_meta)
        except OSError:
            pass

        handle.result = mcp_res
        handle.done_event.set()
        with _JOBS_LOCK:
            _ACTIVE_JOBS.pop(job_id, None)

    watcher = threading.Thread(target=_watch, name=f"commlaude-job-{job_id}", daemon=background)
    watcher.start()
    return handle, meta


def _load_job_meta(job_id: str) -> tuple[Path, dict[str, Any]] | None:
    meta_path = _log_dir() / f"{job_id}.json"
    if not meta_path.is_file():
        return None
    try:
        parsed = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return meta_path, parsed
    except (OSError, json.JSONDecodeError):
        return None
    return None


def _reconcile_external_job(meta_path: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Reconcile a persisted 'running' job whose owning server process exited."""
    if meta.get("status") != "running":
        return meta
    job_id = str(meta.get("job_id") or "")
    with _JOBS_LOCK:
        if job_id in _ACTIVE_JOBS:
            return meta
    pid = meta.get("pid")
    if _pid_alive(pid):
        return meta

    stdout_path = Path(str(meta.get("stdout_path") or ""))
    stderr_path = Path(str(meta.get("stderr_path") or ""))
    result_path = Path(str(meta.get("result_path") or ""))
    stdout_text = _read_text_safe(stdout_path)
    stderr_text = _read_text_safe(stderr_path)
    started_ts = _parse_utc(meta.get("started_at"))
    elapsed_s = round(max(0.0, time.time() - started_ts), 2) if started_ts else meta.get("elapsed_s", 0.0)

    updated = dict(meta)
    updated["finished_at"] = _utc_now()
    updated["elapsed_s"] = elapsed_s

    payload = _parse_claude_json(stdout_text)
    if payload is not None:
        status, updates, mcp_res = _format_completed_result(
            job_id=job_id,
            agent=str(meta.get("agent") or "agent"),
            model=str(meta.get("model") or ""),
            effort=str(meta.get("effort") or "") or None,
            returncode=0 if not payload.get("is_error") else 1,
            stdout_text=stdout_text,
            stderr_text=stderr_text,
        )
        updated.update(updates)
        updated["status"] = status
        try:
            result_path.write_text(mcp_res["content"][0]["text"], encoding="utf-8")
        except OSError:
            pass
    else:
        tail = (stderr_text or stdout_text).strip()[-2000:]
        summary = tail.splitlines()[-1][:240] if tail else "process exited without final result"
        updated["status"] = "lost"
        updated["is_error"] = True
        updated["error_summary"] = summary
        lost_text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: lost\n"
            f"agent: {meta.get('agent', '')}\nmodel: {meta.get('model', '')}\n---\n"
            f"Process {pid} is no longer running and produced no final JSON result."
            + (f"\n\nLast output:\n{tail}" if tail else "")
        )
        try:
            result_path.write_text(lost_text, encoding="utf-8")
        except OSError:
            pass

    try:
        _atomic_write_json(meta_path, updated)
    except OSError:
        pass
    return updated


def _execute_check_job(args: dict[str, Any]) -> dict[str, Any]:
    job_id_raw = args.get("job_id")
    wait_seconds = args.get("wait_seconds", 0)
    if not isinstance(wait_seconds, int) or isinstance(wait_seconds, bool) or not (0 <= wait_seconds <= MAX_WAIT_SECONDS):
        return {
            "content": [{"type": "text", "text": f"Invalid arguments: `wait_seconds` must be an integer between 0 and {MAX_WAIT_SECONDS}."}],
            "isError": True,
        }
    tail_chars = args.get("tail_chars", 2000)
    if not isinstance(tail_chars, int) or isinstance(tail_chars, bool) or not (0 <= tail_chars <= MAX_TAIL_CHARS):
        return {
            "content": [{"type": "text", "text": f"Invalid arguments: `tail_chars` must be an integer between 0 and {MAX_TAIL_CHARS}."}],
            "isError": True,
        }

    if job_id_raw is None or (isinstance(job_id_raw, str) and not job_id_raw.strip()):
        limit = args.get("limit", 10)
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= MAX_LIST_LIMIT):
            return {
                "content": [{"type": "text", "text": f"Invalid arguments: `limit` must be an integer between 1 and {MAX_LIST_LIMIT}."}],
                "isError": True,
            }
        log_dir = _log_dir()
        entries: list[dict[str, Any]] = []
        for meta_path in sorted(log_dir.glob("*.json"), reverse=True):
            try:
                parsed = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(parsed, dict):
                    continue
                entries.append(_reconcile_external_job(meta_path, parsed))
            except (OSError, json.JSONDecodeError):
                continue
            if len(entries) >= limit:
                break
        if not entries:
            return {
                "content": [{"type": "text", "text": f"[commlaude-mcp]\nlog_dir: {log_dir}\n---\nNo jobs recorded yet."}],
                "isError": False,
            }
        lines = [
            f"[commlaude-mcp]\nlog_dir: {log_dir}\ncount: {len(entries)}\n---",
            "| job_id | status | agent | elapsed_s | pid | session_id | summary |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for item in entries:
            elapsed = item.get("elapsed_s", 0.0)
            if item.get("status") == "running":
                started_ts = _parse_utc(item.get("started_at"))
                if started_ts is not None:
                    elapsed = round(max(0.0, time.time() - started_ts), 1)
            summary = str(item.get("error_summary") or ("ok" if item.get("status") == "done" else "")).replace("|", "/")[:80]
            lines.append(
                f"| {item.get('job_id', '')} | {item.get('status', '')} | {item.get('agent', '')} "
                f"| {elapsed} | {item.get('pid', '')} | {str(item.get('session_id', ''))[:12]} | {summary} |"
            )
        return {"content": [{"type": "text", "text": "\n".join(lines)}], "isError": False}

    try:
        job_id = _validate_job_id(job_id_raw)
    except ValueError as exc:
        return {"content": [{"type": "text", "text": f"Invalid arguments: {exc}"}], "isError": True}

    loaded = _load_job_meta(job_id)
    if loaded is None:
        return {"content": [{"type": "text", "text": f"Unknown job_id: {job_id}"}], "isError": True}
    meta_path, meta = loaded

    if wait_seconds > 0 and meta.get("status") == "running":
        with _JOBS_LOCK:
            handle = _ACTIVE_JOBS.get(job_id)
        if handle is not None:
            handle.done_event.wait(timeout=wait_seconds)
        else:
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline:
                reloaded = _load_job_meta(job_id)
                if reloaded is None:
                    break
                meta_path, meta = reloaded
                if meta.get("status") != "running" or not _pid_alive(meta.get("pid")):
                    break
                time.sleep(0.25)
        reloaded = _load_job_meta(job_id)
        if reloaded is not None:
            meta_path, meta = reloaded

    meta = _reconcile_external_job(meta_path, meta)
    status = str(meta.get("status") or "unknown")
    stdout_path = Path(str(meta.get("stdout_path") or ""))
    stderr_path = Path(str(meta.get("stderr_path") or ""))
    result_path = Path(str(meta.get("result_path") or ""))

    if status == "running":
        started_ts = _parse_utc(meta.get("started_at"))
        elapsed_s = round(max(0.0, time.time() - started_ts), 1) if started_ts is not None else 0.0
        header = [
            f"job_id: {job_id}",
            f"status: running",
            f"pid: {meta.get('pid', '')}",
            f"agent: {meta.get('agent', '')}",
            f"model: {meta.get('model', '')}",
            f"cwd: {meta.get('cwd', '')}",
            f"elapsed_s: {elapsed_s}",
            f"timeout_seconds: {meta.get('timeout_seconds', '')}",
            f"stdout_bytes: {_file_size(stdout_path)}",
            f"stderr_bytes: {_file_size(stderr_path)}",
            f"meta_path: {meta_path}",
        ]
        if meta.get("effort"):
            header.insert(5, f"effort: {meta['effort']}")
        stderr_tail = _read_tail(stderr_path, tail_chars)
        body = "Still running."
        if stderr_tail:
            body += f"\n\nRecent stderr:\n{stderr_tail}"
        return {"content": [{"type": "text", "text": "[commlaude-mcp]\n" + "\n".join(header) + f"\n---\n{body}"}], "isError": False}

    saved = _read_text_safe(result_path).strip()
    if saved:
        prefix = f"status: {status}\njob_is_error: {str(bool(meta.get('is_error'))).lower()}\nelapsed_s: {meta.get('elapsed_s', 0.0)}\nmeta_path: {meta_path}\n"
        if saved.startswith("[commlaude-mcp]\n"):
            rest = saved[len("[commlaude-mcp]\n"):]
            if "\nstatus: " in f"\n{rest.split('---', 1)[0]}":
                prefix = f"job_is_error: {str(bool(meta.get('is_error'))).lower()}\nelapsed_s: {meta.get('elapsed_s', 0.0)}\nmeta_path: {meta_path}\n"
            text = "[commlaude-mcp]\n" + prefix + rest
        else:
            text = f"[commlaude-mcp]\njob_id: {job_id}\n{prefix}---\n{saved}"
        return {"content": [{"type": "text", "text": text}], "isError": False}

    text = (
        f"[commlaude-mcp]\njob_id: {job_id}\nstatus: {status}\n"
        f"job_is_error: {str(bool(meta.get('is_error'))).lower()}\n"
        f"elapsed_s: {meta.get('elapsed_s', 0.0)}\nmeta_path: {meta_path}\n---\n"
        f"{meta.get('error_summary') or 'No saved output.'}"
    )
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _execute_cancel_job(args: dict[str, Any]) -> dict[str, Any]:
    try:
        job_id = _validate_job_id(args.get("job_id"))
    except ValueError as exc:
        return {"content": [{"type": "text", "text": f"Invalid arguments: {exc}"}], "isError": True}

    loaded = _load_job_meta(job_id)
    if loaded is None:
        return {"content": [{"type": "text", "text": f"Unknown job_id: {job_id}"}], "isError": True}
    meta_path, meta = loaded

    with _JOBS_LOCK:
        handle = _ACTIVE_JOBS.get(job_id)

    if handle is not None:
        handle.canceled.set()
        _terminate_process_group(handle.proc.pid, pgid=meta.get("pgid"), proc=handle.proc)
        handle.done_event.wait(timeout=5.0)
        reloaded = _load_job_meta(job_id)
        final_meta = reloaded[1] if reloaded else meta
        text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: {final_meta.get('status', 'canceled')}\n"
            f"pid: {final_meta.get('pid', '')}\nmeta_path: {meta_path}\n---\nJob canceled."
        )
        return {"content": [{"type": "text", "text": text}], "isError": False}

    meta = _reconcile_external_job(meta_path, meta)
    if meta.get("status") != "running":
        text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: {meta.get('status')}\n"
            f"meta_path: {meta_path}\n---\nJob already finished with status `{meta.get('status')}`."
        )
        return {"content": [{"type": "text", "text": text}], "isError": False}

    pid = meta.get("pid")
    if isinstance(pid, int) and pid > 0:
        _terminate_process_group(pid, pgid=meta.get("pgid"))
    started_ts = _parse_utc(meta.get("started_at"))
    elapsed_s = round(max(0.0, time.time() - started_ts), 2) if started_ts else meta.get("elapsed_s", 0.0)
    updated = dict(meta)
    updated["status"] = "canceled"
    updated["is_error"] = True
    updated["error_summary"] = "canceled"
    updated["finished_at"] = _utc_now()
    updated["elapsed_s"] = elapsed_s
    _atomic_write_json(meta_path, updated)
    result_path = Path(str(updated.get("result_path") or ""))
    cancel_text = (
        f"[commlaude-mcp]\njob_id: {job_id}\nstatus: canceled\n"
        f"agent: {updated.get('agent', '')}\nmodel: {updated.get('model', '')}\n---\n"
        f"{updated.get('agent', 'job')} job {job_id} was canceled."
    )
    try:
        result_path.write_text(cancel_text, encoding="utf-8")
    except OSError:
        pass
    return {"content": [{"type": "text", "text": cancel_text}], "isError": False}


def execute_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "check_job":
        return _execute_check_job(args or {})
    if tool_name == "cancel_job":
        return _execute_cancel_job(args or {})
    if tool_name not in TOOL_SPECS:
        return {"content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}], "isError": True}
    try:
        background = _validate_background(args or {})
        cmd, env, effective_prompt, cwd, timeout, model = _build_invocation(tool_name, args or {})
    except ValueError as exc:
        return {"content": [{"type": "text", "text": f"Invalid arguments: {exc}"}], "isError": True}

    try:
        handle, meta = _start_job(
            tool_name,
            cmd,
            env,
            effective_prompt,
            cwd,
            timeout,
            model,
            background=background,
        )
    except OSError as exc:
        return {
            "content": [{"type": "text", "text": f"Failed to launch {LAUNCHER}: {exc}"}],
            "isError": True,
        }

    if background:
        header = [
            f"status: running",
            f"job_id: {meta['job_id']}",
            f"pid: {meta['pid']}",
            f"agent: {meta['agent']}",
            f"model: {meta['model']}",
            f"cwd: {meta['cwd']}",
            f"timeout_seconds: {meta['timeout_seconds']}",
            f"meta_path: {handle.meta_path}",
        ]
        if meta.get("effort"):
            header.insert(5, f"effort: {meta['effort']}")
        body = (
            f'Job launched in background. Poll with check_job(job_id="{meta["job_id"]}", wait_seconds=60) '
            f'or cancel with cancel_job(job_id="{meta["job_id"]}").'
        )
        return {"content": [{"type": "text", "text": "[commlaude-mcp]\n" + "\n".join(header) + f"\n---\n{body}"}], "isError": False}

    handle.done_event.wait()
    if handle.result is not None:
        return handle.result
    return {
        "content": [{"type": "text", "text": f"Job {meta['job_id']} finished without a result payload."}],
        "isError": True,
    }


def _read_message(stream: Any) -> tuple[dict[str, Any] | None, str]:
    while True:
        line = stream.readline()
        if not line:
            return None, "ndjson"
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(length)
            return json.loads(body.decode("utf-8")), "lsp"
        return json.loads(stripped.decode("utf-8")), "ndjson"


def _write_message(stream: Any, lock: threading.Lock, msg: dict[str, Any], framing: str) -> None:
    encoded = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with lock:
        try:
            if framing == "lsp":
                stream.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
            else:
                stream.write(encoded + b"\n")
            stream.flush()
        except (BrokenPipeError, OSError):
            pass


def _handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}
    if req_id is None:
        return None  # Notifications require no response.

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "commlaude-mcp", "version": "0.2.0"},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        result = execute_tool(str(params.get("name", "")), params.get("arguments") or {})
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve(stdin: Any = None, stdout: Any = None) -> int:
    in_stream = stdin or sys.stdin.buffer
    out_stream = stdout or sys.stdout.buffer
    lock = threading.Lock()
    threads: list[threading.Thread] = []

    while True:
        try:
            req, framing = _read_message(in_stream)
        except Exception as exc:  # noqa: BLE001
            _write_message(
                out_stream,
                lock,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
                "ndjson",
            )
            continue
        if req is None:
            break

        if req.get("method") == "tools/call" and req.get("id") is not None:
            def _run(message: dict[str, Any] = req, mode: str = framing) -> None:
                resp = _handle_request(message)
                if resp is not None:
                    _write_message(out_stream, lock, resp, mode)

            thread = threading.Thread(target=_run, daemon=False)
            thread.start()
            threads.append(thread)
        else:
            resp = _handle_request(req)
            if resp is not None:
                _write_message(out_stream, lock, resp, framing)

    for thread in threads:
        thread.join()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
