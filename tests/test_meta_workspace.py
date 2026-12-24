"""Unit and CLI tests for HomeRepo v0.6 Meta Workspace capabilities:
- Declarative manifest.json & `homerepo ensure` on-demand clone
- Four-bucket cross-repo skills audit (`homerepo skills audit` & tidy integration)
- Parallel multi-agent git worktree helper (`homerepo wt`)
- CLAUDE.md thin pointer & `homerepo bootstrap-prompt`
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BIN = REPO_ROOT / "bin" / "homerepo"
sys.path.insert(0, str(REPO_ROOT / "lib"))

from homerepo.audit import audit_skills  # noqa: E402
from homerepo.manifest import sanitize_remote_url  # noqa: E402


def run_cmd(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, env=merged)


def run_cli(args: list[str], env: dict | None = None) -> subprocess.CompletedProcess[str]:
    return run_cmd([sys.executable, str(BIN), *args], env=env)


def init_git_repo_with_bare_remote(repo_dir: Path, bare_dir: Path) -> None:
    run_cmd(["git", "init", "--bare", "-b", "main", str(bare_dir)])
    repo_dir.mkdir(parents=True, exist_ok=True)
    run_cmd(["git", "init", "-b", "main"], cwd=repo_dir)
    run_cmd(["git", "config", "user.name", "Tester"], cwd=repo_dir)
    run_cmd(["git", "config", "user.email", "tester@example.com"], cwd=repo_dir)
    (repo_dir / "README.md").write_text(f"# {repo_dir.name}\n\nTest repo for Meta Workspace.\n", encoding="utf-8")
    run_cmd(["git", "add", "."], cwd=repo_dir)
    run_cmd(["git", "commit", "-m", "init"], cwd=repo_dir)
    run_cmd(["git", "remote", "add", "origin", str(bare_dir)], cwd=repo_dir)
    run_cmd(["git", "push", "-u", "origin", "main"], cwd=repo_dir)


class TestMetaWorkspace(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="homerepo_meta_test_"))
        self.ws_root = self.tmp / "homerepo_ws"
        self.data_dir = self.ws_root / "local"
        self.code_root = self.tmp / "code"
        self.remotes_root = self.tmp / "remotes"
        self.wt_root = self.tmp / "worktrees"
        self.home_dir = self.tmp / "fake_home"
        for d in (self.data_dir, self.code_root, self.remotes_root, self.wt_root, self.home_dir):
            d.mkdir(parents=True, exist_ok=True)

        cfg = {
            "code_roots": [str(self.code_root)],
            "exclude_names": [],
            "active_days": 14,
            "worktrees_root": str(self.wt_root),
            "aliases": {"alpha-app": ["阿尔法"]},
            "descriptions": {},
            "external_refs": {},
            "descriptions_file": None,
        }
        (self.data_dir / "homerepo.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.data_dir / "hosts.md").write_text("# Hosts\n", encoding="utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sanitize_remote_url(self) -> None:
        self.assertEqual(
            sanitize_remote_url("https://user:supersecret@github.com/org/repo.git"),
            "https://github.com/org/repo.git",
        )
        self.assertEqual(
            sanitize_remote_url("https://ghp_1234567890abcdefghij1234@github.com/org/repo.git"),
            "https://github.com/org/repo.git",
        )
        self.assertEqual(
            sanitize_remote_url("git@github.com:org/repo.git"),
            "git@github.com:org/repo.git",
        )
        # Reject a URL whose path itself contains an unstripped secret token
        self.assertEqual(
            sanitize_remote_url("https://example.com/ghp_1234567890abcdefghij1234/repo.git"),
            "",
        )

    def test_manifest_sync_preserve_and_ensure_clone(self) -> None:
        alpha = self.code_root / "alpha-app"
        bare = self.remotes_root / "alpha-app.git"
        init_git_repo_with_bare_remote(alpha, bare)

        # 1. Refresh populates local/manifest.json
        r_ref = run_cli(["refresh", str(self.data_dir), "--no-skills"])
        self.assertEqual(r_ref.returncode, 0, r_ref.stderr)
        self.assertIn("1 repos -> manifest.json", r_ref.stdout)

        manifest_path = self.data_dir / "manifest.json"
        self.assertTrue(manifest_path.is_file())
        mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(len(mdata["repos"]), 1)
        self.assertEqual(mdata["repos"][0]["name"], "alpha-app")
        self.assertEqual(mdata["repos"][0]["remote"], str(bare))

        # 2. Remove local clone; refresh preserves missing entry by default
        shutil.rmtree(alpha)
        r_ref2 = run_cli(["refresh", str(self.data_dir), "--no-skills"])
        self.assertEqual(r_ref2.returncode, 0, r_ref2.stderr)
        self.assertIn("1 missing locally", r_ref2.stdout)

        # 3. `homerepo show` points user to `homerepo ensure`
        r_show = run_cli(["show", "--dir", str(self.data_dir), "阿尔法"])
        self.assertNotEqual(r_show.returncode, 0)
        self.assertIn("homerepo ensure alpha-app", r_show.stderr)

        # 4. `homerepo ensure` status & dry-run
        r_st = run_cli(["ensure", "--dir", str(self.data_dir), "--json"])
        self.assertEqual(r_st.returncode, 0, r_st.stderr)
        st = json.loads(r_st.stdout)
        self.assertEqual(st["mode"], "status")
        self.assertEqual(st["missing"], 1)

        r_dry = run_cli(["ensure", "--dir", str(self.data_dir), "--dry-run", "--json", "阿尔法"])
        self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
        dry = json.loads(r_dry.stdout)
        self.assertEqual(dry["would_clone"], 1)
        self.assertFalse(alpha.exists())

        # 5. Actual clone restores missing repo by alias
        r_cl = run_cli(["ensure", "--dir", str(self.data_dir), "--json", "阿尔法"])
        self.assertEqual(r_cl.returncode, 0, r_cl.stderr)
        cl = json.loads(r_cl.stdout)
        self.assertEqual(cl["cloned"], 1)
        self.assertTrue((alpha / "README.md").is_file())

        # 6. Running ensure again reports present
        r_again = run_cli(["ensure", "--dir", str(self.data_dir), "--json", "alpha-app"])
        self.assertEqual(r_again.returncode, 0, r_again.stderr)
        self.assertEqual(json.loads(r_again.stdout)["present"], 1)

        # 7. --prune-manifest removes missing entries explicitly
        shutil.rmtree(alpha)
        r_prune = run_cli(["refresh", str(self.data_dir), "--no-skills", "--prune-manifest"])
        self.assertEqual(r_prune.returncode, 0, r_prune.stderr)
        mdata2 = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(mdata2["repos"], [])

    def test_four_bucket_skills_audit_and_tidy(self) -> None:
        repo_a = self.code_root / "repo-a"
        repo_b = self.code_root / "repo-b"
        repo_a.mkdir()
        repo_b.mkdir()

        ws_skills = self.ws_root / ".agents" / "skills"
        ws_skills.mkdir(parents=True)

        # 1. Auto-generated p-repo-a (should be excluded from audit)
        p_gen = ws_skills / "p-repo-a"
        p_gen.mkdir()
        (p_gen / "SKILL.md").write_text("---\nname: p-repo-a\nmetadata:\n  managed_by: homerepo\n---\n", encoding="utf-8")

        # 2. Shared skill via symlink from Meta Workspace -> repo-a (single realpath => shared, NOT duplicate)
        src_shared = repo_a / ".agents" / "skills" / "writing-core"
        src_shared.mkdir(parents=True)
        (src_shared / "SKILL.md").write_text("# Writing Core\nShared v1\n", encoding="utf-8")
        (ws_skills / "writing-core").symlink_to(src_shared)

        # 3. Repo-specific skill in repo-a only
        repo_only = repo_a / ".agents" / "skills" / "a-deploy"
        repo_only.mkdir(parents=True)
        (repo_only / "SKILL.md").write_text("# Deploy A\n", encoding="utf-8")

        # 4. Duplicate (diverged) skill across repo-a and repo-b
        dup_a = repo_a / ".agents" / "skills" / "code-review"
        dup_b = repo_b / ".claude" / "skills" / "code-review"
        dup_a.mkdir(parents=True)
        dup_b.mkdir(parents=True)
        (dup_a / "SKILL.md").write_text("# Code Review v1\n", encoding="utf-8")
        time.sleep(0.02)
        (dup_b / "SKILL.md").write_text("# Code Review v2 (updated)\n", encoding="utf-8")

        # 5. Duplicate (identical) skill across repo-a and repo-b
        id_a = repo_a / ".agents" / "skills" / "lint-rules"
        id_b = repo_b / ".agents" / "skills" / "lint-rules"
        id_a.mkdir(parents=True)
        id_b.mkdir(parents=True)
        (id_a / "SKILL.md").write_text("# Same Lint\n", encoding="utf-8")
        (id_b / "SKILL.md").write_text("# Same Lint\n", encoding="utf-8")

        # 6. User-installed skill under fake_home/.agents/skills
        user_sk = self.home_dir / ".agents" / "skills" / "ext-tool"
        user_sk.mkdir(parents=True)
        (user_sk / "SKILL.md").write_text("# External Tool\n", encoding="utf-8")

        projects = [
            {"name": "repo-a", "path": str(repo_a)},
            {"name": "repo-b", "path": str(repo_b)},
        ]
        report = audit_skills(
            projects,
            self.data_dir,
            repo_root=self.ws_root,
            home_dir=self.home_dir,
            include_user_dirs=True,
        )
        s = report["summary"]
        self.assertEqual(s["shared"], 1)
        self.assertEqual(s["repo_specific"], 1)
        self.assertEqual(s["installed"], 1)
        self.assertEqual(s["duplicate"], 2)
        self.assertEqual(s["duplicate_diverged"], 1)
        self.assertEqual(s["duplicate_identical"], 1)

        self.assertEqual(report["shared"][0]["name"], "writing-core")
        self.assertTrue(report["shared"][0]["symlinked"])
        self.assertEqual(report["duplicate"][0]["name"], "code-review")
        self.assertEqual(report["duplicate"][0]["status"], "diverged")
        self.assertEqual(report["duplicate"][1]["name"], "lint-rules")
        self.assertEqual(report["duplicate"][1]["status"], "identical")

        # CLI `skills audit --no-user --json` & `tidy --json` integration
        r_aud = run_cli(["skills", "audit", "--dir", str(self.data_dir), "--no-user", "--json"])
        self.assertEqual(r_aud.returncode, 0, r_aud.stderr)
        aud_json = json.loads(r_aud.stdout)
        self.assertEqual(aud_json["summary"]["duplicate"], 2)

        r_tidy = run_cli(["tidy", str(self.data_dir), "--live", "--json"])
        self.assertEqual(r_tidy.returncode, 0, r_tidy.stderr)
        tidy_json = json.loads(r_tidy.stdout)
        self.assertEqual(tidy_json["summary"]["duplicate_skills"], 2)
        self.assertGreaterEqual(tidy_json["summary"]["actionable_count"], 2)

    def test_worktree_add_list_dirty_guard_and_remove(self) -> None:
        alpha = self.code_root / "alpha-app"
        bare = self.remotes_root / "alpha-app.git"
        init_git_repo_with_bare_remote(alpha, bare)

        # 1. Add worktree
        r_add = run_cli(["wt", "add", "--dir", str(self.data_dir), "--json", "alpha-app", "Fix Auth!"])
        self.assertEqual(r_add.returncode, 0, r_add.stderr)
        add_data = json.loads(r_add.stdout)
        self.assertEqual(add_data["status"], "created")
        self.assertEqual(add_data["branch"], "wt/fix-auth")
        wt_path = Path(add_data["path"])
        self.assertTrue(wt_path.is_dir())
        self.assertTrue(str(wt_path).startswith(str(self.wt_root.resolve())))

        # 2. Idempotent second add returns exists
        r_add2 = run_cli(["wt", "add", "--dir", str(self.data_dir), "--json", "alpha-app", "fix-auth"])
        self.assertEqual(r_add2.returncode, 0, r_add2.stderr)
        self.assertEqual(json.loads(r_add2.stdout)["status"], "exists")

        # 3. Make worktree dirty and verify list + safe refusal on remove
        (wt_path / "wip.txt").write_text("uncommitted work\n", encoding="utf-8")
        r_list = run_cli(["wt", "list", "--dir", str(self.data_dir), "--json", "alpha-app"])
        self.assertEqual(r_list.returncode, 0, r_list.stderr)
        listed = json.loads(r_list.stdout)["worktrees"]
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["dirty"])
        self.assertEqual(listed[0]["branch"], "wt/fix-auth")

        r_rm_block = run_cli(["wt", "remove", "--dir", str(self.data_dir), "alpha-app", "fix-auth"])
        self.assertNotEqual(r_rm_block.returncode, 0)
        self.assertIn("uncommitted change", r_rm_block.stderr)

        # 4. Force remove + delete branch cleans everything up
        r_rm = run_cli(
            ["wt", "remove", "--dir", str(self.data_dir), "--force", "--delete-branch", "--json", "alpha-app", "fix-auth"]
        )
        self.assertEqual(r_rm.returncode, 0, r_rm.stderr)
        rm_data = json.loads(r_rm.stdout)
        self.assertEqual(rm_data["status"], "removed")
        self.assertTrue(rm_data["branch_deleted"])
        self.assertFalse(wt_path.exists())

    def test_claude_pointer_and_bootstrap_prompt(self) -> None:
        claude_md = REPO_ROOT / "CLAUDE.md"
        self.assertTrue(claude_md.is_file())
        self.assertIn("@AGENTS.md", claude_md.read_text(encoding="utf-8"))

        r_bp = run_cli(["bootstrap-prompt"])
        self.assertEqual(r_bp.returncode, 0, r_bp.stderr)
        self.assertIn("Meta Workspace", r_bp.stdout)
        self.assertIn("homerepo skills audit", r_bp.stdout)
        self.assertIn("homerepo doctor --strict", r_bp.stdout)

        r_bp_zh = run_cli(["bootstrap-prompt", "--lang", "zh"])
        self.assertEqual(r_bp_zh.returncode, 0, r_bp_zh.stderr)
        self.assertIn("元工作区", r_bp_zh.stdout)
        self.assertIn("homerepo skills audit", r_bp_zh.stdout)


if __name__ == "__main__":
    unittest.main()
