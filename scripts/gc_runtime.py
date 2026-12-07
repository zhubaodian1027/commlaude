#!/usr/bin/env python3
"""Prune old commlaude job logs and isolated Claude Code runtime session caches."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import mcp_server  # noqa: E402

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
JOB_SUFFIXES = (".json", ".stdout.log", ".stderr.log", ".result.txt")
CACHE_SUBDIRS = ("file-history", "shell-snapshots", "paste-cache")
DEFAULT_DAYS = 7.0
DEFAULT_KEEP_JOBS = 30


@dataclass
class CategoryStats:
    name: str
    removed_items: int = 0
    removed_files: int = 0
    reclaimed_bytes: int = 0
    kept_items: int = 0
    skipped_active: int = 0


def _path_stats(path: Path) -> tuple[int, int, float]:
    """Return (file_count, total_bytes, latest_mtime) for a file or directory tree."""
    try:
        st = path.lstat()
    except OSError:
        return 0, 0, 0.0
    if not path.is_dir() or path.is_symlink():
        return 1, st.st_size, st.st_mtime

    files = 0
    total = 0
    latest = st.st_mtime
    for root, _, filenames in os.walk(path, followlinks=False):
        root_path = Path(root)
        try:
            root_mtime = root_path.lstat().st_mtime
            if root_mtime > latest:
                latest = root_mtime
        except OSError:
            pass
        for fname in filenames:
            fpath = root_path / fname
            try:
                fst = fpath.lstat()
            except OSError:
                continue
            files += 1
            total += fst.st_size
            if fst.st_mtime > latest:
                latest = fst.st_mtime
    return files, total, latest


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except OSError:
            pass


def _job_stem(filename: str) -> str | None:
    for suffix in JOB_SUFFIXES:
        if filename.endswith(suffix):
            return filename[: -len(suffix)]
    return None


def _is_active_job(meta_path: Path) -> bool:
    if not meta_path.is_file():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(meta, dict) or meta.get("status") != "running":
        return False
    return mcp_server._pid_matches(meta.get("pid"), meta.get("proc_identity"))


def prune_jobs(
    log_dir: Path,
    *,
    cutoff_ts: float,
    keep_jobs: int,
    dry_run: bool,
) -> CategoryStats:
    stats = CategoryStats("logs/jobs")
    if not log_dir.is_dir():
        return stats

    groups: dict[str, list[Path]] = {}
    for entry in log_dir.iterdir():
        if entry.name.startswith("."):
            continue
        stem = _job_stem(entry.name)
        if not stem:
            continue
        groups.setdefault(stem, []).append(entry)

    records: list[tuple[float, str, list[Path], int, int, bool]] = []
    for stem, paths in groups.items():
        active = _is_active_job(log_dir / f"{stem}.json")
        total_files = 0
        total_bytes = 0
        latest_mtime = 0.0
        for p in paths:
            fcount, fbytes, fmtime = _path_stats(p)
            total_files += fcount
            total_bytes += fbytes
            if fmtime > latest_mtime:
                latest_mtime = fmtime
        records.append((latest_mtime, stem, paths, total_files, total_bytes, active))

    # Sort newest first so `--keep-jobs` always protects the N newest completed jobs.
    records.sort(key=lambda item: (item[0], item[1]), reverse=True)
    kept_completed = 0

    for latest_mtime, _stem, paths, total_files, total_bytes, active in records:
        if active:
            stats.skipped_active += 1
            stats.kept_items += 1
            continue
        if kept_completed < keep_jobs or latest_mtime >= cutoff_ts:
            kept_completed += 1
            stats.kept_items += 1
            continue
        stats.removed_items += 1
        stats.removed_files += total_files
        stats.reclaimed_bytes += total_bytes
        if not dry_run:
            for p in paths:
                _remove_path(p)

    return stats


def prune_project_sessions(
    projects_dir: Path,
    *,
    cutoff_ts: float,
    dry_run: bool,
) -> CategoryStats:
    stats = CategoryStats(".claude/projects")
    if not projects_dir.is_dir():
        return stats

    for proj in projects_dir.iterdir():
        if not proj.is_dir() or proj.is_symlink():
            continue
        sessions: dict[str, list[Path]] = {}
        for entry in proj.iterdir():
            if entry.name == "memory":
                continue
            if entry.is_file() and entry.name.endswith(".jsonl"):
                stem = entry.name[:-6]
                if UUID_RE.match(stem):
                    sessions.setdefault(stem, []).append(entry)
            elif entry.is_dir() and not entry.is_symlink() and UUID_RE.match(entry.name):
                sessions.setdefault(entry.name, []).append(entry)

        for _sid, paths in sessions.items():
            total_files = 0
            total_bytes = 0
            latest_mtime = 0.0
            for p in paths:
                fcount, fbytes, fmtime = _path_stats(p)
                total_files += fcount
                total_bytes += fbytes
                if fmtime > latest_mtime:
                    latest_mtime = fmtime
            if latest_mtime >= cutoff_ts:
                stats.kept_items += 1
                continue
            stats.removed_items += 1
            stats.removed_files += total_files
            stats.reclaimed_bytes += total_bytes
            if not dry_run:
                for p in paths:
                    _remove_path(p)

    return stats


def prune_runtime_caches(
    config_dir: Path,
    *,
    cutoff_ts: float,
    dry_run: bool,
) -> CategoryStats:
    stats = CategoryStats(".claude/caches")
    for sub in CACHE_SUBDIRS:
        sub_dir = config_dir / sub
        if not sub_dir.is_dir() or sub_dir.is_symlink():
            continue
        for entry in sub_dir.iterdir():
            fcount, fbytes, latest_mtime = _path_stats(entry)
            if latest_mtime >= cutoff_ts:
                stats.kept_items += 1
                continue
            stats.removed_items += 1
            stats.removed_files += fcount
            stats.reclaimed_bytes += fbytes
            if not dry_run:
                _remove_path(entry)
    return stats


def _format_bytes(num_bytes: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(num_bytes)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num_bytes} B"


def run_gc(
    *,
    days: float = DEFAULT_DAYS,
    keep_jobs: int = DEFAULT_KEEP_JOBS,
    dry_run: bool = False,
    jobs_only: bool = False,
    sessions_only: bool = False,
    log_dir: Path | None = None,
    config_dir: Path | None = None,
    now_ts: float | None = None,
) -> tuple[list[CategoryStats], str]:
    if not isinstance(days, (int, float)) or isinstance(days, bool) or not math.isfinite(days) or days < 0:
        raise ValueError("`--days` must be a finite number >= 0.")
    if not isinstance(keep_jobs, int) or isinstance(keep_jobs, bool) or keep_jobs < 0:
        raise ValueError("`--keep-jobs` must be an integer >= 0.")

    now = time.time() if now_ts is None else now_ts
    cutoff_ts = now - (days * 86400.0)
    resolved_log_dir = (
        log_dir.expanduser().resolve()
        if log_dir is not None
        else (
            Path(os.environ["COMMLAUDE_LOG_DIR"]).expanduser().resolve()
            if os.environ.get("COMMLAUDE_LOG_DIR", "").strip()
            else (mcp_server.ROOT / "logs/jobs").resolve()
        )
    )
    resolved_config_dir = (
        config_dir.expanduser().resolve()
        if config_dir is not None
        else (mcp_server.ROOT / ".claude").resolve()
    )

    results: list[CategoryStats] = []
    if not sessions_only:
        results.append(
            prune_jobs(
                resolved_log_dir,
                cutoff_ts=cutoff_ts,
                keep_jobs=keep_jobs,
                dry_run=dry_run,
            )
        )
    if not jobs_only:
        results.append(
            prune_project_sessions(
                resolved_config_dir / "projects",
                cutoff_ts=cutoff_ts,
                dry_run=dry_run,
            )
        )
        results.append(
            prune_runtime_caches(
                resolved_config_dir,
                cutoff_ts=cutoff_ts,
                dry_run=dry_run,
            )
        )

    total_items = sum(r.removed_items for r in results)
    total_bytes = sum(r.reclaimed_bytes for r in results)
    action = "Would reclaim" if dry_run else "Reclaimed"
    lines = [
        "[orchestra-gc]",
        f"mode: {'dry-run' if dry_run else 'apply'}",
        f"older_than_days: {days:g}",
        f"keep_jobs: {keep_jobs}",
        "---",
        "| category | pruned_items | pruned_files | reclaimed | kept | active_skipped |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        lines.append(
            f"| {r.name} | {r.removed_items} | {r.removed_files} | {_format_bytes(r.reclaimed_bytes)} "
            f"| {r.kept_items} | {r.skipped_active} |"
        )
    lines.append("")
    lines.append(f"{action}: {_format_bytes(total_bytes)} across {total_items} item(s).")
    return results, "\n".join(lines) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orchestra-gc",
        description="Safely prune old commlaude job logs and isolated Claude Code session histories.",
    )
    parser.add_argument(
        "--days",
        type=float,
        default=DEFAULT_DAYS,
        help=f"Prune completed items older than N days (default: {DEFAULT_DAYS:g}; 0 = all eligible).",
    )
    parser.add_argument(
        "--keep-jobs",
        type=int,
        default=DEFAULT_KEEP_JOBS,
        help=f"Always keep at least the N newest completed jobs in logs/jobs/ (default: {DEFAULT_KEEP_JOBS}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be deleted and how much space would be reclaimed without deleting.",
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--jobs-only", action="store_true", help="Only prune logs/jobs/.")
    scope.add_argument(
        "--sessions-only",
        action="store_true",
        help="Only prune isolated .claude/projects sessions and runtime caches.",
    )
    parser.add_argument("--log-dir", default=None, help="Override job log directory.")
    parser.add_argument("--config-dir", default=None, help="Override isolated .claude config directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        _, report = run_gc(
            days=args.days,
            keep_jobs=args.keep_jobs,
            dry_run=args.dry_run,
            jobs_only=args.jobs_only,
            sessions_only=args.sessions_only,
            log_dir=Path(args.log_dir) if args.log_dir else None,
            config_dir=Path(args.config_dir) if args.config_dir else None,
        )
    except ValueError as exc:
        sys.stderr.write(f"Invalid arguments: {exc}\n")
        return 2
    sys.stdout.write(report)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
