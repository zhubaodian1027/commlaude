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


def _make_fake_codex_launcher(path: Path, *, sleep_sec: float = 0.0, fail: bool = False) -> None:
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys, time\n"
        f"if {sleep_sec!r} > 0:\n"
        f"    time.sleep({sleep_sec!r})\n"
        "prompt = sys.stdin.read()\n"
        "print(json.dumps({'type': 'thread.started', 'thread_id': 'codex-thread-5678'}))\n"
        "print(json.dumps({'type': 'turn.started'}))\n"
        f"if {fail!r}:\n"
        "    print(json.dumps({'type': 'turn.failed', 'error': {'message': 'simulated codex error'}}))\n"
        "    sys.exit(1)\n"
        "payload = json.dumps({\n"
        "    'argv': sys.argv[1:],\n"
        "    'model': os.environ.get('ORCHESTRA_MAIN_MODEL'),\n"
        "    'effort': os.environ.get('ORCHESTRA_EFFORT'),\n"
        "    'harness': os.environ.get('COMMLAUDE_ACTIVE_HARNESS'),\n"
        "    'cwd': os.getcwd(),\n"
        "    'prompt': prompt,\n"
        "})\n"
        "print(json.dumps({'type': 'item.completed', 'item': {'id': 'item_1', 'type': 'agent_message', 'text': payload}}))\n"
        "print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 4200, 'cached_input_tokens': 1024, 'output_tokens': 88, 'reasoning_output_tokens': 40}}))\n",
        encoding="utf-8",
    )
    path.chmod(0o700)


def _rpc_roundtrip(
    launcher: Path,
    messages: list[dict],
    *,
    log_dir: Path | None = None,
    codex_launcher: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> list[dict]:
    env = os.environ.copy()
    env.pop("ORCHESTRA_EFFORT", None)
    env.pop("COMMLAUDE_HARNESS", None)
    for key in list(env):
        if key.startswith("COMMLAUDE_HARNESS_"):
            env.pop(key, None)
    env["COMMLAUDE_LAUNCHER"] = str(launcher)
    if codex_launcher is not None:
        env["COMMLAUDE_CODEX_LAUNCHER"] = str(codex_launcher)
    else:
        # Preserve legacy Claude-only fake-launcher tests when codex_launcher is omitted.
        env["COMMLAUDE_HARNESS"] = "claude"
    if extra_env:
        env.update(extra_env)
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


def _extract_header_field(resp: dict, key: str) -> str:
    text = resp["result"]["content"][0]["text"]
    header, _ = text.split("\n---\n", 1)
    prefix = f"{key}: "
    for line in header.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    raise AssertionError(f"Header field {key!r} not found in:\n{header}")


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
                    "run_reviewer",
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
            self.assertEqual(astra_props["effort"]["enum"], ["low", "medium", "high", "xhigh", "max", "ultra"])
            self.assertEqual(astra_props["web_search"]["enum"], ["disabled", "cached", "live"])
            self.assertEqual(astra_props["background"]["type"], "boolean")
            critic_tool = next(t for t in resps[2]["result"]["tools"] if t["name"] == "run_critic")
            critic_props = critic_tool["inputSchema"]["properties"]
            self.assertEqual(critic_props["mode"]["enum"], ["post_audit", "pre_scout"])
            self.assertEqual(critic_props["mode"]["default"], "post_audit")
            self.assertEqual(critic_props["effort"]["enum"], ["low", "medium", "high", "xhigh", "max", "ultra"])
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
                        "params": {"name": "run_reviewer", "arguments": {"prompt": "Check diff", "cwd": str(workdir)}},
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

            rev = _extract_fake_result(by_id[2])
            self.assertEqual(rev["model"], "group/role-reviewer")
            self.assertEqual(rev["effort"], "high")
            self.assertTrue(rev["prompt"].startswith("MODE: REVIEW\n\n"))
            denied = rev["argv"][rev["argv"].index("--disallowedTools") + 1]
            self.assertIn("Edit", denied)
            self.assertNotIn("Bash", denied)

            scout = _extract_fake_result(by_id[3])
            self.assertEqual(scout["model"], "group/role-worker-code")
            self.assertIn("Scout Mode", scout["prompt"])
            self.assertIn("--disallowedTools", scout["argv"])

            smart = _extract_fake_result(by_id[4])
            self.assertEqual(smart["model"], "group/role-smart-worker")
            self.assertEqual(smart["effort"], "medium")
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
                            "arguments": {"prompt": "Bad effort", "effort": "extreme", "cwd": str(workdir)},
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
                            "arguments": {"prompt": "Bad effort", "effort": "extreme", "cwd": str(workdir)},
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

            with mock.patch.object(mcp_server, "LAUNCHER", fake), mock.patch.object(
                mcp_server, "CODEX_LAUNCHER", fake
            ), mock.patch.dict(
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir), "COMMLAUDE_HARNESS": "claude"}, clear=False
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
                os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir), "COMMLAUDE_HARNESS": "claude"}, clear=False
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

    def test_dual_harness_defaults_overrides_resume_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fake_claude = temp / "fake-claude"
            fake_codex = temp / "fake-codex"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fake_claude)
            _make_fake_codex_launcher(fake_codex)

            resps = _rpc_roundtrip(
                fake_claude,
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
                        "params": {
                            "name": "run_reviewer",
                            "arguments": {"prompt": "Check diff", "effort": "medium", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "run_smart_worker",
                            "arguments": {
                                "prompt": "Read paper",
                                "effort": "xhigh",
                                "cwd": str(workdir),
                                "worktree": True,
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "run_critic", "arguments": {"prompt": "Audit claims", "cwd": str(workdir)}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {"name": "run_worker", "arguments": {"prompt": "Fix bug", "cwd": str(workdir)}},
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {
                            "name": "run_worker",
                            "arguments": {"prompt": "Fix bug via codex", "cwd": str(workdir), "harness": "codex"},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 7,
                        "method": "tools/call",
                        "params": {
                            "name": "run_smart_worker",
                            "arguments": {
                                "prompt": "Resume paper audit",
                                "cwd": str(workdir),
                                "session_id": "codex-thread-prev",
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 8,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Fallback to claude", "cwd": str(workdir), "harness": "claude"},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 9,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Bad harness", "cwd": str(workdir), "harness": "unknown"},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 10,
                        "method": "tools/call",
                        "params": {
                            "name": "run_smart_worker",
                            "arguments": {
                                "prompt": "Resume with bypass and no web",
                                "cwd": str(workdir),
                                "session_id": "codex-thread-bypass",
                                "permission_mode": "bypassPermissions",
                                "web_search": "disabled",
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 11,
                        "method": "tools/call",
                        "params": {
                            "name": "run_critic",
                            "arguments": {
                                "prompt": "Resume read-only critic",
                                "cwd": str(workdir),
                                "session_id": "codex-thread-ro",
                                "web_search": "cached",
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 12,
                        "method": "tools/call",
                        "params": {
                            "name": "run_smart_worker",
                            "arguments": {
                                "prompt": "Claude no web",
                                "cwd": str(workdir),
                                "harness": "claude",
                                "web_search": "disabled",
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 13,
                        "method": "tools/call",
                        "params": {
                            "name": "run_smart_worker",
                            "arguments": {
                                "prompt": "Bad web_search",
                                "cwd": str(workdir),
                                "web_search": "unlimited",
                            },
                        },
                    },
                ],
                log_dir=log_dir,
                codex_launcher=fake_codex,
            )
            by_id = {r["id"]: r for r in resps}

            # Default codex roles: astra, reviewer, smart_worker, critic
            astra = _extract_fake_result(by_id[1])
            self.assertEqual(astra["harness"], "codex")
            self.assertEqual(astra["argv"][0], "exec")
            self.assertEqual(astra["argv"][astra["argv"].index("-s") + 1], "read-only")
            self.assertIn('web_search="live"', astra["argv"])
            self.assertIn('model_reasoning_effort="xhigh"', astra["argv"])
            self.assertTrue(any(arg.startswith("developer_instructions=") for arg in astra["argv"]))
            self.assertIn("harness: codex", by_id[1]["result"]["content"][0]["text"])
            self.assertIn("session_id: codex-thread-5678", by_id[1]["result"]["content"][0]["text"])
            self.assertIn("tokens: in=4200 cached=1024 out=88 reasoning=40", by_id[1]["result"]["content"][0]["text"])

            sup = _extract_fake_result(by_id[2])
            self.assertEqual(sup["harness"], "codex")
            self.assertEqual(sup["argv"][sup["argv"].index("-s") + 1], "read-only")
            self.assertIn('web_search="disabled"', sup["argv"])
            self.assertIn('model_reasoning_effort="medium"', sup["argv"])

            smart = _extract_fake_result(by_id[3])
            self.assertEqual(smart["harness"], "codex")
            self.assertEqual(smart["argv"][smart["argv"].index("-s") + 1], "workspace-write")
            self.assertIn('web_search="live"', smart["argv"])
            self.assertIn('model_reasoning_effort="xhigh"', smart["argv"])
            self.assertIn("--worktree", smart["argv"])

            critic = _extract_fake_result(by_id[4])
            self.assertEqual(critic["harness"], "codex")
            self.assertEqual(critic["argv"][critic["argv"].index("-s") + 1], "read-only")
            self.assertIn('web_search="live"', critic["argv"])
            self.assertIn('model_reasoning_effort="high"', critic["argv"])

            # Default claude role: run_worker
            worker_default = _extract_fake_result(by_id[5])
            self.assertIn("harness: claude", by_id[5]["result"]["content"][0]["text"])
            self.assertIn("--agent", worker_default["argv"])

            # Per-call override: run_worker -> codex
            worker_codex = _extract_fake_result(by_id[6])
            self.assertEqual(worker_codex["harness"], "codex")
            self.assertEqual(worker_codex["argv"][worker_codex["argv"].index("-s") + 1], "workspace-write")

            # Codex resume path preserves sandbox BEFORE `resume` subcommand
            resumed = _extract_fake_result(by_id[7])
            self.assertEqual(resumed["argv"][:4], ["exec", "-s", "workspace-write", "resume"])
            self.assertIn("codex-thread-prev", resumed["argv"])
            self.assertIn('web_search="live"', resumed["argv"])
            self.assertFalse(any(arg.startswith("developer_instructions=") for arg in resumed["argv"]))
            resumed_job_id = _extract_header_field(by_id[7], "job_id")
            resumed_meta = json.loads((log_dir / f"{resumed_job_id}.json").read_text(encoding="utf-8"))
            self.assertEqual(resumed_meta["permission_mode"], "workspace-write")

            # Per-call override: ask_astra -> claude
            astra_claude = _extract_fake_result(by_id[8])
            self.assertIn("harness: claude", by_id[8]["result"]["content"][0]["text"])
            self.assertIn("--disallowedTools", astra_claude["argv"])

            # Invalid harness rejected
            self.assertTrue(by_id[9]["result"]["isError"])
            self.assertIn("harness", by_id[9]["result"]["content"][0]["text"])

            # Codex resume with bypassPermissions + web_search="disabled"
            resumed_bypass = _extract_fake_result(by_id[10])
            self.assertEqual(resumed_bypass["argv"][:4], ["exec", "-s", "danger-full-access", "resume"])
            self.assertIn('web_search="disabled"', resumed_bypass["argv"])
            self.assertIn("codex-thread-bypass", resumed_bypass["argv"])

            # Codex resume on read-only role with web_search="cached"
            resumed_ro = _extract_fake_result(by_id[11])
            self.assertEqual(resumed_ro["argv"][:4], ["exec", "-s", "read-only", "resume"])
            self.assertIn('web_search="cached"', resumed_ro["argv"])
            self.assertIn("codex-thread-ro", resumed_ro["argv"])

            # Claude harness with web_search="disabled" disallows WebSearch & WebFetch
            claude_noweb = _extract_fake_result(by_id[12])
            self.assertIn("--disallowedTools", claude_noweb["argv"])
            disallowed_tools = claude_noweb["argv"][claude_noweb["argv"].index("--disallowedTools") + 1].split(",")
            self.assertIn("WebSearch", disallowed_tools)
            self.assertIn("WebFetch", disallowed_tools)

            # Invalid web_search rejected
            self.assertTrue(by_id[13]["result"]["isError"])
            self.assertIn("web_search", by_id[13]["result"]["content"][0]["text"])

            # Codex error handling (turn.failed)
            fail_codex = temp / "fail-codex"
            _make_fake_codex_launcher(fail_codex, fail=True)
            fail_resps = _rpc_roundtrip(
                fake_claude,
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "run_critic", "arguments": {"prompt": "Fail please", "cwd": str(workdir)}},
                    }
                ],
                log_dir=log_dir,
                codex_launcher=fail_codex,
            )
            self.assertTrue(fail_resps[0]["result"]["isError"])
            self.assertIn("simulated codex error", fail_resps[0]["result"]["content"][0]["text"])

            # Cross-process recovery for persisted Codex JSONL log
            with mock.patch.dict(os.environ, {"COMMLAUDE_LOG_DIR": str(log_dir)}, clear=False):
                codex_ext_id = "20261209-000000-critic-dead02"
                ext_stdout = log_dir / f"{codex_ext_id}.stdout.log"
                ext_stderr = log_dir / f"{codex_ext_id}.stderr.log"
                ext_result = log_dir / f"{codex_ext_id}.result.txt"
                ext_stdout.write_text(
                    json.dumps({"type": "thread.started", "thread_id": "codex-rec-99"}) + "\n"
                    + json.dumps({"type": "turn.started"}) + "\n"
                    + json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Codex Recovered OK"}}) + "\n"
                    + json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1000, "output_tokens": 50}}) + "\n",
                    encoding="utf-8",
                )
                ext_stderr.write_text("", encoding="utf-8")
                mcp_server._atomic_write_json(
                    log_dir / f"{codex_ext_id}.json",
                    {
                        "job_id": codex_ext_id,
                        "tool": "run_critic",
                        "harness": "codex",
                        "agent": "critic",
                        "model": "group/role-critic",
                        "effort": "high",
                        "cwd": str(workdir),
                        "pid": 999998,
                        "pgid": 999998,
                        "status": "running",
                        "started_at": "2026-12-09T00:00:00Z",
                        "stdout_path": str(ext_stdout),
                        "stderr_path": str(ext_stderr),
                        "result_path": str(ext_result),
                    },
                )
                recovered = mcp_server.execute_tool("check_job", {"job_id": codex_ext_id})
                self.assertFalse(recovered["isError"])
                self.assertIn("status: done", recovered["content"][0]["text"])
                self.assertIn("harness: codex", recovered["content"][0]["text"])
                self.assertIn("codex-rec-99", recovered["content"][0]["text"])
                self.assertIn("Codex Recovered OK", recovered["content"][0]["text"])

    def test_codex_reconnecting_error_ultra_effort_and_alias(self) -> None:
        # 1. Transient WebSocket Reconnecting... notice followed by turn.completed must NOT mark is_error=True
        recovered_jsonl = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "codex-ws-1"}),
                json.dumps({"type": "turn.started"}),
                json.dumps(
                    {
                        "type": "error",
                        "message": "Reconnecting... 1/5 (stream disconnected before completion: connection lost mid-reply)",
                    }
                ),
                json.dumps(
                    {"type": "item.completed", "item": {"type": "agent_message", "text": "**Status:** `DONE`"}}
                ),
                json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 20}}),
            ]
        )
        parsed_ok = mcp_server._parse_codex_jsonl(recovered_jsonl)
        self.assertIsNotNone(parsed_ok)
        assert parsed_ok is not None
        self.assertFalse(parsed_ok["is_error"])
        self.assertEqual(parsed_ok["result"], "**Status:** `DONE`")

        # 2. Reconnecting... followed by turn.failed must still mark is_error=True
        failed_jsonl = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "codex-ws-2"}),
                json.dumps({"type": "turn.started"}),
                json.dumps({"type": "error", "message": "Reconnecting... 1/5 (stream disconnected)"}),
                json.dumps({"type": "turn.failed", "error": {"message": "max reconnects exceeded"}}),
            ]
        )
        parsed_fail = mcp_server._parse_codex_jsonl(failed_jsonl)
        self.assertIsNotNone(parsed_fail)
        assert parsed_fail is not None
        self.assertTrue(parsed_fail["is_error"])
        self.assertIn("max reconnects exceeded", parsed_fail["result"])

        # 3. Non-reconnecting top-level error remains fatal
        fatal_jsonl = json.dumps({"type": "error", "message": "model not found"})
        parsed_fatal = mcp_server._parse_codex_jsonl(fatal_jsonl)
        self.assertIsNotNone(parsed_fatal)
        assert parsed_fatal is not None
        self.assertTrue(parsed_fatal["is_error"])
        self.assertEqual(parsed_fatal["result"], "model not found")

        # 4. Default timeout is 900s, ultra effort is supported, and legacy run_supervisor aliases to run_reviewer
        self.assertEqual(mcp_server.DEFAULT_TIMEOUT, 900)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            fake_claude = temp / "fake-claude"
            fake_codex = temp / "fake-codex"
            log_dir = temp / "logs"
            workdir = temp / "repo"
            workdir.mkdir()
            _make_fake_launcher(fake_claude)
            _make_fake_codex_launcher(fake_codex)

            resps = _rpc_roundtrip(
                fake_claude,
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "ask_astra",
                            "arguments": {"prompt": "Hard problem", "effort": "ultra", "cwd": str(workdir)},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "run_supervisor",
                            "arguments": {"prompt": "Legacy caller diff check", "cwd": str(workdir)},
                        },
                    },
                ],
                log_dir=log_dir,
                codex_launcher=fake_codex,
            )
            by_id = {r["id"]: r for r in resps}
            astra_ultra = _extract_fake_result(by_id[1])
            self.assertIn('model_reasoning_effort="ultra"', astra_ultra["argv"])
            self.assertIn("\neffort: ultra\n", by_id[1]["result"]["content"][0]["text"])

            legacy_rev = _extract_fake_result(by_id[2])
            self.assertEqual(legacy_rev["model"], "group/role-reviewer")
            self.assertIn('model_reasoning_effort="high"', legacy_rev["argv"])
            self.assertIn("\neffort: high\n", by_id[2]["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
