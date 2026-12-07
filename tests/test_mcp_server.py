from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
MCP_BIN = ROOT / "bin/commlaude-mcp"
sys.path.insert(0, str(ROOT / "scripts"))
import mcp_server  # noqa: E402


def _make_fake_launcher(path: Path, *, sleep_sec: float = 0.0, fail: bool = False) -> None:
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys, time\n"
        f"if {sleep_sec!r} > 0:\n"
        f"    time.sleep({sleep_sec!r})\n"
        "prompt = sys.stdin.read()\n"
        "sys.stderr.write('[claude-code:unrecognized_model] noise\\n')\n"
        f"if {fail!r}:\n"
        "    sys.stderr.write('simulated crash\\n')\n"
        "    sys.exit(2)\n"
        "out = {\n"
        "    'type': 'result',\n"
        "    'is_error': False,\n"
        "    'session_id': 'sess-1234',\n"
        "    'duration_ms': 42,\n"
        "    'num_turns': 1,\n"
        "    'permission_denials': [],\n"
        "    'result': json.dumps({\n"
        "        'argv': sys.argv[1:],\n"
        "        'model': os.environ.get('ORCHESTRA_MAIN_MODEL'),\n"
        "        'effort': os.environ.get('ORCHESTRA_EFFORT'),\n"
        "        'cwd': os.getcwd(),\n"
        "        'prompt': prompt,\n"
        "    }),\n"
        "}\n"
        "print(json.dumps(out))\n",
        encoding="utf-8",
    )
    path.chmod(0o700)


def _rpc_roundtrip(launcher: Path, messages: list[dict], *, log_dir: Path | None = None) -> list[dict]:
    env = os.environ.copy()
    env.pop("ORCHESTRA_EFFORT", None)
    env["COMMLAUDE_LAUNCHER"] = str(launcher)
    env["COMMLAUDE_LOG_DIR"] = str(log_dir or (launcher.parent / "job-logs"))
    payload = "\n".join(json.dumps(m) for m in messages) + "\n"
    proc = subprocess.run(
        [str(MCP_BIN)],
        input=payload,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _extract_fake_result(resp: dict) -> dict:
    text = resp["result"]["content"][0]["text"]
    _, body = text.split("\n---\n", 1)
    return json.loads(body)


class McpServerTests(unittest.TestCase):
    def test_handshake_and_tools_list(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            fake = Path(tmp) / "fake-launcher"
            _make_fake_launcher(fake)
            resps = _rpc_roundtrip(
                fake,
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                ],
            )
            self.assertEqual([r["id"] for r in resps], [1, 2, 3])
            self.assertEqual(resps[0]["result"]["protocolVersion"], "2025-03-26")
            self.assertEqual(resps[0]["result"]["serverInfo"]["name"], "commlaude-mcp")
            tool_names = [t["name"] for t in resps[2]["result"]["tools"]]
            self.assertEqual(
                tool_names,
                [
                    "ask_astra",
                    "run_supervisor",
                    "run_worker",
                    "run_smart_worker",
                    "run_critic",
                    "check_job",
                    "cancel_job",
                ],
            )
            astra_tool = next(t for t in resps[2]["result"]["tools"] if t["name"] == "ask_astra")
            astra_props = astra_tool["inputSchema"]["properties"]
            self.assertEqual(astra_props["mode"]["enum"], ["architecture", "diagnosis", "critique"])
            self.assertEqual(astra_props["mode"]["default"], "architecture")
            self.assertEqual(astra_props["effort"]["enum"], ["low", "medium", "high", "xhigh", "max"])
            self.assertEqual(astra_props["background"]["type"], "boolean")
            critic_tool = next(t for t in resps[2]["result"]["tools"] if t["name"] == "run_critic")
            critic_props = critic_tool["inputSchema"]["properties"]
            self.assertEqual(critic_props["mode"]["enum"], ["post_audit", "pre_scout"])
            self.assertEqual(critic_props["mode"]["default"], "post_audit")
            self.assertEqual(critic_props["effort"]["enum"], ["low", "medium", "high", "xhigh", "max"])
            self.assertEqual(critic_props["background"]["type"], "boolean")

    def test_role_routing_permissions_and_resume(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fake = temp / "fake-launcher"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fake)

            resps = _rpc_roundtrip(
                fake,
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "ask_astra", "arguments": {"prompt": "Compare A vs B", "cwd": str(workdir)}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "run_supervisor", "arguments": {"prompt": "Check diff", "cwd": str(workdir)}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "run_worker",
                            "arguments": {"prompt": "Scan repo", "mode": "scout", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "run_smart_worker",
                            "arguments": {
                                "prompt": "Synthesize paper",
                                "cwd": str(workdir),
                                "worktree": True,
                                "session_id": "prev-99",
                                "permission_mode": "acceptEdits",
                            },
                        },
                    },
                ],
            )
            by_id = {r["id"]: r for r in resps}

            astra = _extract_fake_result(by_id[1])
            self.assertEqual(astra["model"], "group/role-architect")
            self.assertEqual(
                astra["prompt"],
                "READ-ONLY CONSULTATION — review and diagnosis only, no edits.\nMODE: ARCHITECTURE\n\nCompare A vs B",
            )
            expected_default_effort = mcp_server._load_agent_meta("astra-architect").get("effort")
            self.assertEqual(expected_default_effort, "xhigh")
            self.assertEqual(astra["effort"], "xhigh")
            self.assertIn("\neffort: xhigh\n", by_id[1]["result"]["content"][0]["text"])
            self.assertIn("--disallowedTools", astra["argv"])
            self.assertIn("Bash", astra["argv"][astra["argv"].index("--disallowedTools") + 1])

            sup = _extract_fake_result(by_id[2])
            self.assertEqual(sup["model"], "group/role-supervisor")
            self.assertTrue(sup["prompt"].startswith("MODE: REVIEW\n\n"))
            denied = sup["argv"][sup["argv"].index("--disallowedTools") + 1]
            self.assertIn("Edit", denied)
            self.assertNotIn("Bash", denied)

            scout = _extract_fake_result(by_id[3])
            self.assertEqual(scout["model"], "group/role-worker-code")
            self.assertIn("Scout Mode", scout["prompt"])
            self.assertIn("--disallowedTools", scout["argv"])

            smart = _extract_fake_result(by_id[4])
            self.assertEqual(smart["model"], "group/role-smart-worker")
            self.assertEqual(smart["effort"], "high")
            self.assertIn("--worktree", smart["argv"])
            self.assertIn("--resume", smart["argv"])
            self.assertEqual(smart["argv"][smart["argv"].index("--resume") + 1], "prev-99")
            self.assertEqual(smart["argv"][smart["argv"].index("--permission-mode") + 1], "acceptEdits")
            self.assertEqual(Path(smart["cwd"]).resolve(), workdir.resolve())

    def test_parallel_dispatch_and_error_handling(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            slow = temp / "slow-launcher"
            _make_fake_launcher(slow, sleep_sec=0.6)
            # Three 0.6s calls run concurrently (serial would be >= 1.8s plus process startup).
            import time

            t0 = time.monotonic()
            resps = _rpc_roundtrip(
                slow,
                [
                    {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "run_worker", "arguments": {"prompt": f"T0{i}"}}}
                    for i in (1, 2, 3)
                ],
            )
            elapsed = time.monotonic() - t0
            self.assertEqual(len(resps), 3)
            self.assertLess(elapsed, 1.5)

            failing = temp / "fail-launcher"
            _make_fake_launcher(failing, fail=True)
            err_resps = _rpc_roundtrip(
                failing,
                [
                    {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "ask_astra", "arguments": {"prompt": "hi"}}},
                    {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "ask_astra", "arguments": {"prompt": ""}}},
                ],
            )
            err_by_id = {r["id"]: r for r in err_resps}
            self.assertTrue(err_by_id[10]["result"]["isError"])
            self.assertIn("simulated crash", err_by_id[10]["result"]["content"][0]["text"])
            self.assertTrue(err_by_id[11]["result"]["isError"])

    def test_ask_astra_modes_effort_and_validation(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fake = temp / "fake-launcher"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fake)

            resps = _rpc_roundtrip(
                fake,
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Trace deadlock", "mode": "diagnosis", "effort": "medium", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Review design doc", "mode": "critique", "effort": "max", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "MODE: DIAGNOSIS\n\nAlready tagged", "effort": "xhigh", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {
                                "prompt": "READ-ONLY CONSULTATION — no edits.\nEvaluate options",
                                "mode": "critique",
                                "cwd": str(workdir),
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Bad mode", "mode": "refactor", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Bad effort", "effort": "ultra", "cwd": str(workdir)},
                        },
                    },
                ],
            )
            by_id = {r["id"]: r for r in resps}

            diag = _extract_fake_result(by_id[1])
            self.assertEqual(
                diag["prompt"],
                "READ-ONLY CONSULTATION — review and diagnosis only, no edits.\nMODE: DIAGNOSIS\n\nTrace deadlock",
            )
            self.assertEqual(diag["effort"], "medium")
            self.assertIn("\neffort: medium\n", by_id[1]["result"]["content"][0]["text"])

            crit = _extract_fake_result(by_id[2])
            self.assertEqual(
                crit["prompt"],
                "READ-ONLY CONSULTATION — review and diagnosis only, no edits.\nMODE: CRITIQUE\n\nReview design doc",
            )
            self.assertEqual(crit["effort"], "max")
            self.assertIn("\neffort: max\n", by_id[2]["result"]["content"][0]["text"])

            pretagged = _extract_fake_result(by_id[3])
            self.assertEqual(pretagged["prompt"], "MODE: DIAGNOSIS\n\nAlready tagged")
            self.assertEqual(pretagged["effort"], "xhigh")
            self.assertIn("\neffort: xhigh\n", by_id[3]["result"]["content"][0]["text"])

            ro_line1 = _extract_fake_result(by_id[4])
            self.assertEqual(
                ro_line1["prompt"],
                "MODE: CRITIQUE\n\nREAD-ONLY CONSULTATION — no edits.\nEvaluate options",
            )

            self.assertTrue(by_id[5]["result"]["isError"])
            self.assertIn("Invalid arguments:", by_id[5]["result"]["content"][0]["text"])
            self.assertIn("mode", by_id[5]["result"]["content"][0]["text"])

            self.assertTrue(by_id[6]["result"]["isError"])
            self.assertIn("Invalid arguments:", by_id[6]["result"]["content"][0]["text"])
            self.assertIn("effort", by_id[6]["result"]["content"][0]["text"])

    def test_ask_astra_effort_frontmatter_fallback_and_override(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            with mock.patch.object(
                mcp_server,
                "_load_agent_meta",
                return_value={"model": "group/role-architect", "effort": "xhigh"},
            ), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ORCHESTRA_EFFORT", None)
                _, env_default, prompt_default, _, _, _ = mcp_server._build_invocation(
                    "ask_astra", {"prompt": "Design cache", "cwd": tmp}
                )
                self.assertEqual(env_default["ORCHESTRA_EFFORT"], "xhigh")
                self.assertTrue(
                    prompt_default.startswith(
                        "READ-ONLY CONSULTATION — review and diagnosis only, no edits.\nMODE: ARCHITECTURE\n\n"
                    )
                )

                _, env_override, _, _, _, _ = mcp_server._build_invocation(
                    "ask_astra", {"prompt": "Design cache", "effort": "medium", "cwd": tmp}
                )
                self.assertEqual(env_override["ORCHESTRA_EFFORT"], "medium")

    def test_run_critic_modes_effort_permissions_and_validation(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fake = temp / "fake-launcher"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fake)

            resps = _rpc_roundtrip(
                fake,
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "run_critic", "arguments": {"prompt": "Audit claims", "cwd": str(workdir)}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "run_critic",
                            "arguments": {
                                "prompt": "Expand terms",
                                "mode": "pre_scout",
                                "effort": "xhigh",
                                "cwd": str(workdir),
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "run_critic",
                            "arguments": {"prompt": "MODE: PRE_SCOUT\n\nAlready tagged", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "run_critic", "arguments": {"prompt": "Bad mode", "mode": "audit", "cwd": str(workdir)}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {
                            "name": "run_critic",
                            "arguments": {"prompt": "Bad effort", "effort": "ultra", "cwd": str(workdir)},
                        },
                    },
                ],
            )
            by_id = {r["id"]: r for r in resps}

            default_critic = _extract_fake_result(by_id[1])
            self.assertEqual(default_critic["model"], "group/role-critic")
            self.assertEqual(mcp_server._load_agent_meta("critic").get("effort"), "high")
            self.assertEqual(default_critic["effort"], "high")
            self.assertIn("\neffort: high\n", by_id[1]["result"]["content"][0]["text"])
            self.assertEqual(default_critic["prompt"], "MODE: POST_AUDIT\n\nAudit claims")
            self.assertIn("--disallowedTools", default_critic["argv"])
            denied = default_critic["argv"][default_critic["argv"].index("--disallowedTools") + 1]
            for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                self.assertIn(tool, denied)
            self.assertNotIn("Bash", denied)

            pre_scout = _extract_fake_result(by_id[2])
            self.assertEqual(pre_scout["prompt"], "MODE: PRE_SCOUT\n\nExpand terms")
            self.assertEqual(pre_scout["effort"], "xhigh")

            pretagged = _extract_fake_result(by_id[3])
            self.assertEqual(pretagged["prompt"], "MODE: PRE_SCOUT\n\nAlready tagged")

            self.assertTrue(by_id[4]["result"]["isError"])
            self.assertIn("Invalid arguments:", by_id[4]["result"]["content"][0]["text"])
            self.assertIn("mode", by_id[4]["result"]["content"][0]["text"])

            self.assertTrue(by_id[5]["result"]["isError"])
            self.assertIn("Invalid arguments:", by_id[5]["result"]["content"][0]["text"])
            self.assertIn("effort", by_id[5]["result"]["content"][0]["text"])

    def test_background_dispatch_check_job_and_persisted_logs(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fake = temp / "slow-launcher"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fake, sleep_sec=0.35)

            with mock.patch.object(mcp_server, "LAUNCHER", fake), mock.patch.dict(
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir)}, clear=False
            ):
                launched = mcp_server.execute_tool(
                    "run_smart_worker",
                    {"prompt": "Read paper", "cwd": str(workdir), "background": True},
                )
                self.assertFalse(launched["isError"])
                launch_text = launched["content"][0]["text"]
                self.assertIn("status: running", launch_text)
                self.assertIn("wait_cmd:", launch_text)
                self.assertIn("bin/commlaude-wait", launch_text)
                job_id_line = next(line for line in launch_text.splitlines() if line.startswith("job_id: "))
                job_id = job_id_line.split(": ", 1)[1].strip()

                # Immediate non-blocking status check sees running job
                mid = mcp_server.execute_tool("check_job", {"job_id": job_id, "wait_seconds": 0})
                self.assertFalse(mid["isError"])

                # Bounded wait retrieves completed result and persisted log artifacts
                done = mcp_server.execute_tool("check_job", {"job_id": job_id, "wait_seconds": 5})
                self.assertFalse(done["isError"])
                done_text = done["content"][0]["text"]
                self.assertIn("status: done", done_text)
                self.assertIn("session_id: sess-1234", done_text)
                self.assertIn("group/role-smart-worker", done_text)

                self.assertTrue((log_dir / f"{job_id}.json").is_file())
                self.assertTrue((log_dir / f"{job_id}.stdout.log").is_file())
                self.assertTrue((log_dir / f"{job_id}.stderr.log").is_file())
                self.assertTrue((log_dir / f"{job_id}.result.txt").is_file())

                # Listing recent jobs without job_id includes the finished job
                listing = mcp_server.execute_tool("check_job", {"limit": 5})
                self.assertFalse(listing["isError"])
                self.assertIn(job_id, listing["content"][0]["text"])
                self.assertIn("| done |", listing["content"][0]["text"])

    def test_cancel_job_timeout_and_external_recovery(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            sleeper = temp / "sleeper-launcher"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(sleeper, sleep_sec=30.0)

            with mock.patch.object(mcp_server, "LAUNCHER", sleeper), mock.patch.dict(
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir)}, clear=False
            ):
                # 1. Cancel a running background job
                launched = mcp_server.execute_tool(
                    "run_worker",
                    {"prompt": "Long task", "cwd": str(workdir), "background": True},
                )
                self.assertFalse(launched["isError"])
                job_id = next(
                    line.split(": ", 1)[1].strip()
                    for line in launched["content"][0]["text"].splitlines()
                    if line.startswith("job_id: ")
                )
                canceled = mcp_server.execute_tool("cancel_job", {"job_id": job_id})
                self.assertFalse(canceled["isError"])
                self.assertIn("status: canceled", canceled["content"][0]["text"])
                checked = mcp_server.execute_tool("check_job", {"job_id": job_id})
                self.assertIn("status: canceled", checked["content"][0]["text"])

                # 2. Timeout enforcement on _start_job terminates child and persists status=timeout
                cmd, env, eff_prompt, cwd_p, _, model = mcp_server._build_invocation(
                    "run_worker", {"prompt": "Slow task", "cwd": str(workdir)}
                )
                handle, meta = mcp_server._start_job(
                    "run_worker", cmd, env, eff_prompt, cwd_p, 1, model, background=True
                )
                self.assertTrue(handle.done_event.wait(timeout=6.0))
                timeout_meta = json.loads((log_dir / f"{meta['job_id']}.json").read_text(encoding="utf-8"))
                self.assertEqual(timeout_meta["status"], "timeout")
                self.assertTrue(timeout_meta["is_error"])

                # 3. Cross-process recovery from persisted stdout.log when PID is gone
                ext_id = "20261201-000000-smart-worker-dead01"
                ext_stdout = log_dir / f"{ext_id}.stdout.log"
                ext_stderr = log_dir / f"{ext_id}.stderr.log"
                ext_result = log_dir / f"{ext_id}.result.txt"
                ext_stdout.write_text(
                    json.dumps(
                        {
                            "type": "result",
                            "is_error": False,
                            "session_id": "sess-recovered",
                            "duration_ms": 123,
                            "num_turns": 2,
                            "result": "Recovered OK",
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )
                ext_stderr.write_text("", encoding="utf-8")
                mcp_server._atomic_write_json(
                    log_dir / f"{ext_id}.json",
                    {
                        "job_id": ext_id,
                        "tool": "run_smart_worker",
                        "agent": "smart-worker",
                        "model": "group/role-smart-worker",
                        "effort": "high",
                        "cwd": str(workdir),
                        "pid": 999999,
                        "pgid": 999999,
                        "status": "running",
                        "started_at": "2026-12-01T00:00:00Z",
                        "stdout_path": str(ext_stdout),
                        "stderr_path": str(ext_stderr),
                        "result_path": str(ext_result),
                    },
                )
                recovered = mcp_server.execute_tool("check_job", {"job_id": ext_id})
                self.assertFalse(recovered["isError"])
                self.assertIn("status: done", recovered["content"][0]["text"])
                self.assertIn("sess-recovered", recovered["content"][0]["text"])
                self.assertIn("Recovered OK", recovered["content"][0]["text"])

                # 4. Validation rejects traversal job_id and out-of-range wait_seconds
                bad_id = mcp_server.execute_tool("check_job", {"job_id": "../escape"})
                self.assertTrue(bad_id["isError"])
                bad_wait = mcp_server.execute_tool("check_job", {"job_id": ext_id, "wait_seconds": 999})
                self.assertTrue(bad_wait["isError"])

                # 5. External cancel refuses legacy running record without proc_identity (PID-reuse guard)
                legacy_id = "20261207-000000-worker-legacy1"
                mcp_server._atomic_write_json(
                    log_dir / f"{legacy_id}.json",
                    {
                        "job_id": legacy_id,
                        "tool": "run_worker",
                        "agent": "worker",
                        "model": "group/role-worker-code",
                        "cwd": str(workdir),
                        "pid": os.getpid(),
                        "pgid": os.getpid(),
                        "status": "running",
                        "started_at": "2026-12-07T00:00:00Z",
                        "stdout_path": str(log_dir / f"{legacy_id}.stdout.log"),
                        "stderr_path": str(log_dir / f"{legacy_id}.stderr.log"),
                        "result_path": str(log_dir / f"{legacy_id}.result.txt"),
                    },
                )
                refused = mcp_server.execute_tool("cancel_job", {"job_id": legacy_id})
                self.assertTrue(refused["isError"])
                self.assertIn("Refused external cancellation", refused["content"][0]["text"])

                # 6. Bounded _read_tail handles large logs without loading full content
                big_log = temp / "big.stderr.log"
                big_log.write_text(("A" * 200_000) + "TAIL_MARKER\n", encoding="utf-8")
                tail = mcp_server._read_tail(big_log, 32)
                self.assertTrue(tail.endswith("TAIL_MARKER"))
                self.assertLessEqual(len(tail), 32)


if __name__ == "__main__":
    unittest.main()
