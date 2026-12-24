"""Unit tests for 1:1 project skills generation, pruning, manual preservation, and hosts fixes."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from homerepo import config, hosts, scanner, skills  # noqa: E402


class TestProjectSkills(unittest.TestCase):
    def test_slug_normalization(self) -> None:
        self.assertEqual(skills.normalize_skill_slug("AcmeApp"), "p-acmeapp")
        self.assertEqual(skills.normalize_skill_slug("example.com"), "p-example-com")
        self.assertEqual(skills.normalize_skill_slug("StellQore-Workbench"), "p-stellqore-workbench")
        self.assertEqual(skills.normalize_skill_slug("vibe-observability"), "p-vibe-observability")

    def test_sync_idempotency_manual_preservation_and_safe_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            code_root = base / "code"
            data_dir = base / "local"
            skills_dir = base / "skills"
            code_root.mkdir()
            data_dir.mkdir()

            # Create 2 sample projects
            p1 = code_root / "Alpha.App"
            p1.mkdir()
            (p1 / "README.md").write_text("# Alpha App\n\nDemo project for testing.\n", encoding="utf-8")
            (p1 / "package.json").write_text(
                json.dumps({"name": "alpha", "scripts": {"dev": "vite", "build": "vite build"}}),
                encoding="utf-8",
            )

            p2 = code_root / "beta-tool"
            p2.mkdir()
            (p2 / "README.md").write_text("# Beta Tool\n\nSecond project.\n", encoding="utf-8")

            # Create a user hand-written skill that must NEVER be touched or pruned
            hand = skills_dir / "p-handwritten"
            hand.mkdir(parents=True)
            hand_md = hand / "SKILL.md"
            hand_md.write_text("---\nname: p-handwritten\ndescription: Custom user skill\n---\n# Keep me\n", encoding="utf-8")

            cfg = {"code_roots": [str(code_root)], "active_days": 14}
            (data_dir / "homerepo.json").write_text(json.dumps(cfg), encoding="utf-8")

            projects, _ = scanner.scan_projects(cfg, include_state_full=True)
            res1 = skills.sync_project_skills(projects, cfg, data_dir, skills_dir=skills_dir)
            self.assertEqual(sorted(res1["created"]), ["p-alpha-app", "p-beta-tool"])
            self.assertEqual(res1["updated"], [])

            # Second sync must be 100% idempotent
            res2 = skills.sync_project_skills(projects, cfg, data_dir, skills_dir=skills_dir)
            self.assertEqual(res2["created"], [])
            self.assertEqual(res2["updated"], [])
            self.assertEqual(sorted(res2["unchanged"]), ["p-alpha-app", "p-beta-tool"])

            # Add custom manual notes to p-beta-tool and verify preserved on re-sync
            beta_md = skills_dir / "p-beta-tool" / "SKILL.md"
            raw = beta_md.read_text(encoding="utf-8")
            custom_raw = raw.replace(
                "<!-- 在这里补充你的高频口令、特殊踩坑或个人工作流；超过 80 行可放到同目录 references/manual.md 并在此放链接。 -->",
                "- 我的专属笔记：绝不能丢",
            )
            beta_md.write_text(custom_raw, encoding="utf-8")
            (p2 / "README.md").write_text("# Beta Tool\n\nUpdated description.\n", encoding="utf-8")

            projects_v2, _ = scanner.scan_projects(cfg, include_state_full=True)
            skills.sync_project_skills(projects_v2, cfg, data_dir, skills_dir=skills_dir)
            after_text = beta_md.read_text(encoding="utf-8")
            self.assertIn("我的专属笔记：绝不能丢", after_text)
            self.assertIn("Updated description.", after_text)

            # Remove beta-tool repo and run prune -> should delete p-beta-tool, back up manual, keep p-handwritten
            import shutil

            shutil.rmtree(p2)
            projects_v3, _ = scanner.scan_projects(cfg, include_state_full=True)
            res_prune = skills.sync_project_skills(
                projects_v3, cfg, data_dir, skills_dir=skills_dir, prune=True, apply_prune=True
            )
            self.assertEqual(res_prune["pruned"], ["p-beta-tool"])
            self.assertFalse((skills_dir / "p-beta-tool").exists())
            self.assertTrue(hand_md.is_file())
            self.assertEqual(len(res_prune["backed_up"]), 1)

    def test_hosts_heading_parenthesis_and_subdomain_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            (data_dir / "hosts.md").write_text(
                "\n".join(
                    [
                        "# Hosts",
                        "| Host | Role | Channel | Services |",
                        "|---|---|---|---|",
                        "| `edge-us` | Edge | ssh edge-us | nginx |",
                        "| `edge-eu` | Backup | ssh edge-eu | caddy |",
                        "| `proxy-west` | Proxy | ssh proxy-west | acme-proxy |",
                        "| `eu-node` | EU Node | ssh eu-node | chatapp.example.com |",
                        "",
                        "### 1. `edge-us` & `edge-eu` (Edge Nodes)",
                        "- Keep running",
                        "",
                        "### 2. `proxy-west` (US West)",
                        "- Runs `acme-proxy`",
                    ]
                ),
                encoding="utf-8",
            )
            parsed = hosts.parse_hosts_md(data_dir)
            by_alias = {h["alias"]: h for h in parsed}
            self.assertIn("Keep running", by_alias["edge-us"]["details"])
            self.assertIn("Keep running", by_alias["edge-eu"]["details"])
            self.assertNotIn("acme-proxy", by_alias["edge-us"]["details"])

            proxy_links = [h["alias"] for h in hosts.find_hosts_for_project(parsed, {"name": "acme-proxy"})]
            self.assertEqual(proxy_links, ["proxy-west"])

            site_links = [h["alias"] for h in hosts.find_hosts_for_project(parsed, {"name": "example.com"})]
            self.assertEqual(site_links, [])

            chat_links = [h["alias"] for h in hosts.find_hosts_for_project(parsed, {"name": "chatapp"})]
            self.assertEqual(chat_links, ["eu-node"])


if __name__ == "__main__":
    unittest.main()
