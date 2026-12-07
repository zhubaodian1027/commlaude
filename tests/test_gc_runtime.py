from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GC_BIN = ROOT / "bin/orchestra-gc"
sys.path.insert(0, str(ROOT / "scripts"))
import gc_runtime  # noqa: E402
import mcp_server  # noqa: E402


def _set_old(path: Path, days_ago: float) -> None:
    ts = time.time() - days_ago * 86400.0
    os.utime(path, (ts, ts))


class GcRuntimeTests(unittest.TestCase):
    def test_prunes_old_jobs_sessions_caches_while_preserving_active_and_memory(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            temp = Path(tmp)
            log_dir = temp / "logs"
            config_dir = temp / ".claude"
            log_dir.mkdir()

            # 1. Active running job (current PID + matching identity) must NEVER be deleted even if old
            active_id = "20261101-000000-worker-active1"
            active_meta = log_dir / f"{active_id}.json"
            active_meta.write_text(
                json.dumps(
                    {
                        "job_id": active_id,
                        "status": "running",
                        "pid": os.getpid(),
                        "proc_identity": mcp_server._process_identity(os.getpid()) or "",
                    }
                ),
                encoding="utf-8",
            )
            active_out = log_dir / f"{active_id}.stdout.log"
            active_out.write_text("running", encoding="utf-8")
            _set_old(active_meta, 30)
            _set_old(active_out, 30)

            # 2. Three completed old jobs; with keep_jobs=1, only 2 oldest should be pruned
            for idx, age in enumerate((25, 20, 15), start=1):
                jid = f"2026110{idx}-000000-worker-old00{idx}"
                for suffix in (".json", ".stdout.log", ".stderr.log", ".result.txt"):
                    p = log_dir / f"{jid}{suffix}"
                    p.write_text('{"status": "done"}' if suffix == ".json" else "data" * 50, encoding="utf-8")
                    _set_old(p, age)

            # Lockfile must never be touched
            lock_file = log_dir / ".jobs.lock"
            lock_file.write_text("", encoding="utf-8")
            _set_old(lock_file, 60)

            # 3. Project sessions: old UUID pair pruned, fresh UUID kept, memory/ always preserved
            proj_dir = config_dir / "projects" / "-Users-test-proj"
            memory_dir = proj_dir / "memory"
            memory_dir.mkdir(parents=True)
            mem_file = memory_dir / "MEMORY.md"
            mem_file.write_text("important memory", encoding="utf-8")
            _set_old(mem_file, 60)
            _set_old(memory_dir, 60)

            old_uuid = "11111111-2222-3333-4444-555555555555"
            old_jsonl = proj_dir / f"{old_uuid}.jsonl"
            old_sub = proj_dir / old_uuid
            old_sub.mkdir()
            old_sub_file = old_sub / "sub.jsonl"
            old_jsonl.write_text("x" * 1024, encoding="utf-8")
            old_sub_file.write_text("y" * 2048, encoding="utf-8")
            _set_old(old_jsonl, 20)
            _set_old(old_sub_file, 20)
            _set_old(old_sub, 20)

            fresh_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            fresh_jsonl = proj_dir / f"{fresh_uuid}.jsonl"
            fresh_jsonl.write_text("recent", encoding="utf-8")

            # 4. Runtime cache file older than 7 days
            cache_dir = config_dir / "file-history"
            cache_dir.mkdir(parents=True)
            old_cache = cache_dir / "snap-1"
            old_cache.write_text("z" * 512, encoding="utf-8")
            _set_old(old_cache, 12)

            # Dry-run leaves everything untouched
            dry_proc = subprocess.run(
                [
                    str(GC_BIN),
                    "--dry-run",
                    "--days",
                    "7",
                    "--keep-jobs",
                    "1",
                    "--log-dir",
                    str(log_dir),
                    "--config-dir",
                    str(config_dir),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(dry_proc.returncode, 0, dry_proc.stderr)
            self.assertIn("mode: dry-run", dry_proc.stdout)
            self.assertIn("Would reclaim:", dry_proc.stdout)
            self.assertTrue(old_jsonl.exists())
            self.assertTrue((log_dir / "20261101-000000-worker-old001.json").exists())

            # Real apply prunes eligible old items and keeps active/memory/fresh/newest job
            apply_proc = subprocess.run(
                [
                    str(GC_BIN),
                    "--days",
                    "7",
                    "--keep-jobs",
                    "1",
                    "--log-dir",
                    str(log_dir),
                    "--config-dir",
                    str(config_dir),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(apply_proc.returncode, 0, apply_proc.stderr)
            self.assertIn("Reclaimed:", apply_proc.stdout)
            self.assertTrue(active_meta.exists())
            self.assertTrue(lock_file.exists())
            self.assertFalse((log_dir / "20261101-000000-worker-old001.json").exists())
            self.assertFalse((log_dir / "20261102-000000-worker-old002.json").exists())
            self.assertTrue((log_dir / "20261103-000000-worker-old003.json").exists())
            self.assertFalse(old_jsonl.exists())
            self.assertFalse(old_sub.exists())
            self.assertTrue(fresh_jsonl.exists())
            self.assertTrue(mem_file.exists())
            self.assertFalse(old_cache.exists())

    def test_rejects_invalid_args(self) -> None:
        bad = subprocess.run(
            [str(GC_BIN), "--days", "inf"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("Invalid arguments:", bad.stderr)


if __name__ == "__main__":
    unittest.main()
