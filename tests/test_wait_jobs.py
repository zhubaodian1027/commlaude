from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
WAIT_BIN = ROOT / "bin/commlaude-wait"
sys.path.insert(0, str(ROOT / "scripts"))
import mcp_server  # noqa: E402
import wait_jobs  # noqa: E402


def _make_fake_launcher(
    path: Path,
    *,
    sleep_sec: float = 0.0,
    gate_file: Path | None = None,
    fail: bool = False,
    body_text: str = "Job finished cleanly.",
    session_id: str = "sess-wait-1",
) -> None:
    gate_code = ""
    if gate_file is not None:
        gate_code = (
            f"gate = {str(gate_file)!r}\n"
            "while not os.path.exists(gate):\n"
            "    time.sleep(0.05)\n"
        )
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys, time\n"
        "sys.stdin.read()\n"
        "sys.stderr.write('working...\\n')\n"
        "sys.stderr.flush()\n"
        f"if {sleep_sec!r} > 0:\n"
        f"    time.sleep({sleep_sec!r})\n"
        f"{gate_code}"
        f"if {fail!r}:\n"
        "    sys.stderr.write('boom\\n')\n"
        "    sys.exit(2)\n"
        "out = {\n"
        "    'type': 'result',\n"
        "    'is_error': False,\n"
        f"    'session_id': {session_id!r},\n"
        "    'duration_ms': 55,\n"
        "    'num_turns': 1,\n"
        "    'permission_denials': [],\n"
        f"    'result': {body_text!r},\n"
        "}\n"
        "print(json.dumps(out))\n",
        encoding="utf-8",
    )
    path.chmod(0o700)


def _extract_header(mcp_res: dict, key: str) -> str:
    text = mcp_res["content"][0]["text"]
    prefix = f"{key}: "
    return next(
        line[len(prefix) :].strip()
        for line in text.splitlines()
        if line.startswith(prefix)
    )


class WaitJobsTests(unittest.TestCase):
    def test_returned_wait_cmd_works_from_different_cwd_with_special_chars(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fast = temp / "fast-launcher"
            # Spaces + apostrophe in log dir path, plus relative COMMLAUDE_LOG_DIR check
            log_dir = temp / "job's dir with spaces"
            workdir = temp / "repo"
            other_cwd = temp / "other-dir"
            workdir.mkdir()
            other_cwd.mkdir()
            _make_fake_launcher(fast, sleep_sec=0.1, body_text="Special path OK", session_id="sess-sp")

            with mock.patch.object(mcp_server, "LAUNCHER", fast), mock.patch.dict(
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir), "COMMLAUDE_HARNESS": "claude"}, clear=False
            ):
                res = mcp_server.execute_tool(
                    "run_smart_worker",
                    {"prompt": "Read", "cwd": str(workdir), "background": True},
                )
            wait_cmd = _extract_header(res, "wait_cmd")
            argv = shlex.split(wait_cmd)
            self.assertIn("--log-dir", argv)

            # Run the exact returned wait_cmd from a different cwd and with a conflicting env var.
            child_env = os.environ.copy()
            child_env["COMMLAUDE_LOG_DIR"] = str(temp / "wrong-log-dir")
            proc = subprocess.run(
                argv,
                cwd=str(other_cwd),
                env=child_env,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Special path OK", proc.stdout)
            self.assertIn("sess-sp", proc.stdout)

    def test_cli_waits_for_parallel_wave_all_mode(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fast = temp / "fast-launcher"
            slow = temp / "slow-launcher"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fast, sleep_sec=0.1, body_text="Alpha result", session_id="sess-alpha")
            _make_fake_launcher(slow, sleep_sec=0.35, body_text="Beta result", session_id="sess-beta")

            with mock.patch.dict(os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir), "COMMLAUDE_HARNESS": "claude"}, clear=False):
                with mock.patch.object(mcp_server, "LAUNCHER", fast):
                    res1 = mcp_server.execute_tool(
                        "run_smart_worker",
                        {"prompt": "Paper A", "cwd": str(workdir), "background": True},
                    )
                with mock.patch.object(mcp_server, "LAUNCHER", slow):
                    res2 = mcp_server.execute_tool(
                        "run_critic",
                        {"prompt": "Audit A", "cwd": str(workdir), "background": True},
                    )

                jid1 = _extract_header(res1, "job_id")
                jid2 = _extract_header(res2, "job_id")

                proc = subprocess.run(
                    [
                        str(WAIT_BIN),
                        "--all",
                        "--poll-interval",
                        "0.05",
                        "--log-dir",
                        str(log_dir),
                        jid1,
                        jid2,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )

            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("[commlaude-wait]", proc.stdout)
            self.assertIn("completed: 2/2", proc.stdout)
            self.assertIn("failed: 0", proc.stdout)
            self.assertIn("wait_status: complete", proc.stdout)
            self.assertIn("Alpha result", proc.stdout)
            self.assertIn("Beta result", proc.stdout)
            self.assertIn("sess-alpha", proc.stdout)
            self.assertIn("sess-beta", proc.stdout)

    def test_any_mode_gated_preserves_followup_flags_and_summary_skips_stderr(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fast = temp / "fast-launcher"
            slow = temp / "slow-launcher"
            gate = temp / "release.gate"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fast, sleep_sec=0.05, body_text="Fast done")
            _make_fake_launcher(slow, gate_file=gate, body_text="Slow done")

            with mock.patch.dict(os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir)}, clear=False):
                with mock.patch.object(mcp_server, "LAUNCHER", fast):
                    res1 = mcp_server.execute_tool(
                        "run_worker",
                        {"prompt": "Quick", "cwd": str(workdir), "background": True},
                    )
                with mock.patch.object(mcp_server, "LAUNCHER", slow):
                    res2 = mcp_server.execute_tool(
                        "run_worker",
                        {"prompt": "Slow", "cwd": str(workdir), "background": True},
                    )

                jid1 = _extract_header(res1, "job_id")
                jid2 = _extract_header(res2, "job_id")
                try:
                    code, output = wait_jobs.wait_for_jobs(
                        [jid1, jid2],
                        mode="any",
                        timeout_seconds=30,
                        max_chars=500,
                        poll_interval=0.05,
                        log_dir=log_dir,
                    )
                    code_sum, out_sum = wait_jobs.wait_for_jobs(
                        [jid1, jid2],
                        mode="any",
                        summary_only=True,
                        timeout_seconds=30,
                        poll_interval=0.05,
                        log_dir=log_dir,
                    )
                finally:
                    gate.write_text("go", encoding="utf-8")
                    mcp_server.execute_tool("cancel_job", {"job_id": jid2})

            self.assertEqual(code, wait_jobs.EXIT_OK)
            self.assertIn("completed: 1/2", output)
            self.assertIn("wait_status: partial", output)
            self.assertIn("Fast done", output)
            self.assertIn(f"Still running (1): {jid2}", output)
            self.assertIn("--timeout 30", output)
            self.assertIn("--max-chars 500", output)
            self.assertIn("--any", output)

            self.assertEqual(code_sum, wait_jobs.EXIT_OK)
            self.assertIn("--summary-only", out_sum)
            self.assertNotIn("recent stderr", out_sum)

    def test_failed_job_exits_with_job_error_code(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            bad = temp / "fail-launcher"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(bad, sleep_sec=0.05, fail=True)

            with mock.patch.object(mcp_server, "LAUNCHER", bad), mock.patch.dict(
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir)}, clear=False
            ):
                res = mcp_server.execute_tool(
                    "run_worker",
                    {"prompt": "Crash", "cwd": str(workdir), "background": True},
                )
                jid = _extract_header(res, "job_id")
                code, output = wait_jobs.wait_for_jobs([jid], poll_interval=0.05, log_dir=log_dir)

            self.assertEqual(code, wait_jobs.EXIT_JOB_ERROR)
            self.assertIn("failed: 1", output)
            self.assertIn("| error |", output)

    def test_wait_timeout_returns_124(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            sleeper = temp / "sleeper-launcher"
            gate = temp / "never.gate"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(sleeper, gate_file=gate)

            with mock.patch.object(mcp_server, "LAUNCHER", sleeper), mock.patch.dict(
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir)}, clear=False
            ):
                res = mcp_server.execute_tool(
                    "run_worker",
                    {"prompt": "Sleep", "cwd": str(workdir), "background": True},
                )
                jid = _extract_header(res, "job_id")
                try:
                    code, output = wait_jobs.wait_for_jobs(
                        [jid],
                        timeout_seconds=0.2,
                        poll_interval=0.05,
                        log_dir=log_dir,
                    )
                finally:
                    mcp_server.execute_tool("cancel_job", {"job_id": jid})

            self.assertEqual(code, wait_jobs.EXIT_TIMEOUT)
            self.assertIn("wait_status: timeout", output)
            self.assertIn(f"Still running (1): {jid}", output)

    def test_read_only_reconcile_never_overwrites_disk_and_handles_truncation(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log_dir = Path(tmp) / "logs"
            log_dir.mkdir()
            ext_id = "20261207-000000-smart-worker-dead99"
            ext_stdout = log_dir / f"{ext_id}.stdout.log"
            ext_stderr = log_dir / f"{ext_id}.stderr.log"
            ext_result = log_dir / f"{ext_id}.result.txt"
            long_text = "X" * 500
            ext_stdout.write_text(
                json.dumps(
                    {
                        "type": "result",
                        "is_error": False,
                        "session_id": "sess-ext",
                        "duration_ms": 100,
                        "num_turns": 1,
                        "result": long_text,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            ext_stderr.write_text("", encoding="utf-8")
            meta_path = log_dir / f"{ext_id}.json"
            original_meta = {
                "job_id": ext_id,
                "tool": "run_smart_worker",
                "agent": "smart-worker",
                "model": "group/role-smart-worker",
                "effort": "high",
                "cwd": str(tmp),
                "pid": 999999,
                "pgid": 999999,
                "status": "running",
                "started_at": "2026-12-07T00:00:00Z",
                "stdout_path": str(ext_stdout),
                "stderr_path": str(ext_stderr),
                "result_path": str(ext_result),
            }
            mcp_server._atomic_write_json(meta_path, original_meta)

            code, truncated = wait_jobs.wait_for_jobs(
                [ext_id],
                poll_interval=0.05,
                max_chars=120,
                log_dir=log_dir,
                reconcile_grace=0.05,
            )
            self.assertEqual(code, wait_jobs.EXIT_OK)
            self.assertIn("sess-ext", truncated)
            self.assertIn("truncated", truncated)
            self.assertIn(str(ext_result), truncated)
            # Waiter must remain strictly read-only and never mutate meta.json on disk.
            on_disk = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["status"], "running")

            # Persistent reconcile must not overwrite a committed canceled record even if given stale meta.
            committed = dict(original_meta, status="canceled", is_error=True, error_summary="canceled")
            mcp_server._atomic_write_json(meta_path, committed)
            after_reconcile = mcp_server._reconcile_external_job(meta_path, original_meta, persist=True)
            self.assertEqual(after_reconcile["status"], "canceled")
            self.assertEqual(json.loads(meta_path.read_text(encoding="utf-8"))["status"], "canceled")

    def test_validation_permission_errors_and_non_finite_options(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log_dir = Path(tmp) / "logs"
            log_dir.mkdir()
            bad = subprocess.run(
                [str(WAIT_BIN), "--log-dir", str(log_dir), "../escape"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(bad.returncode, wait_jobs.EXIT_USAGE)
            self.assertIn("Invalid arguments:", bad.stderr)

            missing = subprocess.run(
                [str(WAIT_BIN), "--log-dir", str(log_dir), "20261207-000000-worker-missing"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(missing.returncode, wait_jobs.EXIT_USAGE)
            self.assertIn("Unknown job_id:", missing.stderr)

            inf_poll = subprocess.run(
                [
                    str(WAIT_BIN),
                    "--log-dir",
                    str(log_dir),
                    "--timeout",
                    "0",
                    "--poll-interval",
                    "inf",
                    "20261207-000000-worker-missing",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(inf_poll.returncode, wait_jobs.EXIT_USAGE)
            self.assertIn("finite", inf_poll.stderr)

            # PermissionError surfaces as EXIT_IO_ERROR (3), distinct from Unknown job_id (2).
            blocked_id = "20261207-000000-worker-blocked"
            blocked_path = log_dir / f"{blocked_id}.json"
            blocked_path.write_text("{}", encoding="utf-8")
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("sandbox denied")):
                code = wait_jobs.main(["--log-dir", str(log_dir), blocked_id])
            self.assertEqual(code, wait_jobs.EXIT_IO_ERROR)


if __name__ == "__main__":
    unittest.main()
