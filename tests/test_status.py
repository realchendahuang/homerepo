"""Unit tests for whole-machine cockpit `homerepo status`, `tidy --system`, and doctor remote warning."""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from homerepo import cli, doctor, status  # noqa: E402


def _init_git(repo: Path, *, with_remote: bool = False) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Tester",
        "GIT_AUTHOR_EMAIL": "tester@example.com",
        "GIT_COMMITTER_NAME": "Tester",
        "GIT_COMMITTER_EMAIL": "tester@example.com",
    }
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True, env=env)
    (repo / "README.md").write_text("# Test\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True, env=env)
    if with_remote:
        subprocess.run(
            ["git", "remote", "add", "origin", "https://example.com/test/repo.git"],
            cwd=str(repo),
            check=True,
            capture_output=True,
            env=env,
        )


class TestStatusAndDoctorRemote(unittest.TestCase):
    def test_disk_usage_warnings(self) -> None:
        gib = 1024 ** 3
        fake_map = {
            "/": SimpleNamespace(total=500 * gib, used=300 * gib, free=200 * gib),
            "/System/Volumes/Data": SimpleNamespace(total=500 * gib, used=460 * gib, free=40 * gib),
        }
        res = status.check_disk_usage(
            ("/", "/System/Volumes/Data"),
            min_free_gib=50.0,
            max_used_pct=85.0,
            usage_fn=lambda p: fake_map[p],
        )
        self.assertEqual(len(res), 2)
        self.assertFalse(res[0]["warning"])
        self.assertEqual(res[0]["used_pct"], 60.0)
        self.assertTrue(res[1]["warning"])
        self.assertEqual(len(res[1]["warnings"]), 2)

    def test_launchctl_parser_filters_apple_and_flags_nonzero(self) -> None:
        sample = "\n".join(
            [
                "PID\tStatus\tLabel",
                "123\t0\tcom.apple.Finder",
                "-\t78\tcom.apple.broken",
                "456\t0\tcom.example.daemon",
                "-\t0\tcom.example.idle",
                "-\t127\tcom.example.failed",
                "-\t-15\tio.example.sigterm",
                "999\t0\tapplication.com.apple.Safari.1",
            ]
        )
        res = status.parse_launchctl_output(sample)
        self.assertTrue(res["available"])
        self.assertEqual(res["total"], 4)
        self.assertEqual(res["running"], 1)
        self.assertEqual(res["idle"], 3)
        self.assertEqual([a["label"] for a in res["alerts"]], ["com.example.failed", "io.example.sigterm"])

    def test_ssh_control_plane_skips_secrets_keys_and_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ssh = Path(tmp) / ".ssh"
            (ssh / "docs" / "archive").mkdir(parents=True)
            (ssh / "secrets").mkdir(parents=True)
            (ssh / "backups").mkdir(parents=True)
            (ssh / "keys").mkdir(parents=True)
            (ssh / "ops").mkdir(parents=True)

            # Required docs (one present, one missing)
            (ssh / "docs" / "README.md").write_text("# SSH Docs\nSee /Users/olduser/old\n", encoding="utf-8")
            # Active ops doc clean
            (ssh / "ops" / "health.md").write_text("# Clean\n", encoding="utf-8")
            # Files that MUST NEVER be read / flagged for legacy path
            (ssh / "docs" / "archive" / "old.md").write_text("/Users/olduser/archive\n", encoding="utf-8")
            (ssh / "secrets" / "api.env").write_text("/Users/olduser/secret\n", encoding="utf-8")
            (ssh / "backups" / "backup.md").write_text("/Users/olduser/backup\n", encoding="utf-8")
            (ssh / "keys" / "extra.key").write_text("/Users/olduser/key\n", encoding="utf-8")
            (ssh / "guests").mkdir(parents=True)
            (ssh / "guests" / "visitor1_ed25519").write_text("/Users/olduser/guestkey\n", encoding="utf-8")
            (ssh / "ops" / "deploy_rsa").write_text("/Users/olduser/rsakey\n", encoding="utf-8")
            (ssh / "id_ed25519").write_text("/Users/olduser/private\n", encoding="utf-8")
            # Weird filename containing pipe
            (ssh / "weird|name.txt").write_text("hi\n", encoding="utf-8")

            res = status.check_ssh_control_plane(ssh, legacy_markers=("/Users/olduser/",))
            self.assertTrue(res["exists"])
            self.assertEqual(res["missing_docs"], [])
            self.assertEqual(res["docs_present"], {})
            self.assertEqual(res["weird_filenames"], ["'weird|name.txt'"])
            self.assertEqual(
                [h["path"] for h in res["legacy_hits"]],
                ["docs/README.md"],
            )
            self.assertGreater(res["total_bytes"], 0)

    def test_home_radar_and_homerepo_self_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            home.mkdir()
            (home / "Desktop").mkdir()
            (home / "Documents").mkdir()
            (home / "code").mkdir()
            (home / ".hidden-backup").mkdir()
            (home / "Default-Workspace").mkdir()
            (home / "app-auth-backup-20260101").mkdir()
            (home / "mos-diag").mkdir()
            (home / "test.txt").write_text("", encoding="utf-8")

            radar = status.check_home_radar(home)
            names = [c["name"] for c in radar["candidates"]]
            self.assertEqual(
                names,
                ["app-auth-backup-20260101", "Default-Workspace", "mos-diag", "test.txt"],
            )

            repo_no_remote = base / "homerepo_local"
            _init_git(repo_no_remote, with_remote=False)
            (repo_no_remote / "dirty.txt").write_text("wip\n", encoding="utf-8")
            self_no = status.check_homerepo_self(repo_no_remote)
            self.assertTrue(self_no["dirty"])
            self.assertEqual(self_no["dirty_count"], 1)
            self.assertFalse(self_no["has_remote"])
            self.assertTrue(self_no["remote_warning"])

            repo_with_remote = base / "homerepo_remote"
            _init_git(repo_with_remote, with_remote=True)
            self_yes = status.check_homerepo_self(repo_with_remote)
            self.assertTrue(self_yes["has_remote"])
            self.assertFalse(self_yes["remote_warning"])
            self.assertEqual(self_yes["remotes"], ["origin"])

    def test_report_formatting_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            ssh = home / ".ssh"
            (ssh / "docs").mkdir(parents=True)
            (ssh / "docs" / "README.md").write_text("# OK\n", encoding="utf-8")
            (ssh / "docs" / "proxy-status.md").write_text("# OK\n", encoding="utf-8")
            repo = base / "homerepo"
            _init_git(repo, with_remote=False)

            gib = 1024 ** 3
            fake_tidy = {
                "summary": {
                    "total_projects": 10,
                    "dirty_total": 2,
                    "stale_dirty": 1,
                    "unpushed": 3,
                    "no_remote": 1,
                    "stale_asks": 4,
                    "state_over_limit": 0,
                    "state_missing_active": 5,
                    "cold_repos": 2,
                    "actionable_count": 14,
                },
                "cached": True,
            }
            report = status.build_status_report(
                repo_root=repo,
                home_dir=home,
                ssh_dir=ssh,
                disk_paths=("/",),
                disk_usage_fn=lambda _: SimpleNamespace(total=200 * gib, used=100 * gib, free=100 * gib),
                launchctl_output="PID\tStatus\tLabel\n100\t0\tcom.example.ok\n",
                tidy_report=fake_tidy,
                today=datetime.date(2026, 12, 22),
            )
            encoded = json.dumps(report, ensure_ascii=False)
            self.assertIn("homerepo: no git remote configured", encoded)
            text = status.format_status_report(report)
            self.assertIn("# HomeRepo Machine Status (2026-12-22)", text)
            self.assertIn("100.0 GiB used / 200.0 GiB total (50.0% used, 100.0 GiB free)", text)
            self.assertIn("1 running / 1 total (0 non-zero exit alert(s))", text)
            self.assertIn("total: 10 · dirty: 2 · unpushed: 3", text)
            self.assertIn("missing STATE: 5", text)

            text_no_tidy = status.format_status_report(report, include_tidy=False)
            self.assertNotIn("## Repos Tidy Summary", text_no_tidy)

    def test_cli_status_and_tidy_system_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data_dir = base / "local"
            code_dir = base / "code"
            data_dir.mkdir()
            code_dir.mkdir()
            (data_dir / "homerepo.json").write_text(
                json.dumps({"code_roots": [str(code_dir)]}),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["status", "--dir", str(data_dir), "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            for key in ("disk", "launchagents", "ssh", "homerepo", "home_radar", "tidy_summary", "warnings"):
                self.assertIn(key, payload)

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = cli.main(["tidy", str(data_dir), "--system", "--json"])
            self.assertEqual(rc2, 0)
            tidy_payload = json.loads(buf2.getvalue())
            self.assertIn("summary", tidy_payload)
            self.assertIn("system", tidy_payload)
            self.assertIn("disk", tidy_payload["system"])

    def test_doctor_repo_remote_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            no_rem = base / "no_rem"
            _init_git(no_rem, with_remote=False)
            self.assertEqual(doctor.check_repo_remote(no_rem), (False, []))

            with_rem = base / "with_rem"
            _init_git(with_rem, with_remote=True)
            self.assertEqual(doctor.check_repo_remote(with_rem), (True, ["origin"]))


if __name__ == "__main__":
    unittest.main()
