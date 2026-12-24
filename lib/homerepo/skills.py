"""Project-centric Agent Skills generator, sync engine, and lifecycle cleaner.

Each managed project maps 1:1 to a workspace Skill under ``~/homerepo/.agents/skills/p-<slug>/SKILL.md``
with a tiny ``description`` + ``disable-model-invocation: true`` for instant ``/p-<slug>`` invocation
and zero customization-budget bloat, while its body carries the project's real overview, architecture,
commands, deploy hosts, key file pointers, and full lifecycle rules.
"""

from __future__ import annotations

import datetime
import json
import re
import shutil
from pathlib import Path

from .config import (
    ASKS_CANDIDATES,
    DECISIONS_CANDIDATES,
    DEFAULT_ACTIVE_DAYS,
    DEFAULT_DATA_DIR,
    LESSONS_CANDIDATES,
    REPO_ROOT,
    STATE_CANDIDATES,
)
from .doctor import _PRIVATE_KEY_RE, scan_text_for_secrets
from .hosts import find_hosts_for_project, parse_hosts_md
from .render import is_active_project
from .utils import atomic_write_text, clean_markdown_line, find_first, sh_git

AUTO_START = "<!-- homerepo:auto:start -->"
AUTO_END = "<!-- homerepo:auto:end -->"
MANUAL_START = "<!-- homerepo:manual:start -->"
MANUAL_END = "<!-- homerepo:manual:end -->"

_DEFAULT_MANUAL_BODY = """## 人工专属补充（自动同步时原样保留）

<!-- 在这里补充你的高频口令、特殊踩坑或个人工作流；超过 80 行可放到同目录 references/manual.md 并在此放链接。 -->"""

_IGNORED_TOP_DIRS = {
    ".git",
    ".github",
    ".vscode",
    ".idea",
    ".homerepo",
    ".agents",
    ".agent",
    ".claude",
    ".cursor",
    ".next",
    ".nuxt",
    ".output",
    ".turbo",
    ".venv",
    ".pytest_cache",
    "node_modules",
    "dist",
    "build",
    "out",
    "target",
    "vendor",
    "__pycache__",
    "orbital",
    "coverage",
}

_SENSITIVE_URL_RE = re.compile(r"(https?://)([^/\s@]+)@")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_MD_BADGE_RE = re.compile(r"^\s*(?:\[!\[.*?\]\(.*?\)\]\(.*?\)|!\[.*?\]\(.*?\)|<img\b[^>]*>|<p\b[^>]*>|</p>|<div\b[^>]*>|</div>)\s*$", re.I)


def default_skills_dir(repo_root: Path | None = None, data_dir: Path | None = None) -> Path:
    if repo_root is not None:
        return repo_root.resolve() / ".agents" / "skills"
    if data_dir is not None:
        resolved_data = data_dir.resolve()
        if resolved_data == DEFAULT_DATA_DIR.resolve():
            return REPO_ROOT.resolve() / ".agents" / "skills"
        return resolved_data.parent / ".agents" / "skills"
    return REPO_ROOT.resolve() / ".agents" / "skills"


def to_tilde_path(path: Path | str, home_dir: Path | None = None) -> str:
    p = Path(path).expanduser()
    home = (home_dir or Path.home()).expanduser().resolve()
    try:
        rel = p.resolve().relative_to(home)
        return f"~/{rel.as_posix()}"
    except (ValueError, OSError):
        s = str(p)
        home_s = str(home)
        if s.startswith(home_s + "/"):
            return "~/" + s[len(home_s) + 1 :]
        return s


def sanitize_remote_url(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    return _SENSITIVE_URL_RE.sub(r"\1", s)


def normalize_skill_slug(
    repo_name: str,
    prefix: str = "p-",
    overrides: dict[str, str] | None = None,
    root_tag: str = "",
) -> str:
    if overrides:
        for key in (f"{root_tag}:{repo_name}" if root_tag else "", repo_name):
            if key and key in overrides and str(overrides[key]).strip():
                custom = re.sub(r"[^a-z0-9-]+", "-", str(overrides[key]).strip().lower()).strip("-")
                if custom:
                    return custom[:64]
    base = re.sub(r"[^a-z0-9]+", "-", repo_name.lower()).strip("-")
    if not base:
        base = "project"
    slug = f"{prefix}{base}" if prefix and not base.startswith(prefix) else base
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug[:64]


def assign_project_slugs(projects: list[dict], cfg: dict) -> dict[str, str]:
    """Return mapping of project['path'] -> unique kebab-case skill slug."""
    skills_cfg = cfg.get("skills") if isinstance(cfg.get("skills"), dict) else {}
    prefix = str(skills_cfg.get("prefix", "p-"))
    overrides = skills_cfg.get("slug_overrides") if isinstance(skills_cfg.get("slug_overrides"), dict) else {}

    used: dict[str, str] = {}
    result: dict[str, str] = {}
    for p in projects:
        tag = str(p.get("tag") or "").strip().lower()
        slug = normalize_skill_slug(p["name"], prefix=prefix, overrides=overrides, root_tag=tag)
        if slug in used:
            if tag:
                cand = f"{slug}-{re.sub(r'[^a-z0-9]+', '-', tag).strip('-')}"[:64]
                if cand not in used:
                    slug = cand
            idx = 2
            while slug in used:
                slug = f"{slug[:60]}-{idx}"
                idx += 1
        used[slug] = p["path"]
        result[p["path"]] = slug
    return result


def parse_skill_frontmatter(text: str) -> dict:
    """Minimal YAML frontmatter parser (handles flat keys and indented metadata: map)."""
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end == -1:
        end = text.find("\n---", 4)
        if end == -1:
            return {}
    block = text[4:end].splitlines()
    data: dict = {}
    in_meta = False
    meta: dict[str, str] = {}
    for ln in block:
        if not ln.strip() or ln.strip().startswith("#"):
            continue
        if ln.startswith("  ") and in_meta:
            m = re.match(r"^\s+([A-Za-z0-9_-]+)\s*:\s*(.*)$", ln)
            if m:
                k, v = m.group(1), m.group(2).strip().strip('"').strip("'")
                meta[k] = v
            continue
        in_meta = False
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", ln)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        if k == "metadata" and not v:
            in_meta = True
            continue
        data[k] = v.strip('"').strip("'")
    if meta:
        data["metadata"] = meta
    return data


def is_managed_skill(skill_md: Path) -> tuple[bool, dict]:
    if not skill_md.is_file():
        return False, {}
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False, {}
    fm = parse_skill_frontmatter(text)
    meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    return meta.get("managed_by") == "homerepo", fm


def extract_manual_block(existing_text: str) -> tuple[str, bool]:
    """Extract preserved manual section from an existing SKILL.md. Returns (body, has_custom_content)."""
    if MANUAL_START in existing_text and MANUAL_END in existing_text:
        s_idx = existing_text.index(MANUAL_START) + len(MANUAL_START)
        e_idx = existing_text.index(MANUAL_END, s_idx)
        body = existing_text[s_idx:e_idx].strip()
        if body:
            is_default = body == _DEFAULT_MANUAL_BODY.strip()
            return body, not is_default
    return _DEFAULT_MANUAL_BODY, False


def _yaml_scalar(value: str) -> str:
    s = re.sub(r"\s+", " ", (value or "").strip())
    if not s:
        return '""'
    if any(ch in s for ch in (":", "#", "{", "}", "[", "]", '"', "'", "|", ">", "!", "&", "*", "%", "@", "`")) or s.startswith(("-", "?")):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return s


def _make_short_description(project: dict, active: bool, max_chars: int = 48) -> str:
    name = project["name"]
    raw_desc = clean_markdown_line(project.get("summary") or "")
    # Clean orbital comments or boilerplate prefixes
    raw_desc = _HTML_COMMENT_RE.sub("", raw_desc).strip()
    raw_desc = re.sub(r"^(?:核心定位|定位|简介|容器目录)\s*[:：]\s*", "", raw_desc)
    raw_desc = re.sub(r"^本文件位于\s*", "", raw_desc)
    suffix = " [冷仓]" if not active else ""
    budget = max(14, max_chars - len(suffix))

    text = raw_desc if raw_desc else f"项目 {name}"
    if len(text) > budget:
        text = text[: budget - 1].rstrip("，。、,;；:：-（( ") + "…"
    return f"{text}{suffix}"


def _clean_doc_block(raw: str, max_chars: int, max_lines: int) -> str:
    """Clean markdown content (strip orbital HTML comments & badges) and bound size cleanly."""
    text = _HTML_COMMENT_RE.sub("", raw)
    out_lines: list[str] = []
    in_code = False
    blank_run = 0
    for ln in text.splitlines():
        s = ln.rstrip()
        if s.strip().startswith("```"):
            in_code = not in_code
            out_lines.append(s)
            blank_run = 0
            continue
        if not in_code:
            if _MD_BADGE_RE.match(s):
                continue
            if not s.strip():
                blank_run += 1
                if blank_run > 1:
                    continue
                out_lines.append("")
                continue
            blank_run = 0
            # Demote H1/H2 inside embedded content so it never collides with Skill H1/H2
            if s.startswith("# "):
                s = "### " + s[2:].strip()
            elif s.startswith("## "):
                s = "### " + s[3:].strip()
        out_lines.append(s)
        if len(out_lines) >= max_lines:
            break

    if in_code:
        out_lines.append("```")

    joined = "\n".join(out_lines).strip()
    if len(joined) > max_chars:
        joined = joined[:max_chars].rsplit("\n", 1)[0].rstrip()
        if joined.count("```") % 2 == 1:
            joined += "\n```"
        joined += "\n\n> *（已截断以控制体积，完整内容见原仓文件）*"
    return joined


def _detect_sub_repos(repo_dir: Path) -> list[dict]:
    """Detect direct child Git repositories inside a container directory (e.g., fm, feedsieve-suite, OpenFDB)."""
    if (repo_dir / ".git").exists():
        return []
    subs: list[dict] = []
    try:
        children = sorted(repo_dir.iterdir(), key=lambda x: x.name.lower())
    except OSError:
        return []
    for child in children:
        if not child.is_dir() or child.name.startswith(".") or child.name in _IGNORED_TOP_DIRS:
            continue
        if not (child / ".git").exists():
            continue
        remote = sanitize_remote_url(sh_git(["remote", "get-url", "origin"], child))
        branch = sh_git(["rev-parse", "--abbrev-ref", "HEAD"], child)
        has_agents = (child / "AGENTS.md").is_file()
        has_readme = (child / "README.md").is_file()
        subs.append(
            {
                "name": child.name,
                "path": to_tilde_path(child),
                "branch": branch or "-",
                "remote": remote or "-",
                "docs": ", ".join(
                    x for x, ok in (("AGENTS.md", has_agents), ("README.md", has_readme)) if ok
                )
                or "-",
            }
        )
    return subs


def _inspect_tech_and_commands(repo_dir: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """Inspect real project manifests to infer stack badges and runnable commands."""
    stacks: list[str] = []
    commands: list[tuple[str, str]] = []

    pkg_path = repo_dir / "package.json"
    if pkg_path.is_file():
        pm = "pnpm" if (repo_dir / "pnpm-lock.yaml").is_file() else (
            "bun" if (repo_dir / "bun.lockb").is_file() or (repo_dir / "bun.lock").is_file() else (
                "yarn" if (repo_dir / "yarn.lock").is_file() else "npm"
            )
        )
        stacks.append(f"Node.js ({pm})")
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8", errors="replace"))
            scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
            if isinstance(scripts, dict):
                priority = [
                    "dev",
                    "start",
                    "build",
                    "test",
                    "typecheck",
                    "check",
                    "lint",
                    "format",
                    "deploy",
                    "preview",
                ]
                ordered_keys = [k for k in priority if k in scripts] + [
                    k for k in scripts if k not in priority
                ]
                for k in ordered_keys[:10]:
                    val = str(scripts[k]).strip()
                    if val:
                        run_cmd = f"{pm} {k}" if pm in ("pnpm", "yarn", "bun") else f"npm run {k}"
                        commands.append((run_cmd, val[:100]))
        except (OSError, json.JSONDecodeError):
            pass

    if (repo_dir / "go.mod").is_file():
        stacks.append("Go")
        commands.append(("go test ./...", "运行 Go 单元测试"))
    if (repo_dir / "Cargo.toml").is_file():
        stacks.append("Rust")
        commands.append(("cargo test", "运行 Rust 测试"))
    if (repo_dir / "pyproject.toml").is_file() or (repo_dir / "requirements.txt").is_file():
        stacks.append("Python")
    if (repo_dir / "wrangler.toml").is_file() or (repo_dir / "wrangler.jsonc").is_file() or (repo_dir / "wrangler.json").is_file():
        stacks.append("Cloudflare Workers")
    if (repo_dir / "project.config.json").is_file() or (repo_dir / "miniprogram").is_dir():
        stacks.append("微信小程序")
    if any((repo_dir / f).is_file() for f in ("docker-compose.yml", "docker-compose.yaml", "compose.yml")):
        stacks.append("Docker Compose")

    mk = repo_dir / "Makefile"
    if mk.is_file():
        stacks.append("Makefile")
        try:
            mk_text = mk.read_text(encoding="utf-8", errors="replace")
            targets = re.findall(r"^([a-zA-Z0-9][a-zA-Z0-9_.-]*)\s*:(?!=)", mk_text, re.M)
            seen: set[str] = set()
            for t in targets:
                if t.startswith(".") or t in ("PHONY", "DEFAULT", "SUFFIXES") or t in seen:
                    continue
                seen.add(t)
                commands.append((f"make {t}", "Makefile 目标"))
                if len(seen) >= 8:
                    break
        except OSError:
            pass

    return stacks, commands[:12]


def _list_top_entries(repo_dir: Path) -> list[str]:
    items: list[str] = []
    try:
        for child in sorted(repo_dir.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if child.name.startswith(".") or child.name in _IGNORED_TOP_DIRS:
                continue
            items.append(f"`{child.name}/`" if child.is_dir() else f"`{child.name}`")
            if len(items) >= 16:
                break
    except OSError:
        return []
    return items


def _extract_agents_highlights(agents_path: Path, max_chars: int = 1800) -> str:
    try:
        raw = agents_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return _clean_doc_block(raw, max_chars=max_chars, max_lines=45)


def _extract_readme_summary(repo_dir: Path, max_chars: int = 2000) -> str:
    for cand in ("README.md", "README.zh-CN.md", "readme.md"):
        p = repo_dir / cand
        if p.is_file():
            try:
                raw = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""
            return _clean_doc_block(raw, max_chars=max_chars, max_lines=50)
    return ""


def _redact_secrets_in_text(text: str) -> str:
    """Fail-safe secret redaction so generated skills never leak tokens/keys."""
    safe_lines: list[str] = []
    in_priv_key = False
    for ln in text.splitlines():
        if _PRIVATE_KEY_RE.search(ln):
            in_priv_key = True
            safe_lines.append("[REDACTED_PRIVATE_KEY_BLOCK]")
            continue
        if in_priv_key:
            if "END" in ln and "PRIVATE KEY" in ln:
                in_priv_key = False
            continue
        if scan_text_for_secrets(ln):
            safe_lines.append("<!-- [REDACTED: potential secret line removed by homerepo] -->")
            continue
        safe_lines.append(ln)
    return "\n".join(safe_lines)


def render_project_skill(
    project: dict,
    slug: str,
    cfg: dict,
    host_list: list[dict],
    today: datetime.date,
    existing_text: str = "",
) -> str:
    repo_dir = Path(project["path"])
    repo_tilde = to_tilde_path(repo_dir)
    name = project["name"]
    active_days = int(cfg.get("active_days", DEFAULT_ACTIVE_DAYS))
    active = is_active_project(project, today, active_days)
    tier = "active" if active else "cold"

    skills_cfg = cfg.get("skills") if isinstance(cfg.get("skills"), dict) else {}
    invocation_mode = str(skills_cfg.get("invocation_mode", "slash_only")).strip()
    max_desc = int(skills_cfg.get("max_desc_chars", 44))
    short_desc = _make_short_description(project, active=active, max_chars=max_desc)

    disable_model = invocation_mode == "slash_only" or (invocation_mode == "active_auto" and not active)

    # Detect repo kind & sub-repos
    sub_repos = _detect_sub_repos(repo_dir)
    if project.get("is_git"):
        repo_kind = "wechat-git" if project.get("tag") == "wechat" else "git"
    elif sub_repos:
        repo_kind = "multi-repo-container"
    else:
        repo_kind = "workspace-dir"

    remote_url = sanitize_remote_url(sh_git(["remote", "get-url", "origin"], repo_dir)) if project.get("is_git") else ""
    linked_hosts = find_hosts_for_project(host_list, project)
    stacks, commands = _inspect_tech_and_commands(repo_dir)
    top_entries = _list_top_entries(repo_dir)

    # Preserve manual section
    manual_body, _ = extract_manual_block(existing_text)

    # Frontmatter
    fm_lines = [
        "---",
        f"name: {slug}",
        f"description: {_yaml_scalar(short_desc)}",
    ]
    if disable_model:
        fm_lines.append("disable-model-invocation: true")
    fm_lines.extend(
        [
            "metadata:",
            "  managed_by: homerepo",
            f"  repo_name: {_yaml_scalar(name)}",
            f"  repo_path: {_yaml_scalar(repo_tilde)}",
            f"  repo_kind: {repo_kind}",
            f"  tier: {tier}",
            "---",
        ]
    )

    # Auto body
    lines: list[str] = [AUTO_START, f"# {name}", ""]
    desc_full = clean_markdown_line(project.get("summary") or "")
    if desc_full:
        lines.append(f"> {desc_full}")
        lines.append("")

    # Section 1: Identity & Layout
    lines.append("## 1. 项目档案")
    lines.append("")
    lines.append(f"- **本地路径**：`{repo_tilde}`")
    kind_label = {
        "git": "Git 单仓",
        "wechat-git": "微信小程序 / Git 仓",
        "multi-repo-container": f"多仓容器目录（含 {len(sub_repos)} 个子仓）",
        "workspace-dir": "非 Git 工作目录",
    }[repo_kind]
    lines.append(f"- **仓库形态**：{kind_label} · {'活跃主力' if active else '冷仓'}")
    if remote_url:
        lines.append(f"- **Git 远端**：`{remote_url}`")
    if project.get("aliases"):
        lines.append(f"- **别名**：{', '.join(f'`{a}`' for a in project['aliases'])}")
    if stacks:
        lines.append(f"- **识别技术栈**：{' / '.join(stacks)}")
    if top_entries:
        lines.append(f"- **顶层结构**：{', '.join(top_entries)}")
    lines.append("")

    if sub_repos:
        lines.append("### 包含子仓（操作 Git / 构建请进入具体子仓目录）")
        lines.append("")
        lines.append("| 子仓 | 路径 | 规则/文档 | 远端 |")
        lines.append("|---|---|---|---|")
        for sr in sub_repos:
            lines.append(f"| `{sr['name']}` | `{sr['path']}` | {sr['docs']} | `{sr['remote']}` |")
        lines.append("")

    # Section 2: Project Core Content & Architecture
    lines.append("## 2. 项目核心内容与现状")
    lines.append("")

    pointers = project.get("pointers") if isinstance(project.get("pointers"), dict) else {}
    state_abs = pointers.get("state")
    state_rel = ""
    if state_abs:
        try:
            state_rel = Path(state_abs).resolve().relative_to(repo_dir.resolve()).as_posix()
        except (ValueError, OSError):
            state_rel = Path(state_abs).name
    state_full = project.get("state_full") or ""
    if not state_full and state_abs:
        sp = Path(state_abs)
        if sp.is_file():
            try:
                state_full = sp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                state_full = ""

    has_overview = False
    if state_full.strip():
        cleaned_state = _clean_doc_block(state_full, max_chars=3600, max_lines=70)
        if cleaned_state:
            lines.append(f"以下内容同步自原地 `{repo_tilde}/{state_rel}`：")
            lines.append("")
            lines.append(cleaned_state)
            lines.append("")
            has_overview = True

    agents_path = repo_dir / "AGENTS.md"
    claude_path = repo_dir / "CLAUDE.md"
    rule_doc = agents_path if agents_path.is_file() else (claude_path if claude_path.is_file() else None)

    if rule_doc is not None and (not has_overview or len(state_full) < 600):
        ag_highlights = _extract_agents_highlights(rule_doc, max_chars=2200 if not has_overview else 1400)
        if ag_highlights:
            lines.append(f"以下核心规范摘自 `{repo_tilde}/{rule_doc.name}`：")
            lines.append("")
            lines.append(ag_highlights)
            lines.append("")
            has_overview = True

    if not has_overview:
        readme_block = _extract_readme_summary(repo_dir, max_chars=2200)
        if readme_block:
            lines.append(f"以下项目说明摘自 `{repo_tilde}/README.md`：")
            lines.append("")
            lines.append(readme_block)
            lines.append("")
            has_overview = True

    if not has_overview:
        lines.append(f"当前目录暂无 `STATE.md` / `AGENTS.md` / `README.md` 摘要；进入 `{repo_tilde}` 后直接查看源码与配置。")
        lines.append("")

    # Open asks if any
    open_asks = project.get("open_asks") or []
    if open_asks:
        lines.append("### 当前未关闭待拍板（ASKS）")
        lines.append("")
        for a in open_asks[:8]:
            parts: list[str] = []
            if a.get("due"):
                parts.append(f"[due {a['due']}]")
            if a.get("id"):
                parts.append(f"`{a['id']}`")
            prefix = (" ".join(parts) + " ") if parts else ""
            lines.append(f"- {prefix}{a.get('text', '')}")
        lines.append("")

    # Section 3: Commands
    if commands:
        lines.append("## 3. 常用命令速查")
        lines.append("")
        lines.append(f"所有命令须在 `{repo_tilde}` 目录下执行：")
        lines.append("")
        for cmd, desc in commands:
            lines.append(f"- `{cmd}` — {desc}")
        lines.append("")

    # Section 4: Deploy & Remote Hosts
    if linked_hosts:
        lines.append("## 4. 关联远程服务器与安全护栏")
        lines.append("")
        for h in linked_hosts:
            guard = h.get("guardrail") or "SSH 排查只读优先；涉及生产重启、改配置或删数据前必须经用户确认。"
            lines.append(f"- **主机 `{h['alias']}`**（通道：`{h.get('channel') or '见 ~/homerepo/local/hosts.md'}`）")
            if h.get("services"):
                lines.append(f"  - 承载服务：{h['services']}")
            lines.append(f"  - 安全护栏：{guard}")
        lines.append("")

    # Section 5: Key Files Map
    lines.append("## 5. 项目关键文件地图")
    lines.append("")
    key_files: list[tuple[str, str]] = []
    if agents_path.is_file():
        key_files.append(("工程规则 `AGENTS.md`", f"`{repo_tilde}/AGENTS.md`"))
    if claude_path.is_file():
        key_files.append(("Claude 规则 `CLAUDE.md`", f"`{repo_tilde}/CLAUDE.md`"))
    if state_rel:
        key_files.append(("状态摘要 `STATE.md`", f"`{repo_tilde}/{state_rel}`"))
    dec_p = find_first(repo_dir, DECISIONS_CANDIDATES)
    if dec_p:
        key_files.append(("架构决策 `DECISIONS.md`", f"`{to_tilde_path(dec_p)}`"))
    les_p = find_first(repo_dir, LESSONS_CANDIDATES)
    if les_p:
        key_files.append(("踩坑记录 `LESSONS.md`", f"`{to_tilde_path(les_p)}`"))
    ask_p = find_first(repo_dir, ASKS_CANDIDATES)
    if ask_p:
        key_files.append(("待拍板队列 `ASKS.md`", f"`{to_tilde_path(ask_p)}`"))
    if (repo_dir / "README.md").is_file():
        key_files.append(("项目说明 `README.md`", f"`{repo_tilde}/README.md`"))
    if (repo_dir / ".agents" / "skills").is_dir():
        key_files.append(("仓内专用 Skills", f"`{repo_tilde}/.agents/skills/`"))

    if key_files:
        for label, fpath in key_files:
            lines.append(f"- **{label}**：{fpath}")
    else:
        lines.append(f"- 项目根目录：`{repo_tilde}`（按需探索）")
    lines.append("")

    # Section 6: Full Lifecycle Management
    lines.append("## 6. 项目全生命周期管理")
    lines.append("")
    if sub_repos:
        lines.append(f"1. **进场接手**：进入对应子仓目录开展工作，先看 `git status` 与各子仓 `AGENTS.md`。")
        lines.append(f"2. **开发与交付**：所有 `git` / 构建 / 测试 / 部署命令严格限定在具体子仓目录执行，严禁污染 `~/homerepo`。")
    else:
        lines.append(f"1. **进场接手**：所有操作显式定位到 `{repo_tilde}`（`cd {repo_tilde}` 或 `git -C {repo_tilde}`）；涉及写代码或发布前，先核对最新 `git status` 与原仓 `AGENTS.md`（若存在）。")
        lines.append(f"2. **开发与交付**：遵守该仓自己的构建、校验与发布流程；通过本地验证后按已配置线上通道快速上线。")
    if active:
        lines.append(f"3. **状态与知识维护**：实质改动结束后，更新原地 `{state_rel or '.homerepo/STATE.md'}`（保持 ≤ 45 行）、关键决策记 `DECISIONS.md`、踩坑记 `LESSONS.md`；重要稳定经验也可直接写在本文件底部「人工专属补充」区，并执行 `homerepo refresh` 同步本 Skill。")
    else:
        lines.append(f"3. **冷仓唤醒与维护**：纯查看/探索时保持只读，不主动建状态文件；若重新激活进入实质开发，跑 `homerepo state {name} --init` 建档并在收口后执行 `homerepo refresh` 同步本 Skill。")
    lines.append(
        f"4. **删除项目联动**：当用户决定彻底删除 `{name}` 时，先检查未提交/未推送改动与关联远程服务，经用户确认后删除 `{repo_tilde}`，并**同步删除本 Skill 目录 `~/homerepo/.agents/skills/{slug}/`**（或执行 `homerepo skills sync --prune --apply` 自动级联清理）。"
    )
    lines.append(AUTO_END)
    lines.append("")
    lines.append(MANUAL_START)
    lines.append(manual_body)
    lines.append(MANUAL_END)
    lines.append("")

    body = _redact_secrets_in_text("\n".join(lines))
    return "\n".join(fm_lines) + "\n\n" + body + "\n"


def _backup_manual_before_delete(
    slug: str,
    skill_dir: Path,
    data_dir: Path,
) -> Path | None:
    skill_md = skill_dir / "SKILL.md"
    has_refs = (skill_dir / "references").is_dir() and any((skill_dir / "references").iterdir())
    has_manual = False
    if skill_md.is_file():
        _, has_manual = extract_manual_block(skill_md.read_text(encoding="utf-8", errors="replace"))
    if not has_manual and not has_refs:
        return None
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = data_dir / "trash" / "skills" / f"{slug}-{ts}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(skill_dir, dst)
    return dst


def sync_project_skills(
    projects: list[dict],
    cfg: dict,
    data_dir: Path,
    skills_dir: Path | None = None,
    *,
    prune: bool = False,
    apply_prune: bool = False,
    dry_run: bool = False,
    only_repo: str | None = None,
) -> dict:
    """Idempotently sync 1:1 project skills under ~/homerepo/.agents/skills/."""
    target_dir = (skills_dir or default_skills_dir(data_dir=data_dir)).resolve()
    host_list = parse_hosts_md(data_dir)
    today = datetime.date.today()

    skills_cfg = cfg.get("skills") if isinstance(cfg.get("skills"), dict) else {}
    include_cold = bool(skills_cfg.get("include_cold", True))
    exclude_set = {str(x).strip() for x in (skills_cfg.get("exclude") or []) if str(x).strip()}
    active_days = int(cfg.get("active_days", DEFAULT_ACTIVE_DAYS))

    filtered: list[dict] = []
    for p in projects:
        if p["name"] in exclude_set:
            continue
        if not include_cold and not is_active_project(p, today, active_days):
            continue
        filtered.append(p)

    slug_map = assign_project_slugs(filtered, cfg)
    desired_slugs = set(slug_map.values())

    created: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    skipped_unmanaged: list[str] = []
    orphan_candidates: list[str] = []
    pruned: list[str] = []
    backed_up: list[str] = []

    if not dry_run:
        target_dir.mkdir(parents=True, exist_ok=True)

    for p in filtered:
        slug = slug_map[p["path"]]
        if only_repo and only_repo not in (p["name"], slug):
            continue
        sdir = target_dir / slug
        smd = sdir / "SKILL.md"
        existing_text = ""
        if smd.is_file():
            managed, _ = is_managed_skill(smd)
            if not managed:
                skipped_unmanaged.append(slug)
                continue
            existing_text = smd.read_text(encoding="utf-8", errors="replace")

        rendered = render_project_skill(
            p,
            slug,
            cfg,
            host_list,
            today,
            existing_text=existing_text,
        )

        if smd.is_file() and existing_text == rendered:
            unchanged.append(slug)
            continue

        if smd.is_file():
            updated.append(slug)
        else:
            created.append(slug)

        if not dry_run:
            sdir.mkdir(parents=True, exist_ok=True)
            atomic_write_text(smd, rendered)

    # Detect & optionally prune orphan managed skills (only when syncing full set)
    if not only_repo and target_dir.is_dir():
        for child in sorted(target_dir.iterdir(), key=lambda x: x.name):
            if not child.is_dir() or child.name in desired_slugs:
                continue
            smd = child / "SKILL.md"
            managed, _ = is_managed_skill(smd)
            if not managed:
                continue
            orphan_candidates.append(child.name)
            if prune and apply_prune and not dry_run:
                bk = _backup_manual_before_delete(child.name, child, data_dir)
                if bk is not None:
                    backed_up.append(str(bk))
                shutil.rmtree(child)
                pruned.append(child.name)

    return {
        "skills_dir": str(target_dir),
        "total_target": len(filtered),
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "skipped_unmanaged": skipped_unmanaged,
        "orphans": orphan_candidates,
        "pruned": pruned,
        "backed_up": backed_up,
        "slug_map": {p["name"]: slug_map[p["path"]] for p in filtered},
        "dry_run": dry_run,
    }


def list_managed_skills(skills_dir: Path | None = None) -> list[dict]:
    target_dir = (skills_dir or default_skills_dir()).resolve()
    if not target_dir.is_dir():
        return []
    out: list[dict] = []
    for child in sorted(target_dir.iterdir(), key=lambda x: x.name):
        if not child.is_dir():
            continue
        smd = child / "SKILL.md"
        managed, fm = is_managed_skill(smd)
        if not managed:
            continue
        meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
        size_bytes = smd.stat().st_size if smd.is_file() else 0
        out.append(
            {
                "slug": child.name,
                "name": fm.get("name", child.name),
                "description": fm.get("description", ""),
                "repo_name": meta.get("repo_name", ""),
                "repo_path": meta.get("repo_path", ""),
                "tier": meta.get("tier", ""),
                "repo_kind": meta.get("repo_kind", ""),
                "size_bytes": size_bytes,
                "path": str(smd),
            }
        )
    return out
