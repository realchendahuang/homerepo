#!/usr/bin/env python3
"""Standard-library unittest suite for HomeRepo CLI."""

from __future__ import annotations

import contextlib
import datetime
import io
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "bin" / "homerepo"


def load_homerepo_module():
    loader = importlib.machinery.SourceFileLoader("homerepo_cli", str(CLI_PATH))
    spec = importlib.util.spec_from_loader("homerepo_cli", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


homerepo = load_homerepo_module()


def run_cli(args: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(CLI_PATH), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )


def init_git_repo(repo_dir: Path, commit_date: str, dirty: bool = False) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test Author",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "GIT_AUTHOR_DATE": f"{commit_date}T12:00:00+0000",
            "GIT_COMMITTER_DATE": f"{commit_date}T12:00:00+0000",
        }
    )
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True, env=env)
    (repo_dir / "README.md").touch(exist_ok=True)
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True, capture_output=True, env=env)
    subprocess.run(
        ["git", "commit", "-m", "chore: initial commit"],
        cwd=str(repo_dir),
        check=True,
        capture_output=True,
        env=env,
    )
    if dirty:
        (repo_dir / "wip.txt").write_text("uncommitted work\n", encoding="utf-8")


class HomeRepoUnitAndCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.code_root = self.root / "code"
        self.code_root.mkdir()
        self.data_dir = self.root / "local_data"

        # Isolated global gitconfig + ignore file containing .homerepo/
        self.global_ignore = self.root / "global_ignore"
        self.global_ignore.write_text("# test global ignore\n.homerepo/\n", encoding="utf-8")
        self.gitconfig = self.root / "gitconfig"
        self.gitconfig.write_text(
            f"[core]\n\texcludesfile = {self.global_ignore}\n",
            encoding="utf-8",
        )
        self.git_env = {"GIT_CONFIG_GLOBAL": str(self.gitconfig)}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _create_fixture_workspace(self) -> None:
        today = datetime.date.today()
        recent_date = (today - datetime.timedelta(days=2)).isoformat()
        old_date = (today - datetime.timedelta(days=60)).isoformat()

        # 1. Active dirty repo with .homerepo/STATE.md and AGENTS.md
        r_crm = self.code_root / "acme-sales-crm"
        r_crm.mkdir()
        (r_crm / "README.md").write_text(
            "# Acme Sales CRM\n\n面向全球出海团队的全渠道 AI 售前与外贸客户运营 CRM 系统。\n",
            encoding="utf-8",
        )
        (r_crm / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        init_git_repo(r_crm, recent_date, dirty=True)
        (r_crm / ".homerepo").mkdir()
        (r_crm / ".homerepo" / "STATE.md").write_text(
            "# STATE · acme-sales-crm\n\n"
            "## 一句话定位与架构\n"
            "- 外贸售前与多渠道客户运营工作台（PostgreSQL 17 + React 19）。\n\n"
            "## 下一步\n"
            "1. 完成支付回调回归测试。\n",
            encoding="utf-8",
        )

        # 2. Old repo WITH orbital/PROJECT_STATE.md and orbital/ASKS.md -> still ACTIVE
        r_quota = self.code_root / "quota-telemetry"
        r_quota.mkdir()
        (r_quota / "README.md").write_text(
            "# Quota Telemetry\n\n面向开发者的本机遥测中心、配额监控与 SQLite 账单分析工具。\n",
            encoding="utf-8",
        )
        init_git_repo(r_quota, old_date, dirty=False)
        (r_quota / "orbital").mkdir()
        (r_quota / "orbital" / "PROJECT_STATE.md").write_text(
            "# STATE · quota-telemetry\n\n## 当前焦点\n- 配额监控与多账号遥测采集已完成。\n",
            encoding="utf-8",
        )
        (r_quota / "orbital" / "ASKS.md").write_text(
            "# ASKS\n- open due:2026-12-25 ab12cd 是否开启 SQLite WAL 归档？\n",
            encoding="utf-8",
        )

        # 3. Cold repo with HTML tags (<strong>, <br>) in README
        r_dir = self.code_root / "indie-site-index"
        r_dir.mkdir()
        (r_dir / "README.md").write_text(
            "# Indie Site Index\n\n"
            '<p align="center">\n'
            "  <strong>一份人工逐条整理的个人网站目录。</strong><br>\n"
            "  收录独立博客与数字花园。\n"
            "</p>\n",
            encoding="utf-8",
        )
        init_git_repo(r_dir, old_date, dirty=False)

        # 4. Cold repo with HTML badges + nav link bar in README
        r_droid = self.code_root / "droid-cleaner"
        r_droid.mkdir()
        (r_droid / "README.md").write_text(
            '<p align="center">\n'
            '  <img src="logo.svg" width="64" />\n'
            "</p>\n"
            '<h1 align="center">DroidCleaner</h1>\n'
            '<p align="center">\n'
            '  <a href="https://example.com"><img src="badge.svg" alt="CI"></a>\n'
            "</p>\n"
            '<p align="center">\n'
            '  简体中文 · <a href="README.en.md">English</a> · <a href="PROMPT.md">一键提示词</a> · <a href="docs/guide.md">避坑手册</a>\n'
            "</p>\n\n"
            "面向 **全品牌 Android 手机** 的 **免 Root ADB 优化助手与可视化工作台**。\n",
            encoding="utf-8",
        )
        init_git_repo(r_droid, old_date, dirty=False)

        # 5. Excluded archive folder
        r_arch = self.code_root / "_archived-forks"
        r_arch.mkdir()
        (r_arch / "README.md").write_text("Archived forks placeholder.\n", encoding="utf-8")

        # Initialize HomeRepo data_dir & write config
        res = run_cli(["init", str(self.data_dir)], self.git_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        cfg = {
            "code_roots": [str(self.code_root)],
            "exclude_names": ["_archived-forks"],
            "active_days": 14,
            "aliases": {
                "acme-sales-crm": ["出海CRM", "crm-web"],
                "qt": "quota-telemetry",
            },
            "external_refs": {},
            "descriptions_file": None,
        }
        (self.data_dir / "homerepo.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_init_creates_templates_and_keeps_existing(self) -> None:
        res1 = run_cli(["init", str(self.data_dir)], self.git_env)
        self.assertEqual(res1.returncode, 0, res1.stderr)
        for fname in (
            "homerepo.json",
            "profile.md",
            "machine.md",
            "domains.md",
            "hosts.md",
            "system/README.md",
            "system/services.md",
            "system/storage.md",
            "system/ops-runbook.md",
        ):
            self.assertTrue((self.data_dir / fname).is_file(), f"missing {fname}")

        custom_profile = "# Custom Profile\n- Keep my edits intact.\n"
        (self.data_dir / "profile.md").write_text(custom_profile, encoding="utf-8")
        custom_hosts = "# Custom Hosts\n"
        (self.data_dir / "hosts.md").write_text(custom_hosts, encoding="utf-8")

        res2 = run_cli(["init", str(self.data_dir)], self.git_env)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertIn("kept existing:", res2.stdout)
        self.assertEqual((self.data_dir / "profile.md").read_text(encoding="utf-8"), custom_profile)
        self.assertEqual((self.data_dir / "hosts.md").read_text(encoding="utf-8"), custom_hosts)

    def test_html_and_nav_line_cleaning(self) -> None:
        readme_md_nav = self.root / "nav_readme.md"
        readme_md_nav.write_text(
            "# Demo\n\n"
            "[English](README.en.md) | [简体中文](README.md) | [Docs](docs/)\n"
            '<a href="#start">🚀 快速开始</a> ·\n'
            "基于 [Hono](https://hono.dev) 与 Workers 的轻量边缘 API 服务。\n",
            encoding="utf-8",
        )
        summary = homerepo.first_meaningful_line(readme_md_nav)
        self.assertEqual(summary, "基于 Hono 与 Workers 的轻量边缘 API 服务。")

        readme_inline_html = self.root / "html_readme.md"
        readme_inline_html.write_text(
            '<p align="center"><strong>零依赖 &amp; 极简工作台。</strong><br/></p>\n',
            encoding="utf-8",
        )
        summary2 = homerepo.first_meaningful_line(readme_inline_html)
        self.assertEqual(summary2, "零依赖 & 极简工作台。")
        self.assertNotIn("<", summary2)

    def test_refresh_layering_html_cleaning_and_excludes(self) -> None:
        self._create_fixture_workspace()
        res = run_cli(["refresh", str(self.data_dir)], self.git_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("4 projects -> projects.md", res.stdout)
        self.assertIn("1 open asks -> asks.md", res.stdout)

        projects_md = (self.data_dir / "projects.md").read_text(encoding="utf-8")
        # Excluded dir absent
        self.assertNotIn("_archived-forks", projects_md)
        # Zero residual HTML tags in rendered summaries
        self.assertNotIn("<strong", projects_md)
        self.assertNotIn("<a href", projects_md)
        self.assertNotIn("<br", projects_md)
        # Clean extracted summaries
        self.assertIn("一份人工逐条整理的个人网站目录。", projects_md)
        self.assertIn("免 Root ADB 优化助手与可视化工作台", projects_md)

        # Layered sections present & properly split
        active_marker = "## 活跃主力项目"
        cold_marker = "## 其余冷仓"
        self.assertIn(active_marker, projects_md)
        self.assertIn(cold_marker, projects_md)
        active_part, cold_part = projects_md.split(cold_marker, 1)
        self.assertIn("**acme-sales-crm**", active_part)
        self.assertIn("**quota-telemetry**", active_part)
        self.assertIn("### 原地 STATE 摘要", active_part)
        self.assertIn("**indie-site-index**", cold_part)
        self.assertIn("**droid-cleaner**", cold_part)
        self.assertNotIn("**indie-site-index**", active_part)

    def test_route_chinese_english_aliases_and_fuzzy(self) -> None:
        self._create_fixture_workspace()

        # Chinese intent + English acronym (out-of-order CJK bigrams)
        r1 = run_cli(["route", "--dir", str(self.data_dir), "--json", "外贸售前 CRM"], self.git_env)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        self.assertGreaterEqual(len(d1["matches"]), 1)
        self.assertEqual(d1["matches"][0]["name"], "acme-sales-crm")
        self.assertEqual(Path(d1["matches"][0]["path"]).resolve(), (self.code_root / "acme-sales-crm").resolve())
        self.assertIsNotNone(d1["matches"][0]["pointers"]["agents"])
        self.assertIsNotNone(d1["matches"][0]["pointers"]["state"])

        # Pure Chinese query
        r2 = run_cli(["route", "--dir", str(self.data_dir), "--json", "配额监控"], self.git_env)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = json.loads(r2.stdout)
        self.assertEqual(d2["matches"][0]["name"], "quota-telemetry")

        # Alias routing (both list-form and string-form aliases)
        r3 = run_cli(["route", "--dir", str(self.data_dir), "--json", "qt"], self.git_env)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertEqual(json.loads(r3.stdout)["matches"][0]["name"], "quota-telemetry")

        # Fuzzy typo routing
        r4 = run_cli(["route", "--dir", str(self.data_dir), "--json", "droidcleanr"], self.git_env)
        self.assertEqual(r4.returncode, 0, r4.stderr)
        self.assertEqual(json.loads(r4.stdout)["matches"][0]["name"], "droid-cleaner")

        # Human-readable mode & --top
        r5 = run_cli(["route", "--dir", str(self.data_dir), "--top", "1", "外贸售前", "CRM"], self.git_env)
        self.assertEqual(r5.returncode, 0, r5.stderr)
        self.assertIn("1. acme-sales-crm", r5.stdout)
        self.assertNotIn("2. ", r5.stdout)

    def test_show_briefing_and_errors(self) -> None:
        self._create_fixture_workspace()

        res = run_cli(["show", "--dir", str(self.data_dir), "acme-sales-crm"], self.git_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("# acme-sales-crm", res.stdout)
        self.assertIn("dirty (1 changed)", res.stdout)
        self.assertIn("AGENTS.md:", res.stdout)
        self.assertIn("CLAUDE.md: (absent)", res.stdout)
        self.assertIn("完成支付回调回归测试", res.stdout)
        # Verify .homerepo/ is NOT listed in dirty changes!
        self.assertNotIn(".homerepo", res.stdout.split("## Context Pointers")[0])

        # Case-insensitive lookup + JSON output on repo with open asks
        res_json = run_cli(["show", "--dir", str(self.data_dir), "--json", "QUOTA-TELEMETRY"], self.git_env)
        self.assertEqual(res_json.returncode, 0, res_json.stderr)
        payload = json.loads(res_json.stdout)
        self.assertEqual(payload["name"], "quota-telemetry")
        self.assertEqual(len(payload["open_asks"]), 1)
        self.assertEqual(payload["open_asks"][0]["id"], "ab12cd")

        # Non-existent repo fails cleanly
        res_missing = run_cli(["show", "--dir", str(self.data_dir), "does-not-exist-xyz"], self.git_env)
        self.assertNotEqual(res_missing.returncode, 0)

    def test_ask_open_done_dropped_folding_and_orbital_compat(self) -> None:
        self._create_fixture_workspace()

        # 1. Open two asks in acme-sales-crm (creates .homerepo/ASKS.md atomically)
        r_open1 = run_cli(
            [
                "ask",
                "--dir",
                str(self.data_dir),
                "--json",
                "acme-sales-crm",
                "open",
                "确认周五发布窗口",
                "--due",
                "2026-12-31",
            ],
            self.git_env,
        )
        self.assertEqual(r_open1.returncode, 0, r_open1.stderr)
        o1 = json.loads(r_open1.stdout)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{6}", o1["id"]), f"bad id: {o1['id']}")
        asks_file = self.code_root / "acme-sales-crm" / ".homerepo" / "ASKS.md"
        self.assertEqual(Path(o1["file"]).resolve(), asks_file.resolve())

        r_open2 = run_cli(
            ["ask", "--dir", str(self.data_dir), "--json", "acme-sales-crm", "open", "是否拆分报表库"],
            self.git_env,
        )
        self.assertEqual(r_open2.returncode, 0, r_open2.stderr)
        o2 = json.loads(r_open2.stdout)
        self.assertNotEqual(o1["id"], o2["id"])

        # Refresh folds all 3 open asks (2 in acme + 1 in quota)
        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)
        asks_md = (self.data_dir / "asks.md").read_text(encoding="utf-8")
        self.assertIn(o1["id"], asks_md)
        self.assertIn(o2["id"], asks_md)
        self.assertIn("[due:2026-12-31]", asks_md)

        # 2. Close first with done, second with dropped (append-only!)
        r_done = run_cli(
            ["ask", "--dir", str(self.data_dir), "acme-sales-crm", "done", o1["id"], "已拍板，周五 22:00"],
            self.git_env,
        )
        self.assertEqual(r_done.returncode, 0, r_done.stderr)

        r_drop = run_cli(
            ["ask", "--dir", str(self.data_dir), "acme-sales-crm", "dropped", o2["id"], "暂不拆分"],
            self.git_env,
        )
        self.assertEqual(r_drop.returncode, 0, r_drop.stderr)

        raw_log = asks_file.read_text(encoding="utf-8")
        # Append-only invariant: original open lines remain intact
        self.assertIn(f"- open due:2026-12-31 {o1['id']} 确认周五发布窗口", raw_log)
        self.assertIn(f"- open {o2['id']} 是否拆分报表库", raw_log)
        self.assertIn(f'- done {o1["id"]} "已拍板，周五 22:00"', raw_log)
        self.assertIn(f'- dropped {o2["id"]} "暂不拆分"', raw_log)

        # Refresh folds them out; only quota-telemetry's ask remains
        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)
        asks_md_after = (self.data_dir / "asks.md").read_text(encoding="utf-8")
        self.assertNotIn(o1["id"], asks_md_after)
        self.assertNotIn(o2["id"], asks_md_after)
        self.assertIn("ab12cd", asks_md_after)

        # Closing an already closed ID must fail
        r_dup = run_cli(
            ["ask", "--dir", str(self.data_dir), "acme-sales-crm", "done", o1["id"], "again"],
            self.git_env,
        )
        self.assertNotEqual(r_dup.returncode, 0)

        # Invalid --due date fails
        r_bad_due = run_cli(
            ["ask", "--dir", str(self.data_dir), "acme-sales-crm", "open", "测试", "--due", "2026-99-99"],
            self.git_env,
        )
        self.assertNotEqual(r_bad_due.returncode, 0)

        # 3. Respects existing orbital/ASKS.md automatically
        r_orb = run_cli(
            ["ask", "--dir", str(self.data_dir), "--json", "quota-telemetry", "open", "确认告警阈值"],
            self.git_env,
        )
        self.assertEqual(r_orb.returncode, 0, r_orb.stderr)
        orb_payload = json.loads(r_orb.stdout)
        self.assertEqual(
            Path(orb_payload["file"]).resolve(),
            (self.code_root / "quota-telemetry" / "orbital" / "ASKS.md").resolve(),
        )
        self.assertFalse((self.code_root / "quota-telemetry" / ".homerepo" / "ASKS.md").exists())

        # 4. Supports --file override
        r_custom = run_cli(
            [
                "ask",
                "--dir",
                str(self.data_dir),
                "--json",
                "droid-cleaner",
                "open",
                "自定义路径测试",
                "--file",
                "notes/CUSTOM_ASKS.md",
            ],
            self.git_env,
        )
        self.assertEqual(r_custom.returncode, 0, r_custom.stderr)
        self.assertTrue((self.code_root / "droid-cleaner" / "notes" / "CUSTOM_ASKS.md").is_file())

    def test_doctor_global_gitignore_isolation_and_hygiene(self) -> None:
        self._create_fixture_workspace()
        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)

        # 1. All checks pass with properly configured global gitignore
        res_ok = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertIn("[OK] repo hygiene", res_ok.stdout)
        self.assertIn("[OK] global gitignore ignores .homerepo/", res_ok.stdout)
        self.assertIn("Result: ALL GOOD", res_ok.stdout)

        # Verify git status in a repo with .homerepo/STATE.md shows ZERO untracked .homerepo files
        clean_repo = self.code_root / "indie-site-index"
        (clean_repo / ".homerepo").mkdir(exist_ok=True)
        (clean_repo / ".homerepo" / "STATE.md").write_text("# STATE\n", encoding="utf-8")
        st = subprocess.run(
            ["git", "-C", str(clean_repo), "status", "--short"],
            capture_output=True,
            text=True,
            env={**os.environ, **self.git_env},
            check=True,
        )
        self.assertEqual(st.stdout.strip(), "", f"unexpected git status pollution: {st.stdout}")

        # 2. Missing .homerepo/ in global gitignore -> doctor fails
        bad_ignore = self.root / "bad_ignore"
        bad_ignore.write_text("*.log\n", encoding="utf-8")
        bad_cfg = self.root / "bad_gitconfig"
        bad_cfg.write_text(f"[core]\n\texcludesfile = {bad_ignore}\n", encoding="utf-8")
        res_bad_gi = run_cli(["doctor", str(self.data_dir)], {"GIT_CONFIG_GLOBAL": str(bad_cfg)})
        self.assertEqual(res_bad_gi.returncode, 1)
        self.assertIn("[FAIL] global gitignore missing .homerepo/", res_bad_gi.stdout)

        # 3. Sensitive file inside data_dir triggers warning & non-zero exit
        secret_file = self.data_dir / ".env"
        secret_file.write_text("SECRET=1\n", encoding="utf-8")
        res_sens = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_sens.returncode, 1)
        self.assertIn("[WARN] sensitive file inside local/", res_sens.stdout)
        secret_file.unlink()

        # 4. Private key block inside markdown triggers FAIL
        hosts_path = self.data_dir / "hosts.md"
        orig_hosts = hosts_path.read_text(encoding="utf-8")
        hosts_path.write_text(orig_hosts + "\n-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n", encoding="utf-8")
        res_key = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_key.returncode, 1)
        self.assertIn("[FAIL] private key block detected", res_key.stdout)
        hosts_path.write_text(orig_hosts, encoding="utf-8")

        # 5. Missing local/system/ doc triggers MISSING & non-zero exit
        svc_path = self.data_dir / "system" / "services.md"
        orig_svc = svc_path.read_text(encoding="utf-8")
        svc_path.unlink()
        res_sys = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_sys.returncode, 1)
        self.assertIn("[MISSING] local/system/ files: services.md", res_sys.stdout)
        svc_path.write_text(orig_svc, encoding="utf-8")

    def test_multi_root_tags_hosts_and_system_routing(self) -> None:
        self._create_fixture_workspace()
        today = datetime.date.today()
        recent_date = (today - datetime.timedelta(days=1)).isoformat()

        # Add a second code_root with tag="wechat" (external mini-program projects)
        wechat_root = self.root / "MiniApps"
        wechat_root.mkdir()
        (wechat_root / ".devtools").mkdir()  # hidden tooling dir should be skipped

        r_mini = wechat_root / "health-shop-mini"
        r_mini.mkdir()
        init_git_repo(r_mini, recent_date, dirty=False)
        (r_mini / ".homerepo").mkdir()
        (r_mini / ".homerepo" / "STATE.md").write_text(
            "# STATE · health-shop-mini\n\n"
            "## 一句话定位与架构\n"
            "- 健康电商微信小程序（原生 TS + Go API），部署于远程节点 health-prod。\n",
            encoding="utf-8",
        )

        # Update homerepo.json with mixed string + object code_roots
        cfg_path = self.data_dir / "homerepo.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["code_roots"] = [
            str(self.code_root),
            {"path": str(wechat_root), "tag": "wechat"},
        ]
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        # Populate local/hosts.md with remote hosts & deployed projects
        (self.data_dir / "hosts.md").write_text(
            "# Hosts\n\n"
            "## 总览表\n\n"
            "| 主机别名 | 角色/承载项目 | 连接通道（直连 / 内网 / 备线） | 系统与运行服务 | 备注 |\n"
            "|---|---|---|---|---|\n"
            "| **health-prod** | 健康电商生产节点：健康商城后端 (`health-shop-mini`) | 直连 SSH | Ubuntu 24.04 · Docker + PG 17 | 示例生产节点 |\n"
            "| **mac-studio-ts** | Mac Studio 24h 数字工位（远程开发与自动化） | Tailscale 内网 | macOS | 示例数字工位 |\n\n"
            "## 详情\n\n"
            "### `health-prod`\n"
            "- 服务器路径：`/srv/health-shop-mini`，容器 `health-api`。\n",
            encoding="utf-8",
        )

        # Populate local/system/ docs for whole-computer ops routing
        (self.data_dir / "system" / "services.md").write_text(
            "# Services & Scheduled Jobs（后台服务与定时任务）\n\n"
            "## 自建定时任务（LaunchAgents）\n"
            "- `com.example.backup`：每日 04:30 自动备份。\n",
            encoding="utf-8",
        )
        (self.data_dir / "system" / "storage.md").write_text(
            "# Storage & Large Assets（磁盘与大块资产分布）\n\n"
            "## 磁盘清理与保护区\n"
            "- 使用 `disk-clean --dry-run` 体检缓存与下载目录。\n",
            encoding="utf-8",
        )

        # 1. Refresh includes tagged external project and renders [wechat] label
        res_ref = run_cli(["refresh", str(self.data_dir)], self.git_env)
        self.assertEqual(res_ref.returncode, 0, res_ref.stderr)
        self.assertIn("5 projects -> projects.md", res_ref.stdout)
        projects_md = (self.data_dir / "projects.md").read_text(encoding="utf-8")
        self.assertIn("[wechat]", projects_md)
        self.assertIn("**health-shop-mini**", projects_md)
        self.assertIn("`wechat · STATE`", projects_md)
        self.assertNotIn(".devtools", projects_md)

        # 2. homerepo hosts --json returns structured host entries
        res_hosts = run_cli(["hosts", "--dir", str(self.data_dir), "--json"], self.git_env)
        self.assertEqual(res_hosts.returncode, 0, res_hosts.stderr)
        hosts_data = json.loads(res_hosts.stdout)
        self.assertEqual(hosts_data["total"], 2)
        aliases = [h["alias"] for h in hosts_data["hosts"]]
        self.assertEqual(aliases, ["health-prod", "mac-studio-ts"])
        self.assertIn("/srv/health-shop-mini", hosts_data["hosts"][0]["details"])

        # 3. Route external mini-program by Chinese tag synonym ("小程序")
        r_mini_route = run_cli(["route", "--dir", str(self.data_dir), "--json", "小程序"], self.git_env)
        self.assertEqual(r_mini_route.returncode, 0, r_mini_route.stderr)
        m_mini = json.loads(r_mini_route.stdout)["matches"]
        self.assertEqual(m_mini[0]["kind"], "project")
        self.assertEqual(m_mini[0]["name"], "health-shop-mini")
        self.assertEqual(m_mini[0]["tag"], "wechat")

        # 4. Route remote host by alias with spaces ("Mac Studio")
        r_host = run_cli(["route", "--dir", str(self.data_dir), "--json", "Mac Studio"], self.git_env)
        self.assertEqual(r_host.returncode, 0, r_host.stderr)
        m_host = json.loads(r_host.stdout)["matches"]
        self.assertEqual(m_host[0]["kind"], "host")
        self.assertEqual(m_host[0]["name"], "mac-studio-ts")

        # 5. Route remote deployed project ("健康商城") hits remote host & local project
        r_dep = run_cli(["route", "--dir", str(self.data_dir), "--json", "--kind", "host", "健康商城"], self.git_env)
        self.assertEqual(r_dep.returncode, 0, r_dep.stderr)
        m_dep = json.loads(r_dep.stdout)["matches"]
        self.assertEqual(m_dep[0]["kind"], "host")
        self.assertEqual(m_dep[0]["name"], "health-prod")

        # 6. Route whole-computer ops ("定时任务" & "磁盘清理")
        r_cron = run_cli(["route", "--dir", str(self.data_dir), "--json", "定时任务"], self.git_env)
        self.assertEqual(r_cron.returncode, 0, r_cron.stderr)
        self.assertEqual(json.loads(r_cron.stdout)["matches"][0]["kind"], "system")
        self.assertEqual(json.loads(r_cron.stdout)["matches"][0]["name"], "system/services.md")

        r_disk = run_cli(["route", "--dir", str(self.data_dir), "--json", "磁盘清理"], self.git_env)
        self.assertEqual(r_disk.returncode, 0, r_disk.stderr)
        self.assertEqual(json.loads(r_disk.stdout)["matches"][0]["kind"], "system")
        self.assertEqual(json.loads(r_disk.stdout)["matches"][0]["name"], "system/storage.md")

        # 7. Doctor passes with multi-root object config, hosts.md, and system/
        res_doc = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_doc.returncode, 0, res_doc.stdout + res_doc.stderr)
        self.assertIn("[OK] local/hosts.md", res_doc.stdout)
        self.assertIn("[OK] local/system/ (4 docs)", res_doc.stdout)
        self.assertIn("[wechat]", res_doc.stdout)
        self.assertIn("Result: ALL GOOD", res_doc.stdout)

        # 8. show cross-links local project to deployed remote hosts
        res_show_mini = run_cli(["show", "--dir", str(self.data_dir), "--json", "health-shop-mini"], self.git_env)
        self.assertEqual(res_show_mini.returncode, 0, res_show_mini.stderr)
        show_payload = json.loads(res_show_mini.stdout)
        self.assertEqual([h["alias"] for h in show_payload["deployed_hosts"]], ["health-prod"])

        res_show_txt = run_cli(["show", "--dir", str(self.data_dir), "health-shop-mini"], self.git_env)
        self.assertEqual(res_show_txt.returncode, 0, res_show_txt.stderr)
        self.assertIn("## Deployed Hosts", res_show_txt.stdout)
        self.assertIn("**health-prod**", res_show_txt.stdout)

    def test_v04_asks_orbital_multiline_and_autosync(self) -> None:
        self._create_fixture_workspace()
        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)

        # Orbital-style ASKS with ID-less open+done closure and 2-space indented context lines
        asks_path = self.code_root / "quota-telemetry" / "orbital" / "ASKS.md"
        asks_path.write_text(
            "<!--format header-->\n"
            "- open 5397f8 2026-11-11 这样理解对吗？ options: 对 | 需要改\n"
            "  [project_goals.md](orbital/instructions/project_goals.md)\n"
            "  1. 先完成 SQLite WAL 归档\n"
            "- open 上游 3.3.1 要不要合进 main？ options: 合 | 不合\n"
            "  冲突在 mysql-store.ts\n"
            '- done 上游 3.3.1 要不要合进 main？ options: 合 | 不合 "合，我来解冲突"\n',
            encoding="utf-8",
        )
        parsed = homerepo.parse_open_asks(asks_path, "quota-telemetry", self.code_root / "quota-telemetry")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["id"], "5397f8")
        self.assertEqual(parsed[0]["created"], "2026-11-11")
        self.assertIn("SQLite WAL 归档", parsed[0]["details"])

        # `homerepo ask` automatically syncs local/asks.md without requiring manual `homerepo refresh`
        r_open = run_cli(
            ["ask", "--dir", str(self.data_dir), "--json", "acme-sales-crm", "open", "自动回刷测试项"],
            self.git_env,
        )
        self.assertEqual(r_open.returncode, 0, r_open.stderr)
        new_id = json.loads(r_open.stdout)["id"]
        asks_md_now = (self.data_dir / "asks.md").read_text(encoding="utf-8")
        self.assertIn(new_id, asks_md_now)
        self.assertIn("自动回刷测试项", asks_md_now)

        r_close = run_cli(
            ["ask", "--dir", str(self.data_dir), "acme-sales-crm", "done", new_id, "已完成"],
            self.git_env,
        )
        self.assertEqual(r_close.returncode, 0, r_close.stderr)
        asks_md_after = (self.data_dir / "asks.md").read_text(encoding="utf-8")
        self.assertNotIn(new_id, asks_md_after)

    def test_v04_index_cache_live_flag_state_cli_and_inline_descriptions(self) -> None:
        self._create_fixture_workspace()

        # Inline descriptions in homerepo.json override README summary
        cfg_path = self.data_dir / "homerepo.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["descriptions"] = {"indie-site-index": "自定义内联简介覆盖测试"}
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)
        self.assertTrue((self.data_dir / ".index.json").is_file())
        self.assertIn("自定义内联简介覆盖测试", (self.data_dir / "projects.md").read_text(encoding="utf-8"))

        # Route hits cache by default and bypasses cache with --live
        r_cached = run_cli(["route", "--dir", str(self.data_dir), "--json", "外贸售前"], self.git_env)
        self.assertEqual(r_cached.returncode, 0, r_cached.stderr)
        self.assertTrue(json.loads(r_cached.stdout)["cached"])

        r_live = run_cli(["route", "--dir", str(self.data_dir), "--live", "--json", "外贸售前"], self.git_env)
        self.assertEqual(r_live.returncode, 0, r_live.stderr)
        self.assertFalse(json.loads(r_live.stdout)["cached"])

        # `homerepo state --init` creates .homerepo/STATE.md once and never overwrites; --check enforces line budget
        r_state_missing = run_cli(["state", "--dir", str(self.data_dir), "--check", "indie-site-index"], self.git_env)
        self.assertEqual(r_state_missing.returncode, 1)

        r_state_init = run_cli(
            ["state", "--dir", str(self.data_dir), "--init", "--json", "indie-site-index"],
            self.git_env,
        )
        self.assertEqual(r_state_init.returncode, 0, r_state_init.stderr)
        st_payload = json.loads(r_state_init.stdout)
        self.assertTrue(st_payload["created"])
        state_file = self.code_root / "indie-site-index" / ".homerepo" / "STATE.md"
        self.assertTrue(state_file.is_file())

        # Over-limit check fails when lines exceed --max-lines
        state_file.write_text("# STATE\n" + "\n".join(f"- line {i}" for i in range(60)) + "\n", encoding="utf-8")
        r_over = run_cli(
            ["state", "--dir", str(self.data_dir), "--check", "--max-lines", "45", "indie-site-index"],
            self.git_env,
        )
        self.assertEqual(r_over.returncode, 1)
        self.assertIn("WARN: over limit", r_over.stdout)

    def test_v04_doctor_secret_token_detection(self) -> None:
        self._create_fixture_workspace()
        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)

        # Placeholder passwords must NOT false-positive
        hosts_path = self.data_dir / "hosts.md"
        orig_hosts = hosts_path.read_text(encoding="utf-8")
        hosts_path.write_text(orig_hosts + "\nExample: postgres://admin:your_password@db.local/app\n", encoding="utf-8")
        res_placeholder = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_placeholder.returncode, 0, res_placeholder.stdout)

        # Real-looking API token or DB URI with credential triggers FAIL
        hosts_path.write_text(orig_hosts + "\nleaked=ghp_1234567890abcdefghij1234567890\n", encoding="utf-8")
        res_tok = run_cli(["doctor", str(self.data_dir)], self.git_env)
        self.assertEqual(res_tok.returncode, 1)
        self.assertIn("potential secret/token", res_tok.stdout)
        hosts_path.write_text(orig_hosts, encoding="utf-8")

    def test_v05_tidy_report_and_cli(self) -> None:
        self._create_fixture_workspace()
        today = datetime.date.today()
        stale_date = (today - datetime.timedelta(days=20)).isoformat()
        cold_date = (today - datetime.timedelta(days=120)).isoformat()
        overdue_date = (today - datetime.timedelta(days=5)).isoformat()
        old_ask_date = (today - datetime.timedelta(days=45)).isoformat()

        # 1. Stale dirty repo with NO remote and NO STATE.md (active due to dirty)
        r_stale = self.code_root / "stale-wip-app"
        r_stale.mkdir()
        (r_stale / "README.md").write_text("# Stale WIP\n\n长时间未提交整理的工作区。\n", encoding="utf-8")
        init_git_repo(r_stale, stale_date, dirty=True)

        # 2. Cold clean repo (>= 90d)
        r_cold = self.code_root / "ancient-archive"
        r_cold.mkdir()
        (r_cold / "README.md").write_text("# Ancient Archive\n\n历史归档冷仓。\n", encoding="utf-8")
        init_git_repo(r_cold, cold_date, dirty=False)

        # 3. Repo with an ahead commit over bare origin remote + over-limit STATE.md
        bare_origin = self.root / "bare-ahead.git"
        subprocess.run(["git", "init", "--bare", str(bare_origin)], check=True, capture_output=True)
        r_ahead = self.code_root / "ahead-service"
        r_ahead.mkdir()
        (r_ahead / "README.md").write_text("# Ahead Service\n\n本地领先远端未推送服务。\n", encoding="utf-8")
        init_git_repo(r_ahead, today.isoformat(), dirty=False)
        subprocess.run(["git", "remote", "add", "origin", str(bare_origin)], cwd=str(r_ahead), check=True, capture_output=True)
        subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(r_ahead), check=True, capture_output=True)
        (r_ahead / "extra.txt").write_text("local only commit\n", encoding="utf-8")
        subprocess.run(["git", "add", "extra.txt"], cwd=str(r_ahead), check=True, capture_output=True)
        env = os.environ.copy()
        env.update({"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.com"})
        subprocess.run(["git", "commit", "-m", "feat: local unpushed"], cwd=str(r_ahead), check=True, capture_output=True, env=env)
        (r_ahead / ".homerepo").mkdir()
        (r_ahead / ".homerepo" / "STATE.md").write_text(
            "# STATE\n" + "\n".join(f"- row {i}" for i in range(55)) + "\n",
            encoding="utf-8",
        )

        # 4. Overdue ask + aged ask
        asks_file = self.code_root / "acme-sales-crm" / ".homerepo" / "ASKS.md"
        asks_file.write_text(
            f"# ASKS\n- open due:{overdue_date} ovd001 确认过期上线窗口\n- open old001 {old_ask_date} 陈旧未决事项\n",
            encoding="utf-8",
        )

        self.assertEqual(run_cli(["refresh", str(self.data_dir)], self.git_env).returncode, 0)

        res_json = run_cli(["tidy", str(self.data_dir), "--json"], self.git_env)
        self.assertEqual(res_json.returncode, 0, res_json.stderr)
        report = json.loads(res_json.stdout)
        self.assertTrue(report["cached"])
        self.assertIn("stale-wip-app", [x["name"] for x in report["stale_dirty"]])
        self.assertIn("ahead-service", [x["name"] for x in report["unpushed"]])
        self.assertIn("stale-wip-app", [x["name"] for x in report["no_remote"]])
        self.assertIn("ahead-service", [x["name"] for x in report["state_over_limit"]])
        self.assertIn("stale-wip-app", [x["name"] for x in report["state_missing_active"]])
        self.assertIn("ancient-archive", [x["name"] for x in report["cold_repos"]])
        stale_ask_ids = {x["id"]: x for x in report["stale_asks"]}
        self.assertIn("ovd001", stale_ask_ids)
        self.assertTrue(stale_ask_ids["ovd001"]["overdue"])
        self.assertIn("old001", stale_ask_ids)

        res_txt = run_cli(["tidy", str(self.data_dir), "--live"], self.git_env)
        self.assertEqual(res_txt.returncode, 0, res_txt.stderr)
        self.assertIn("# HomeRepo Tidy Report", res_txt.stdout)
        self.assertIn("stale-wip-app", res_txt.stdout)
        self.assertIn("ahead-service", res_txt.stdout)
        self.assertIn("OVERDUE", res_txt.stdout)

        # `homerepo show` surfaces ahead count & STATE line budget warning
        res_show = run_cli(["show", "--dir", str(self.data_dir), "ahead-service"], self.git_env)
        self.assertEqual(res_show.returncode, 0, res_show.stderr)
        self.assertIn("ahead 1", res_show.stdout)
        self.assertIn("56/45 lines", res_show.stdout)

    def test_v05_setup_idempotent_dry_run_and_hooks(self) -> None:
        fake_home = self.root / "fake_home"
        (fake_home / ".agents" / "skills").mkdir(parents=True)
        (fake_home / ".claude" / "skills").mkdir(parents=True)

        fake_repo = self.root / "fake_homerepo_repo"
        (fake_repo / "bin").mkdir(parents=True)
        (fake_repo / "bin" / "homerepo").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        (fake_repo / "skill").mkdir(parents=True)
        (fake_repo / "skill" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
        init_git_repo(fake_repo, datetime.date.today().isoformat(), dirty=False)

        # Isolated gitconfig without excludesfile so setup targets fake_home/.config/git/ignore
        empty_gitconfig = self.root / "empty_gitconfig"
        empty_gitconfig.write_text("", encoding="utf-8")
        old_gc = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ["GIT_CONFIG_GLOBAL"] = str(empty_gitconfig)
        try:
            # 1. Dry-run makes zero mutations
            with contextlib.redirect_stdout(io.StringIO()):
                rc_dry = homerepo.run_setup(dry_run=True, install_hooks=True, home_dir=fake_home, repo_root=fake_repo)
            self.assertEqual(rc_dry, 0)
            self.assertFalse((fake_home / ".local" / "bin" / "homerepo").exists())
            self.assertFalse((fake_home / ".config" / "git" / "ignore").exists())
            self.assertFalse((fake_repo / ".git" / "hooks" / "pre-commit").exists())

            # 2. Real setup creates symlinks, global gitignore, and pre-commit hook
            with contextlib.redirect_stdout(io.StringIO()):
                rc_run = homerepo.run_setup(dry_run=False, install_hooks=True, home_dir=fake_home, repo_root=fake_repo)
            self.assertEqual(rc_run, 0)
            self.assertEqual((fake_home / ".local" / "bin" / "homerepo").resolve(), (fake_repo / "bin" / "homerepo").resolve())
            self.assertEqual((fake_home / ".agents" / "skills" / "homerepo").resolve(), (fake_repo / "skill").resolve())
            self.assertEqual((fake_home / ".claude" / "skills" / "homerepo").resolve(), (fake_repo / "skill").resolve())
            self.assertIn(".homerepo/", (fake_home / ".config" / "git" / "ignore").read_text(encoding="utf-8"))
            hook_file = fake_repo / ".git" / "hooks" / "pre-commit"
            self.assertTrue(hook_file.is_file())
            self.assertTrue(os.access(hook_file, os.X_OK))

            # 3. Second run is fully idempotent
            with contextlib.redirect_stdout(io.StringIO()):
                rc_again = homerepo.run_setup(dry_run=False, install_hooks=True, home_dir=fake_home, repo_root=fake_repo)
            self.assertEqual(rc_again, 0)

            # 4. Custom non-homerepo pre-commit hook is NEVER overwritten
            hook_file.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc_conflict = homerepo.run_setup(dry_run=False, install_hooks=True, home_dir=fake_home, repo_root=fake_repo)
            self.assertEqual(rc_conflict, 1)
            self.assertIn("echo custom", hook_file.read_text(encoding="utf-8"))
        finally:
            if old_gc is None:
                os.environ.pop("GIT_CONFIG_GLOBAL", None)
            else:
                os.environ["GIT_CONFIG_GLOBAL"] = old_gc

    def test_v05_hosts_guardrail_and_doctor_public_hygiene(self) -> None:
        self._create_fixture_workspace()
        (self.data_dir / "hosts.md").write_text(
            "# Hosts\n\n"
            "## 1. 主机总览表\n\n"
            "| 主机别名 | 角色 / 承载项目 | 连接通道 | 运行服务 | 操作护栏 | 备注 |\n"
            "|---|---|---|---|---|---|\n"
            "| `prod-crm` | `acme-sales-crm` 生产后端 | Tailscale | Docker | 只读优先，禁未确认重启 | 主库 |\n",
            encoding="utf-8",
        )
        hosts = homerepo.parse_hosts_md(self.data_dir)
        self.assertEqual(len(hosts), 1)
        self.assertEqual(hosts[0]["guardrail"], "只读优先，禁未确认重启")

        res_show = run_cli(["show", "--dir", str(self.data_dir), "acme-sales-crm"], self.git_env)
        self.assertEqual(res_show.returncode, 0, res_show.stderr)
        self.assertIn("guardrail: 只读优先，禁未确认重启", res_show.stdout)

        # Public hygiene check catches leaked personal home paths & staged local/ files
        pub_repo = self.root / "pub_repo"
        pub_repo.mkdir()
        (pub_repo / ".gitignore").write_text("local/\n", encoding="utf-8")
        (pub_repo / "README.md").write_text("# Clean Doc\n", encoding="utf-8")
        init_git_repo(pub_repo, datetime.date.today().isoformat(), dirty=False)
        fake_home = self.root / "alice_real_home"
        fake_home.mkdir()

        self.assertEqual(homerepo.check_public_hygiene(repo_root=pub_repo, home_dir=fake_home), [])

        # Hardcoded personal home path in tracked doc triggers FAIL
        (pub_repo / "README.md").write_text(f"# Leak\nPath: {fake_home}/secret-proj\n", encoding="utf-8")
        findings = homerepo.check_public_hygiene(repo_root=pub_repo, home_dir=fake_home)
        self.assertTrue(any("personal home path" in msg for _, msg in findings))

        # Unified private repo secret hygiene allows tracked local/ while blocking secrets & derived cache
        priv_repo = self.root / "priv_repo"
        (priv_repo / "local").mkdir(parents=True)
        (priv_repo / "local" / "hosts.md").write_text("# Hosts\n\nClean host entry.\n", encoding="utf-8")
        init_git_repo(priv_repo, datetime.date.today().isoformat(), dirty=False)
        self.assertEqual(homerepo.check_repo_secret_hygiene(repo_root=priv_repo), [])

        # Tracking local/.index.json or secret token inside local/ triggers FAIL
        (priv_repo / "local" / ".index.json").write_text("{}", encoding="utf-8")
        subprocess.run(["git", "add", "local/.index.json"], cwd=str(priv_repo), check=True, capture_output=True)
        sec_findings = homerepo.check_repo_secret_hygiene(repo_root=priv_repo)
        self.assertTrue(any("derived index cache" in msg for _, msg in sec_findings))
        subprocess.run(["git", "reset", "HEAD", "local/.index.json"], cwd=str(priv_repo), check=True, capture_output=True)
        (priv_repo / "local" / ".index.json").unlink()

        (priv_repo / "local" / "hosts.md").write_text("token=ghp_1234567890abcdefghij1234567890\n", encoding="utf-8")
        sec_tok = homerepo.check_repo_secret_hygiene(repo_root=priv_repo)
        self.assertTrue(any("potential secret/token" in msg for _, msg in sec_tok))

        # CLI --secrets-only mode & --version flag work cleanly on real repo
        res_ver = run_cli(["--version"], self.git_env)
        self.assertEqual(res_ver.returncode, 0)
        self.assertIn(homerepo.VERSION, res_ver.stdout)

        res_sec = run_cli(["doctor", "--secrets-only"], self.git_env)
        self.assertEqual(res_sec.returncode, 0, res_sec.stdout)
        self.assertIn("ALL GOOD", res_sec.stdout)


if __name__ == "__main__":
    unittest.main()
