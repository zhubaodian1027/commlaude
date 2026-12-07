#!/usr/bin/env python3
"""Event-driven waiter for commlaude-mcp background jobs (zero-LLM polling)."""

from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import mcp_server  # noqa: E402

EXIT_OK = 0
EXIT_JOB_ERROR = 1
EXIT_USAGE = 2
EXIT_IO_ERROR = 3
EXIT_TIMEOUT = 124

DEFAULT_POLL_INTERVAL = 0.5
DEFAULT_MAX_CHARS = 8000
DEFAULT_RECONCILE_GRACE = 1.5
MIN_AUTO_TIMEOUT = 600


class MetadataAccessError(RuntimeError):
    """Raised when job metadata cannot be read due to permissions or I/O errors."""

    def __init__(self, path: Path, detail: Exception) -> None:
        self.path = path
        self.detail = detail
        super().__init__(f"Cannot read job metadata at {path}: {detail}")


class MetadataCorruptError(RuntimeError):
    """Raised when job metadata exists but is not valid JSON object data."""

    def __init__(self, path: Path, detail: str) -> None:
        self.path = path
        super().__init__(f"Malformed job metadata at {path}: {detail}")


def _resolve_log_dir(override: str | None) -> Path:
    if override:
        path = Path(override).expanduser().resolve()
        try:
            is_dir = path.is_dir()
        except OSError as exc:
            raise MetadataAccessError(path, exc) from exc
        if not is_dir:
            raise ValueError(f"`--log-dir` does not exist: {path}")
        return path
    raw = os.environ.get("COMMLAUDE_LOG_DIR", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (mcp_server.ROOT / "logs/jobs").resolve()


def _read_meta(log_dir: Path, job_id: str) -> tuple[Path, dict[str, Any]] | None:
    meta_path = log_dir / f"{job_id}.json"
    try:
        raw = meta_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise MetadataAccessError(meta_path, exc) from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MetadataCorruptError(meta_path, str(exc)) from exc
    if not isinstance(parsed, dict):
        raise MetadataCorruptError(meta_path, "expected JSON object")
    return meta_path, parsed


def _compute_auto_timeout(metas: dict[str, dict[str, Any]]) -> float:
    max_job_timeout = 0
    for meta in metas.values():
        raw = meta.get("timeout_seconds")
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > max_job_timeout:
            max_job_timeout = raw
    if max_job_timeout <= 0:
        return float(MIN_AUTO_TIMEOUT + 60)
    return float(max(MIN_AUTO_TIMEOUT, max_job_timeout) + 60)


def _format_job_body(meta_path: Path, meta: dict[str, Any], max_chars: int) -> str:
    result_path = mcp_server._resolve_artifact_path(meta_path, meta.get("result_path"))
    saved = mcp_server._read_text_safe(result_path).strip()
    if not saved:
        stdout_path = mcp_server._resolve_artifact_path(meta_path, meta.get("stdout_path"))
        stderr_path = mcp_server._resolve_artifact_path(meta_path, meta.get("stderr_path"))
        stdout_text = mcp_server._read_text_safe(stdout_path)
        stderr_text = mcp_server._read_text_safe(stderr_path)
        payload = mcp_server._parse_claude_json(stdout_text)
        if payload is not None:
            _, _, mcp_res = mcp_server._format_completed_result(
                job_id=str(meta.get("job_id") or ""),
                agent=str(meta.get("agent") or "agent"),
                model=str(meta.get("model") or ""),
                effort=str(meta.get("effort") or "") or None,
                returncode=meta.get("exit_code"),
                stdout_text=stdout_text,
                stderr_text=stderr_text,
            )
            saved = mcp_res["content"][0]["text"].strip()
        else:
            saved = str(meta.get("error_summary") or "No saved output.")

    if max_chars > 0 and len(saved) > max_chars:
        omitted = len(saved) - max_chars
        return (
            f"{saved[:max_chars]}\n\n"
            f"... [truncated {omitted} chars; read full result at {result_path}]"
        )
    return saved


def _build_continue_cmd(
    *,
    resolved_log_dir: Path,
    mode: str,
    running_ids: list[str],
    summary_only: bool,
    max_chars: int,
    timeout_seconds: float | None,
) -> str:
    parts = [
        shlex.quote(str(mcp_server.ROOT / "bin/commlaude-wait")),
        "--log-dir",
        shlex.quote(str(resolved_log_dir.resolve())),
        f"--{mode}",
    ]
    if timeout_seconds is not None:
        timeout_str = str(int(timeout_seconds)) if float(timeout_seconds).is_integer() else str(timeout_seconds)
        parts.extend(["--timeout", timeout_str])
    if summary_only:
        parts.append("--summary-only")
    elif max_chars != DEFAULT_MAX_CHARS:
        parts.extend(["--max-chars", str(max_chars)])
    parts.extend(running_ids)
    return " ".join(parts)


def _render_report(
    *,
    mode: str,
    ordered_ids: list[str],
    meta_paths: dict[str, Path],
    metas: dict[str, dict[str, Any]],
    summary_only: bool,
    max_chars: int,
    timed_out: bool,
    resolved_log_dir: Path,
    timeout_seconds: float | None,
) -> str:
    completed_ids = [jid for jid in ordered_ids if metas[jid].get("status") != "running"]
    running_ids = [jid for jid in ordered_ids if metas[jid].get("status") == "running"]
    failed_ids = [
        jid
        for jid in completed_ids
        if bool(metas[jid].get("is_error")) or metas[jid].get("status") != "done"
    ]

    header = [
        "[commlaude-wait]",
        f"mode: {mode}",
        f"completed: {len(completed_ids)}/{len(ordered_ids)}",
        f"failed: {len(failed_ids)}",
    ]
    if timed_out:
        header.append("wait_status: timeout")
    elif running_ids:
        header.append("wait_status: partial")
    else:
        header.append("wait_status: complete")

    lines = [
        "\n".join(header),
        "---",
        "| job_id | status | agent | elapsed_s | session_id | denials | result_path |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for jid in ordered_ids:
        meta = metas[jid]
        status = str(meta.get("status") or "unknown")
        elapsed = meta.get("elapsed_s", 0.0)
        if status == "running":
            started_ts = mcp_server._parse_utc(meta.get("started_at"))
            if started_ts is not None:
                elapsed = round(max(0.0, time.time() - started_ts), 1)
        session_id = str(meta.get("session_id") or "")
        denials = meta.get("permission_denials") or []
        denial_count = len(denials) if isinstance(denials, list) else 0
        result_path = mcp_server._resolve_artifact_path(meta_paths[jid], meta.get("result_path"))
        lines.append(
            f"| {jid} | {status} | {meta.get('agent', '')} | {elapsed} "
            f"| {session_id} | {denial_count} | {result_path} |"
        )

    if running_ids:
        remaining = " ".join(running_ids)
        continue_cmd = _build_continue_cmd(
            resolved_log_dir=resolved_log_dir,
            mode=mode,
            running_ids=running_ids,
            summary_only=summary_only,
            max_chars=max_chars,
            timeout_seconds=timeout_seconds,
        )
        lines.append("")
        lines.append(f"Still running ({len(running_ids)}): {remaining}")
        lines.append(f"Continue waiting: {continue_cmd}")
        if not summary_only:
            for jid in running_ids:
                stderr_path = mcp_server._resolve_artifact_path(meta_paths[jid], metas[jid].get("stderr_path"))
                tail = mcp_server._read_tail(stderr_path, 600)
                if tail:
                    lines.append(f"\n### {jid} (running — recent stderr)\n{tail}")

    if not summary_only and completed_ids:
        for jid in completed_ids:
            meta = metas[jid]
            body = _format_job_body(meta_paths[jid], meta, max_chars)
            lines.append(f"\n## {jid} ({meta.get('agent', '')} — {meta.get('status', '')})\n{body}")

    return "\n".join(lines) + "\n"


def wait_for_jobs(
    job_ids: list[str],
    *,
    mode: str = "all",
    timeout_seconds: float | None = None,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    max_chars: int = DEFAULT_MAX_CHARS,
    summary_only: bool = False,
    log_dir: Path | None = None,
    reconcile_grace: float = DEFAULT_RECONCILE_GRACE,
) -> tuple[int, str]:
    ordered_ids: list[str] = []
    seen: set[str] = set()
    for raw in job_ids:
        jid = mcp_server._validate_job_id(raw)
        if jid not in seen:
            seen.add(jid)
            ordered_ids.append(jid)
    if not ordered_ids:
        raise ValueError("At least one `job_id` is required.")
    if mode not in ("all", "any"):
        raise ValueError("`mode` must be 'all' or 'any'.")
    if not isinstance(poll_interval, (int, float)) or isinstance(poll_interval, bool) or not math.isfinite(poll_interval) or poll_interval <= 0:
        raise ValueError("`poll_interval` must be a finite number > 0.")
    if not isinstance(reconcile_grace, (int, float)) or isinstance(reconcile_grace, bool) or not math.isfinite(reconcile_grace) or reconcile_grace < 0:
        raise ValueError("`reconcile_grace` must be a finite number >= 0.")
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 0:
        raise ValueError("`max_chars` must be an integer >= 0.")
    if timeout_seconds is not None:
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds < 0
        ):
            raise ValueError("`timeout_seconds` must be a finite number >= 0.")

    resolved_log_dir = (log_dir.expanduser().resolve() if log_dir is not None else _resolve_log_dir(None))
    metas: dict[str, dict[str, Any]] = {}
    meta_paths: dict[str, Path] = {}
    for jid in ordered_ids:
        loaded = _read_meta(resolved_log_dir, jid)
        if loaded is None:
            return EXIT_USAGE, f"Unknown job_id: {jid} (searched {resolved_log_dir})\n"
        meta_paths[jid], metas[jid] = loaded

    effective_timeout: float | None
    if timeout_seconds is None:
        effective_timeout = _compute_auto_timeout(metas)
    elif timeout_seconds == 0:
        effective_timeout = None
    else:
        effective_timeout = float(timeout_seconds)

    deadline = (time.monotonic() + effective_timeout) if effective_timeout is not None else None
    dead_since: dict[str, float] = {}
    corrupt_strikes: dict[str, int] = {}

    def _is_satisfied() -> bool:
        statuses = [metas[jid].get("status") for jid in ordered_ids]
        if mode == "any":
            return any(st != "running" for st in statuses)
        return all(st != "running" for st in statuses)

    timed_out = False
    while True:
        now = time.monotonic()
        for jid in ordered_ids:
            if metas[jid].get("status") != "running":
                continue
            try:
                reloaded = _read_meta(resolved_log_dir, jid)
                corrupt_strikes.pop(jid, None)
            except MetadataCorruptError:
                strikes = corrupt_strikes.get(jid, 0) + 1
                corrupt_strikes[jid] = strikes
                if strikes >= 3:
                    raise
                continue
            if reloaded is not None:
                meta_paths[jid], metas[jid] = reloaded
            if metas[jid].get("status") != "running":
                dead_since.pop(jid, None)
                continue

            if not mcp_server._pid_matches(metas[jid].get("pid"), metas[jid].get("proc_identity")):
                first_seen = dead_since.setdefault(jid, now)
                if now - first_seen >= reconcile_grace:
                    # Re-read one final time before read-only reconciliation so a fresh owner write wins.
                    final_check = _read_meta(resolved_log_dir, jid)
                    if final_check is not None:
                        meta_paths[jid], metas[jid] = final_check
                    if metas[jid].get("status") == "running":
                        metas[jid] = mcp_server._reconcile_external_job(
                            meta_paths[jid],
                            metas[jid],
                            persist=False,
                        )
                    dead_since.pop(jid, None)
            else:
                dead_since.pop(jid, None)

        if _is_satisfied():
            break

        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            time.sleep(min(poll_interval, remaining))
        else:
            time.sleep(poll_interval)

    report = _render_report(
        mode=mode,
        ordered_ids=ordered_ids,
        meta_paths=meta_paths,
        metas=metas,
        summary_only=summary_only,
        max_chars=max_chars,
        timed_out=timed_out,
        resolved_log_dir=resolved_log_dir,
        timeout_seconds=timeout_seconds,
    )

    if timed_out:
        return EXIT_TIMEOUT, report

    completed = [metas[jid] for jid in ordered_ids if metas[jid].get("status") != "running"]
    any_failed = any(bool(m.get("is_error")) or m.get("status") != "done" for m in completed)
    return (EXIT_JOB_ERROR if any_failed else EXIT_OK), report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="commlaude-wait",
        description=(
            "Wait for one or more commlaude-mcp background jobs to finish and emit a "
            "structured completion report (designed for host background-command wakeup)."
        ),
    )
    parser.add_argument("job_ids", nargs="+", help="One or more job_id values returned by commlaude-mcp.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--all",
        dest="mode",
        action="store_const",
        const="all",
        help="Wait until all listed jobs finish (default).",
    )
    mode_group.add_argument(
        "--any",
        dest="mode",
        action="store_const",
        const="any",
        help="Return as soon as any listed job finishes.",
    )
    parser.set_defaults(mode="all")
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Max seconds to wait (0 = unlimited; default: max job timeout_seconds + 60s).",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=DEFAULT_POLL_INTERVAL,
        help=f"Seconds between metadata checks (default: {DEFAULT_POLL_INTERVAL}).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help=f"Max result characters printed per job (0 = unlimited; default: {DEFAULT_MAX_CHARS}).",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Only print the summary table and result_path links without job bodies.",
    )
    parser.add_argument(
        "--log-dir",
        default=None,
        help="Override job log directory (default: $COMMLAUDE_LOG_DIR or <repo>/logs/jobs).",
    )
    parser.add_argument(
        "--reconcile-grace",
        type=float,
        default=DEFAULT_RECONCILE_GRACE,
        help=argparse.SUPPRESS,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        log_dir = _resolve_log_dir(args.log_dir)
        code, output = wait_for_jobs(
            args.job_ids,
            mode=args.mode,
            timeout_seconds=args.timeout,
            poll_interval=args.poll_interval,
            max_chars=args.max_chars,
            summary_only=args.summary_only,
            log_dir=log_dir,
            reconcile_grace=args.reconcile_grace,
        )
    except ValueError as exc:
        sys.stderr.write(f"Invalid arguments: {exc}\n")
        return EXIT_USAGE
    except (MetadataAccessError, MetadataCorruptError) as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_IO_ERROR
    except KeyboardInterrupt:
        return 130

    stream = sys.stderr if code == EXIT_USAGE else sys.stdout
    stream.write(output)
    stream.flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
