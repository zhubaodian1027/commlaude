#!/usr/bin/env python3
"""Minimal stdlib-only stdio MCP server exposing commlaude's isolated subagents (Codex CLI & Claude Code)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = Path(os.environ.get("COMMLAUDE_LAUNCHER", str(ROOT / "bin/claude-orchestra")))
CODEX_LAUNCHER = Path(os.environ.get("COMMLAUDE_CODEX_LAUNCHER", str(ROOT / "bin/codex-orchestra")))
AGENTS_DIR = ROOT / ".claude/agents"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_TIMEOUT = int(os.environ.get("COMMLAUDE_MCP_TIMEOUT", "900"))
DEFAULT_WRITE_PERM = os.environ.get("COMMLAUDE_MCP_PERMISSION_MODE", "auto")
READ_ONLY_DENY = ("Edit", "Write", "MultiEdit", "NotebookEdit")
STRICT_READ_ONLY_DENY = (*READ_ONLY_DENY, "Bash")
VALID_WRITE_PERMS = ("auto", "acceptEdits", "bypassPermissions")
VALID_HARNESSES = ("codex", "claude")
VALID_ASTRA_MODES = ("architecture", "diagnosis", "critique")
VALID_CRITIC_MODES = ("post_audit", "pre_scout")
VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
VALID_WEB_SEARCH_MODES = ("disabled", "cached", "live")
CODEX_RUNTIME_NOTES: dict[str, str] = {
    "ask_astra": (
        "[Codex Runtime Note] You are running inside a kernel-enforced read-only OS sandbox. "
        "Use read-only shell commands (e.g. rg, sed, nl, git status/diff/log) to inspect files directly; "
        "never attempt to modify files."
    ),
    "run_reviewer": (
        "[Codex Runtime Note] You are running inside a kernel-enforced read-only OS sandbox. "
        "Inspect code and run read-only verification/test commands without writing to the workspace."
    ),
    "run_critic": (
        "[Codex Runtime Note] You are running inside a kernel-enforced read-only OS sandbox. "
        "Inspect files via read-only shell commands and run counterexamples inline in memory "
        "(e.g. python3 -c '...') without modifying repository or deliverable files."
    ),
}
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
    path = (Path(raw).expanduser() if raw else (ROOT / "logs/jobs")).resolve()
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _resolve_artifact_path(meta_path: Path, raw: Any) -> Path:
    text = str(raw or "").strip()
    if not text:
        return Path("")
    candidate = Path(text)
    if candidate.is_absolute():
        return candidate
    in_meta_dir = meta_path.parent / candidate.name
    if in_meta_dir.exists() or not candidate.exists():
        return in_meta_dir
    return candidate.resolve()


@contextlib.contextmanager
def _job_registry_lock(log_dir: Path) -> Iterator[None]:
    if fcntl is None:
        yield
        return
    lock_path = log_dir / ".jobs.lock"
    fh = None
    try:
        fh = lock_path.open("a+", encoding="utf-8")
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except OSError:
        if fh is not None:
            fh.close()
            fh = None
    try:
        yield
    finally:
        if fh is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            fh.close()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(ts: str | None) -> float | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _atomic_write_text(path: Path, payload: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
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


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, payload)


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _read_tail(path: Path, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            if size <= 0:
                return ""
            chunk_bytes = min(size, max(max_chars * 4 + 4096, 8192))
            fh.seek(size - chunk_bytes)
            raw = fh.read(chunk_bytes)
    except OSError:
        return ""
    text = raw.decode("utf-8", errors="replace").strip()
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


def _pgid_alive(pgid: int | None) -> bool:
    if not isinstance(pgid, int) or pgid <= 0:
        return False
    if not hasattr(os, "killpg"):
        return _pid_alive(pgid)
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _process_identity(pid: int | None) -> str | None:
    """Return a start-time-bound identity token for `pid`, or None if unavailable."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.is_file():
        try:
            raw = proc_stat.read_text(encoding="utf-8", errors="replace")
            rparen = raw.rfind(")")
            if rparen != -1:
                fields = raw[rparen + 2 :].split()
                if len(fields) > 19:
                    return f"proc:{fields[2]}:{fields[19]}"
        except OSError:
            return None
    try:
        res = subprocess.run(
            ["ps", "-o", "pgid=,lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    normalized = " ".join(res.stdout.strip().split())
    return f"ps:{normalized}" if normalized else None


def _pid_matches(
    pid: int | None,
    expected_identity: Any,
    *,
    require_identity: bool = False,
) -> bool:
    if not _pid_alive(pid):
        return False
    expected = str(expected_identity or "").strip()
    if not expected:
        return not require_identity
    actual = _process_identity(pid)
    if actual is None:
        if require_identity:
            return False
        # Re-check liveness: if still alive and `ps` failed (e.g. sandboxed), keep conservative.
        return _pid_alive(pid)
    return actual == expected


def _terminate_process_group(
    pid: int,
    pgid: int | None = None,
    proc: subprocess.Popen[bytes] | None = None,
) -> tuple[bool, str | None]:
    target_pgid = pgid if isinstance(pgid, int) and pgid > 0 else pid

    def _signal_group(sig: int) -> str | None:
        if hasattr(os, "killpg"):
            try:
                os.killpg(target_pgid, sig)
                return None
            except ProcessLookupError:
                return None
            except PermissionError as exc:
                return f"Permission denied signaling process group {target_pgid}: {exc}"
            except OSError:
                pass
        if proc is not None:
            try:
                if sig == signal.SIGKILL:
                    proc.kill()
                else:
                    proc.terminate()
                return None
            except ProcessLookupError:
                return None
            except PermissionError as exc:
                return f"Permission denied signaling process {pid}: {exc}"
            except OSError:
                pass
        try:
            os.kill(pid, sig)
            return None
        except ProcessLookupError:
            return None
        except PermissionError as exc:
            return f"Permission denied signaling process {pid}: {exc}"
        except OSError as exc:
            return str(exc)

    def _group_drained() -> bool:
        if proc is not None and proc.poll() is None:
            return False
        if hasattr(os, "killpg"):
            return not _pgid_alive(target_pgid)
        return not _pid_alive(pid)

    err = _signal_group(signal.SIGTERM)
    if err is not None:
        return False, err

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if _group_drained():
            return True, None
        time.sleep(0.05)

    err = _signal_group(signal.SIGKILL)
    if err is not None:
        return False, err

    kill_deadline = time.monotonic() + 2.0
    if proc is not None:
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
    while time.monotonic() < kill_deadline:
        if _group_drained():
            return True, None
        time.sleep(0.05)

    if _group_drained():
        return True, None
    return False, f"Process group {target_pgid} did not terminate after SIGKILL."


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


def _load_agent_body(agent: str) -> str:
    path = AGENTS_DIR / f"{agent}.md"
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    stripped = re.sub(r"\A---\n.*?\n---\n*", "", text, count=1, flags=re.DOTALL)
    return stripped.strip()


def _common_props(*, writable: bool = False, default_harness: str = "codex") -> dict[str, Any]:
    props: dict[str, Any] = {
        "prompt": {"type": "string", "description": "Task or review prompt for the subagent."},
        "cwd": {"type": "string", "description": "Optional working directory (project root)."},
        "session_id": {"type": "string", "description": "Optional session_id from a prior call to resume."},
        "timeout_seconds": {"type": "integer", "minimum": 10, "description": "Optional execution timeout in seconds."},
        "harness": {
            "type": "string",
            "enum": list(VALID_HARNESSES),
            "description": (
                f"Optional runtime harness override: 'codex' or 'claude' (default: '{default_harness}'). "
                "Can also be overridden via COMMLAUDE_HARNESS or COMMLAUDE_HARNESS_<TOOL>."
            ),
        },
        "web_search": {
            "type": "string",
            "enum": list(VALID_WEB_SEARCH_MODES),
            "description": (
                "Optional web search mode override: 'disabled', 'cached', or 'live' "
                "(defaults to role policy: 'live' for ask_astra/run_smart_worker/run_critic, "
                "'disabled' for run_reviewer/run_worker). Pass 'disabled' on local-only or "
                "session_id revision runs to prevent runaway web fetches; on Claude harness, "
                "'disabled' disallows WebSearch and WebFetch."
            ),
        },
        "background": {
            "type": "boolean",
            "default": False,
            "description": (
                "If true, launch asynchronously and return immediately with job_id, pid, wait_cmd, and log paths "
                "(avoids ~180s MCP client timeouts and lets hosts wait via bin/commlaude-wait without LLM polling). "
                "Inspect with check_job or stop with cancel_job."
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
            "description": (
                "Headless permission mode (default: auto; for Codex harness maps 'bypassPermissions' "
                "to danger-full-access and others to workspace-write)."
            ),
        }
    return props


TOOLS: list[dict[str, Any]] = [
    {
        "name": "ask_astra",
        "description": (
            "Invoke astra-architect (group/role-architect, default harness: codex read-only + Web) "
            "for first-principles vs. pragmatic architectural blueprints, deep root-cause diagnosis, or critique. "
            "Supports mode ('architecture' default, 'diagnosis', 'critique'), "
            "effort ('low'..'ultra', default from astra-architect.md, i.e. 'xhigh'), optional harness override, and background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(default_harness="codex"),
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
                        "Optional reasoning effort override (low, medium, high, xhigh, max, ultra); "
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
        "name": "run_reviewer",
        "description": (
            "Invoke reviewer (group/role-reviewer, effort=high, default harness: codex read-only + verification). "
            "Defaults to MODE: REVIEW for standalone or pipeline review; pass mode='DECOMPOSE' for 02-tasks.json. "
            "Supports optional effort ('low'..'ultra', overrides reviewer.md default 'high'), harness override, and background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(default_harness="codex"),
                "mode": {
                    "type": "string",
                    "enum": ["REVIEW", "DECOMPOSE"],
                    "description": "Reviewer mode (default: REVIEW).",
                },
                "effort": {
                    "type": "string",
                    "enum": list(VALID_EFFORTS),
                    "description": (
                        "Optional reasoning effort override (low, medium, high, xhigh, max, ultra); "
                        "overrides agent frontmatter default (high)."
                    ),
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "run_worker",
        "description": (
            "Invoke worker (group/role-worker-code, default harness: claude) for scoped implementation, tests, docs, "
            "long-task launch/checks, or read-only scouting (mode='scout'). Supports optional harness='codex' and background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(writable=True, default_harness="claude"),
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
            "Invoke smart-worker (group/role-smart-worker, effort=medium, default harness: codex workspace-write + Web) "
            "for deep paper reading, literature synthesis, research writing, and complex analysis. "
            "Supports optional effort ('low'..'ultra', overrides smart-worker.md default 'medium'), harness='claude' for dynamic local image reading, and background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(writable=True, default_harness="codex"),
                "effort": {
                    "type": "string",
                    "enum": list(VALID_EFFORTS),
                    "description": (
                        "Optional reasoning effort override (low, medium, high, xhigh, max, ultra); "
                        "overrides agent frontmatter default (medium)."
                    ),
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "run_critic",
        "description": (
            "Invoke critic (group/role-critic, effort=high, default harness: codex read-only + Web + inline Bash) "
            "as smart-worker's adversarial research companion (isolated from astra-architect). "
            "Supports mode ('post_audit' default, 'pre_scout'), optional effort ('low'..'ultra', overrides critic.md default 'high'), harness override, and background=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **_common_props(default_harness="codex"),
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
                        "Optional reasoning effort override (low, medium, high, xhigh, max, ultra); "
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
    "ask_astra": {
        "agent": "astra-architect",
        "default_model": "group/role-architect",
        "writable": False,
        "default_harness": "codex",
        "codex_web_search": "live",
    },
    "run_reviewer": {
        "agent": "reviewer",
        "default_model": "group/role-reviewer",
        "writable": False,
        "default_harness": "codex",
        "codex_web_search": "disabled",
    },
    "run_worker": {
        "agent": "worker",
        "default_model": "group/role-worker-code",
        "writable": True,
        "default_harness": "claude",
        "codex_web_search": "disabled",
    },
    "run_smart_worker": {
        "agent": "smart-worker",
        "default_model": "group/role-smart-worker",
        "writable": True,
        "default_harness": "codex",
        "codex_web_search": "live",
    },
    "run_critic": {
        "agent": "critic",
        "default_model": "group/role-critic",
        "writable": False,
        "default_harness": "codex",
        "codex_web_search": "live",
    },
}
TOOL_ALIASES: dict[str, str] = {
    "run_supervisor": "run_reviewer",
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


def _parse_codex_jsonl(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    session_id = ""
    num_turns = 0
    messages: list[str] = []
    errors: list[str] = []
    is_error = False
    usage: dict[str, int] = {}
    has_terminal_or_msg = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        ev_type = ev.get("type")
        if ev_type == "thread.started":
            tid = ev.get("thread_id")
            if isinstance(tid, str) and tid:
                session_id = tid
        elif ev_type == "turn.started":
            num_turns += 1
        elif ev_type == "item.completed":
            item = ev.get("item")
            if isinstance(item, dict):
                item_type = item.get("type")
                if item_type == "agent_message":
                    msg_text = str(item.get("text") or "").strip()
                    if msg_text:
                        messages.append(msg_text)
                        has_terminal_or_msg = True
                elif item_type == "error":
                    # Non-fatal item warnings (e.g. metadata notices) are recorded as fallback only.
                    item_msg = str(item.get("message") or "").strip()
                    if item_msg and "Model metadata for" not in item_msg:
                        errors.append(item_msg)
        elif ev_type == "turn.completed":
            has_terminal_or_msg = True
            turn_usage = ev.get("usage")
            if isinstance(turn_usage, dict):
                for key in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"):
                    val = turn_usage.get(key)
                    if isinstance(val, int) and not isinstance(val, bool):
                        usage[key] = usage.get(key, 0) + val
        elif ev_type == "turn.failed":
            has_terminal_or_msg = True
            is_error = True
            err_obj = ev.get("error")
            if isinstance(err_obj, dict):
                msg = str(err_obj.get("message") or "").strip()
                if msg:
                    errors.append(msg)
        elif ev_type == "error":
            msg = str(ev.get("message") or "").strip()
            if msg and re.match(r"^reconnecting\b", msg, re.IGNORECASE):
                # Transient Codex WebSocket reconnect progress notice; only fail if the turn fails or never completes.
                continue
            has_terminal_or_msg = True
            is_error = True
            if msg:
                errors.append(msg)

    if not has_terminal_or_msg:
        return None

    result_text = messages[-1] if messages else ("\n".join(dict.fromkeys(errors)).strip() if errors else "")
    return {
        "type": "result",
        "is_error": is_error,
        "session_id": session_id,
        "duration_ms": 0,
        "num_turns": num_turns,
        "permission_denials": [],
        "usage": usage,
        "result": result_text,
    }


def _resolve_harness(tool_name: str, args: dict[str, Any]) -> str:
    arg_val = args.get("harness")
    if arg_val is not None:
        if not isinstance(arg_val, str) or arg_val.strip().lower() not in VALID_HARNESSES:
            raise ValueError(f"`harness` must be one of {VALID_HARNESSES}.")
        return arg_val.strip().lower()

    role_env_key = f"COMMLAUDE_HARNESS_{tool_name.upper()}"
    for env_key in (role_env_key, "COMMLAUDE_HARNESS"):
        raw = os.environ.get(env_key, "").strip().lower()
        if raw:
            if raw not in VALID_HARNESSES:
                raise ValueError(f"{env_key} must be one of {VALID_HARNESSES}, got {raw!r}.")
            return raw

    return str(TOOL_SPECS[tool_name].get("default_harness", "claude"))


def _validate_effort(args: dict[str, Any]) -> str | None:
    effort_arg = args.get("effort")
    if effort_arg is None:
        return None
    if not isinstance(effort_arg, str) or effort_arg not in VALID_EFFORTS:
        raise ValueError(f"`effort` must be one of {VALID_EFFORTS}.")
    return effort_arg


def _resolve_web_search(tool_name: str, args: dict[str, Any]) -> tuple[str, bool]:
    ws_arg = args.get("web_search")
    if ws_arg is None:
        return str(TOOL_SPECS[tool_name].get("codex_web_search", "disabled")), False
    if not isinstance(ws_arg, str) or ws_arg.strip().lower() not in VALID_WEB_SEARCH_MODES:
        raise ValueError(f"`web_search` must be one of {VALID_WEB_SEARCH_MODES}.")
    return ws_arg.strip().lower(), True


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
    elif tool_name == "run_reviewer":
        mode = args.get("mode", "REVIEW")
        if mode not in ("REVIEW", "DECOMPOSE"):
            raise ValueError("`mode` must be 'REVIEW' or 'DECOMPOSE'.")
        effort_override = _validate_effort(args)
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
        effort_override = _validate_effort(args)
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

    harness = _resolve_harness(tool_name, args)
    web_search, web_search_explicit = _resolve_web_search(tool_name, args)
    effective_effort = effort_override or meta.get("effort")
    env = os.environ.copy()
    env["ORCHESTRA_MAIN_MODEL"] = model
    env["COMMLAUDE_ACTIVE_HARNESS"] = harness
    if effective_effort:
        env["ORCHESTRA_EFFORT"] = effective_effort

    if harness == "codex":
        is_read_only = (not spec["writable"]) or (tool_name == "run_worker" and args.get("mode", "execution") == "scout")
        if is_read_only:
            sandbox = "read-only"
        elif perm_mode == "bypassPermissions":
            sandbox = "danger-full-access"
        else:
            sandbox = "workspace-write"

        if session_id:
            cmd = [
                str(CODEX_LAUNCHER),
                "exec",
                "-s",
                sandbox,
                "resume",
                "-m",
                model,
                "--skip-git-repo-check",
                "--json",
                "-c",
                'approval_policy="never"',
                "-c",
                f'web_search="{web_search}"',
            ]
            if effective_effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effective_effort}"'])
            if spec["writable"] and args.get("worktree") is True:
                cmd.append("--worktree")
            cmd.extend([session_id.strip(), "-"])
        else:
            dev_instructions = _load_agent_body(agent)
            runtime_note = CODEX_RUNTIME_NOTES.get(tool_name)
            if runtime_note:
                dev_instructions = f"{dev_instructions}\n\n{runtime_note}" if dev_instructions else runtime_note
            cmd = [
                str(CODEX_LAUNCHER),
                "exec",
                "-m",
                model,
                "-s",
                sandbox,
                "--skip-git-repo-check",
                "--json",
                "-c",
                'approval_policy="never"',
                "-c",
                f'web_search="{web_search}"',
            ]
            if effective_effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effective_effort}"'])
            if dev_instructions:
                cmd.extend(["-c", f"developer_instructions={json.dumps(dev_instructions, ensure_ascii=False)}"])
            if spec["writable"] and args.get("worktree") is True:
                cmd.append("--worktree")
            cmd.append("-")
    else:
        if web_search_explicit and web_search == "disabled":
            disallowed = tuple(dict.fromkeys((*disallowed, "WebSearch", "WebFetch")))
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
    harness: str = "claude",
    elapsed_s: float | None = None,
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
        text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: canceled\nharness: {harness}\n"
            f"agent: {agent}\nmodel: {model}\n---\n{body}"
        )
        updates = {"exit_code": returncode, "is_error": True, "error_summary": "canceled"}
        return "canceled", updates, {"content": [{"type": "text", "text": text}], "isError": True}

    if timed_out:
        tail = (stderr_text or stdout_text).strip()[-2000:]
        body = f"{agent} timed out after {timeout}s."
        if tail:
            body += f"\n\nLast stderr/stdout:\n{tail}"
        text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: timeout\nharness: {harness}\n"
            f"agent: {agent}\nmodel: {model}\n---\n{body}"
        )
        updates = {"exit_code": returncode, "is_error": True, "error_summary": f"timed out after {timeout}s"}
        return "timeout", updates, {"content": [{"type": "text", "text": text}], "isError": True}

    payload = _parse_codex_jsonl(stdout_text) if harness == "codex" else _parse_claude_json(stdout_text)
    if payload is None:
        detail = (stderr_text or stdout_text or f"exit code {returncode}").strip()
        summary = detail.splitlines()[-1][:240] if detail else f"exit code {returncode}"
        text = f"{agent} failed (exit {returncode}, job_id={job_id}, harness={harness}):\n{detail[-4000:]}"
        updates = {"exit_code": returncode, "is_error": True, "error_summary": summary}
        return "error", updates, {"content": [{"type": "text", "text": text}], "isError": True}

    is_error = bool(payload.get("is_error")) or (returncode is not None and returncode != 0)
    session_id = str(payload.get("session_id") or "")
    duration_ms = payload.get("duration_ms", 0)
    if not duration_ms and elapsed_s is not None:
        duration_ms = int(round(elapsed_s * 1000))
    num_turns = payload.get("num_turns", 0)
    denials = payload.get("permission_denials") or []
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}

    header = [
        f"job_id: {job_id}",
        f"harness: {harness}",
        f"agent: {agent}",
        f"model: {model}",
        f"session_id: {session_id}",
        f"duration_ms: {duration_ms}",
        f"num_turns: {num_turns}",
    ]
    if effort:
        header.insert(4, f"effort: {effort}")
    if usage:
        tok_parts = []
        for label, key in (("in", "input_tokens"), ("cached", "cached_input_tokens"), ("out", "output_tokens"), ("reasoning", "reasoning_output_tokens")):
            if key in usage:
                tok_parts.append(f"{label}={usage[key]}")
        if tok_parts:
            header.append("tokens: " + " ".join(tok_parts))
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
        "usage": usage,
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
    harness = env.get("COMMLAUDE_ACTIVE_HARNESS") or str(TOOL_SPECS[tool_name].get("default_harness", "claude"))
    effort = env.get("ORCHESTRA_EFFORT")
    if harness == "codex":
        perm_mode = cmd[cmd.index("-s") + 1] if "-s" in cmd else "resume"
    else:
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
    proc_identity = _process_identity(proc.pid) or ""
    owner_pid = os.getpid()
    owner_identity = _process_identity(owner_pid) or ""

    meta: dict[str, Any] = {
        "job_id": job_id,
        "tool": tool_name,
        "harness": harness,
        "agent": agent,
        "model": model,
        "effort": effort or "",
        "cwd": str(cwd),
        "permission_mode": perm_mode,
        "timeout_seconds": timeout,
        "background": background,
        "pid": proc.pid,
        "pgid": pgid,
        "proc_identity": proc_identity,
        "owner_pid": owner_pid,
        "owner_identity": owner_identity,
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
    try:
        _atomic_write_json(meta_path, meta)
    except Exception:
        _terminate_process_group(proc.pid, pgid=pgid, proc=proc)
        raise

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
            harness=harness,
            elapsed_s=elapsed_s,
            timed_out=timed_out and not canceled,
            canceled=canceled,
            timeout=timeout,
        )

        result_text = mcp_res["content"][0]["text"]
        final_meta = dict(meta)
        final_meta.update(updates)
        final_meta["status"] = status
        final_meta["finished_at"] = _utc_now()
        final_meta["elapsed_s"] = elapsed_s
        with _job_registry_lock(log_dir):
            try:
                _atomic_write_text(result_path, result_text)
            except OSError:
                pass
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


def _reconcile_external_job(
    meta_path: Path,
    meta: dict[str, Any],
    *,
    persist: bool = True,
) -> dict[str, Any]:
    """Reconcile a persisted 'running' job whose owning server process exited."""
    if meta.get("status") != "running":
        return meta
    job_id = str(meta.get("job_id") or "")
    with _JOBS_LOCK:
        if job_id in _ACTIVE_JOBS:
            return meta

    def _compute(current: dict[str, Any]) -> tuple[dict[str, Any], str]:
        stdout_path = _resolve_artifact_path(meta_path, current.get("stdout_path"))
        stderr_path = _resolve_artifact_path(meta_path, current.get("stderr_path"))
        stdout_text = _read_text_safe(stdout_path)
        stderr_text = _read_text_safe(stderr_path)
        started_ts = _parse_utc(current.get("started_at"))
        elapsed_s = round(max(0.0, time.time() - started_ts), 2) if started_ts else current.get("elapsed_s", 0.0)

        updated = dict(current)
        updated["finished_at"] = _utc_now()
        updated["elapsed_s"] = elapsed_s

        recorded_harness = str(current.get("harness") or "").strip().lower()
        if recorded_harness == "codex":
            payload = _parse_codex_jsonl(stdout_text)
            detected_harness = "codex"
        elif recorded_harness == "claude":
            payload = _parse_claude_json(stdout_text)
            detected_harness = "claude"
        else:
            payload = _parse_claude_json(stdout_text)
            detected_harness = "claude"
            if payload is None:
                payload = _parse_codex_jsonl(stdout_text)
                if payload is not None:
                    detected_harness = "codex"
        if payload is not None:
            status, updates, mcp_res = _format_completed_result(
                job_id=job_id,
                agent=str(current.get("agent") or "agent"),
                model=str(current.get("model") or ""),
                effort=str(current.get("effort") or "") or None,
                returncode=0 if not payload.get("is_error") else 1,
                stdout_text=stdout_text,
                stderr_text=stderr_text,
                harness=detected_harness,
                elapsed_s=elapsed_s,
            )
            updated.update(updates)
            updated["status"] = status
            return updated, mcp_res["content"][0]["text"]

        tail = (stderr_text or stdout_text).strip()[-2000:]
        summary = tail.splitlines()[-1][:240] if tail else "process exited without final result"
        updated["status"] = "lost"
        updated["is_error"] = True
        updated["error_summary"] = summary
        lost_text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: lost\n"
            f"agent: {current.get('agent', '')}\nmodel: {current.get('model', '')}\n---\n"
            f"Process {current.get('pid')} is no longer running and produced no final JSON result."
            + (f"\n\nLast output:\n{tail}" if tail else "")
        )
        return updated, lost_text

    if not persist:
        if _pid_matches(meta.get("pid"), meta.get("proc_identity")):
            return meta
        updated, _ = _compute(meta)
        return updated

    with _job_registry_lock(meta_path.parent):
        try:
            fresh = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(fresh, dict):
                meta = fresh
        except (OSError, json.JSONDecodeError):
            pass
        if meta.get("status") != "running":
            return meta
        if _pid_matches(meta.get("pid"), meta.get("proc_identity")):
            return meta

        updated, result_text = _compute(meta)
        result_path = _resolve_artifact_path(meta_path, updated.get("result_path"))
        try:
            _atomic_write_text(result_path, result_text)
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
                if meta.get("status") != "running" or not _pid_matches(meta.get("pid"), meta.get("proc_identity")):
                    break
                time.sleep(0.25)
        reloaded = _load_job_meta(job_id)
        if reloaded is not None:
            meta_path, meta = reloaded

    meta = _reconcile_external_job(meta_path, meta)
    status = str(meta.get("status") or "unknown")
    stdout_path = _resolve_artifact_path(meta_path, meta.get("stdout_path"))
    stderr_path = _resolve_artifact_path(meta_path, meta.get("stderr_path"))
    result_path = _resolve_artifact_path(meta_path, meta.get("result_path"))

    if status == "running":
        started_ts = _parse_utc(meta.get("started_at"))
        elapsed_s = round(max(0.0, time.time() - started_ts), 1) if started_ts is not None else 0.0
        header = [
            f"job_id: {job_id}",
            f"status: running",
            f"pid: {meta.get('pid', '')}",
            f"harness: {meta.get('harness', 'claude')}",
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
            header.insert(6, f"effort: {meta['effort']}")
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
        terminated, term_err = _terminate_process_group(handle.proc.pid, pgid=meta.get("pgid"), proc=handle.proc)
        handle.done_event.wait(timeout=5.0)
        reloaded = _load_job_meta(job_id)
        final_meta = reloaded[1] if reloaded else meta
        if not terminated and term_err:
            text = (
                f"[commlaude-mcp]\njob_id: {job_id}\nstatus: {final_meta.get('status', 'running')}\n"
                f"pid: {final_meta.get('pid', '')}\nmeta_path: {meta_path}\n---\nFailed to cancel job: {term_err}"
            )
            return {"content": [{"type": "text", "text": text}], "isError": True}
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
    if not _pid_matches(pid, meta.get("proc_identity"), require_identity=True):
        text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: {meta.get('status')}\n"
            f"pid: {pid}\nmeta_path: {meta_path}\n---\n"
            "Refused external cancellation: process start identity could not be verified "
            "(legacy job record without proc_identity or PID may have been reused)."
        )
        return {"content": [{"type": "text", "text": text}], "isError": True}

    terminated, term_err = _terminate_process_group(int(pid), pgid=meta.get("pgid"))
    if not terminated:
        text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: running\n"
            f"pid: {pid}\nmeta_path: {meta_path}\n---\n"
            f"Failed to terminate job process group: {term_err or 'process still alive'}"
        )
        return {"content": [{"type": "text", "text": text}], "isError": True}

    with _job_registry_lock(meta_path.parent):
        reloaded = _load_job_meta(job_id)
        if reloaded is not None:
            meta_path, meta = reloaded
        if meta.get("status") != "running":
            text = (
                f"[commlaude-mcp]\njob_id: {job_id}\nstatus: {meta.get('status')}\n"
                f"meta_path: {meta_path}\n---\nJob already finished with status `{meta.get('status')}`."
            )
            return {"content": [{"type": "text", "text": text}], "isError": False}
        started_ts = _parse_utc(meta.get("started_at"))
        elapsed_s = round(max(0.0, time.time() - started_ts), 2) if started_ts else meta.get("elapsed_s", 0.0)
        updated = dict(meta)
        updated["status"] = "canceled"
        updated["is_error"] = True
        updated["error_summary"] = "canceled"
        updated["finished_at"] = _utc_now()
        updated["elapsed_s"] = elapsed_s
        result_path = _resolve_artifact_path(meta_path, updated.get("result_path"))
        cancel_text = (
            f"[commlaude-mcp]\njob_id: {job_id}\nstatus: canceled\n"
            f"agent: {updated.get('agent', '')}\nmodel: {updated.get('model', '')}\n---\n"
            f"{updated.get('agent', 'job')} job {job_id} was canceled."
        )
        try:
            _atomic_write_text(result_path, cancel_text)
        except OSError:
            pass
        _atomic_write_json(meta_path, updated)
    return {"content": [{"type": "text", "text": cancel_text}], "isError": False}


def execute_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "check_job":
        return _execute_check_job(args or {})
    if tool_name == "cancel_job":
        return _execute_cancel_job(args or {})
    tool_name = TOOL_ALIASES.get(tool_name, tool_name)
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
            "content": [{"type": "text", "text": f"Failed to launch {cmd[0]}: {exc}"}],
            "isError": True,
        }

    if background:
        wait_bin = shlex.quote(str(ROOT / "bin/commlaude-wait"))
        actual_log_dir = handle.meta_path.parent.resolve()
        wait_cmd = f"{wait_bin} --log-dir {shlex.quote(str(actual_log_dir))} {meta['job_id']}"
        header = [
            f"status: running",
            f"job_id: {meta['job_id']}",
            f"pid: {meta['pid']}",
            f"harness: {meta['harness']}",
            f"agent: {meta['agent']}",
            f"model: {meta['model']}",
            f"cwd: {meta['cwd']}",
            f"timeout_seconds: {meta['timeout_seconds']}",
            f"meta_path: {handle.meta_path}",
            f"wait_cmd: {wait_cmd}",
        ]
        if meta.get("effort"):
            header.insert(6, f"effort: {meta['effort']}")
        body = (
            f'Job launched in background. On hosts with background-command wakeup (e.g. Antigravity), '
            f'run `{wait_cmd}` in the background and end your turn to wake on completion '
            f'(pass multiple job_ids with `--all` for parallel waves); otherwise poll with '
            f'check_job(job_id="{meta["job_id"]}", wait_seconds=60) '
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
            threads = [t for t in threads if t.is_alive()]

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
