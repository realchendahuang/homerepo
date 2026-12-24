"""Markdown rendering for local/projects.md and local/asks.md."""

from __future__ import annotations

import datetime
from pathlib import Path

from .config import COLD_DESC_MAX_CHARS, DEFAULT_ACTIVE_DAYS, DESC_MAX_CHARS, parse_code_roots


def is_active_project(
    project: dict,
    today: datetime.date | None = None,
    active_days: int = DEFAULT_ACTIVE_DAYS,
) -> bool:
    if project.get("state") or project.get("dirty") or project.get("open_asks"):
        return True
    last_date = project.get("last_date") or ""
    if last_date:
        ref_today = today or datetime.date.today()
        try:
            commit_date = datetime.date.fromisoformat(last_date)
            if (ref_today - commit_date).days <= active_days:
                return True
        except ValueError:
            pass
    return False


def _format_project_row(p: dict, desc_limit: int = DESC_MAX_CHARS) -> str:
    status_bits: list[str] = []
    if p.get("tag"):
        status_bits.append(p["tag"])
    if p["dirty"]:
        status_bits.append("dirty")
    if p["branch"] and p["branch"] not in ("main", "master"):
        status_bits.append(p["branch"])
    status_bits.extend(p["markers"])
    flags = " · ".join(status_bits) if status_bits else "—"
    raw_summary = p["summary"]
    if len(raw_summary) > desc_limit:
        raw_summary = raw_summary[: desc_limit - 1] + "…"
    summary = raw_summary.replace("|", "\\|")
    short_path = p["path"].replace(str(Path.home()), "~", 1)
    return f"| **{p['name']}** | {summary} | {p['last_date'] or '—'} | `{flags}` | `{short_path}` |"


def render_projects_md(
    projects: list[dict],
    cfg: dict,
    today: datetime.date | None = None,
) -> str:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    root_entries = parse_code_roots(cfg)
    roots_str = ", ".join(
        f"{r['raw']} [{r['tag']}]" if r["tag"] else r["raw"]
        for r in root_entries
    )
    active_days = int(cfg.get("active_days", DEFAULT_ACTIVE_DAYS))
    ref_today = today or datetime.date.today()

    active = [p for p in projects if is_active_project(p, ref_today, active_days)]
    cold = [p for p in projects if not is_active_project(p, ref_today, active_days)]

    dirty_count = sum(1 for p in projects if p["dirty"])
    git_count = sum(1 for p in projects if p["is_git"])

    lines = [
        "# Projects Index（自动生成薄路由表）",
        "",
        (
            f"> 生成时间：`{now}` · 扫描目录：`{roots_str}` · 共 `{len(projects)}` 个项目"
            f"（活跃主力 `{len(active)}` 个，冷仓 `{len(cold)}` 个；`{git_count}` 个 Git 仓，`{dirty_count}` 个有未提交改动）"
        ),
        "> **规则**：本文件由 `homerepo refresh` 自动生成，勿手改。命中项目后请运行 `homerepo show <repo>` 或原地读取目标仓 `AGENTS.md` / `STATE.md`。远程主机见 `local/hosts.md`，整机运维见 `local/system/`。",
        "",
        f"## 活跃主力项目（含原地 STATE / 近 {active_days} 天提交 / dirty）",
        "",
    ]

    if active:
        lines.extend(
            [
                "| 项目 | 简介 | 最近提交 | 状态 / 来源与现场标记 | 路径 |",
                "|---|---|---|---|---|",
            ]
        )
        for p in active:
            lines.append(_format_project_row(p, DESC_MAX_CHARS))
    else:
        lines.append("当前无活跃主力项目。")

    with_state = [p for p in active if p["state"]]
    if with_state:
        lines.extend(["", "### 原地 STATE 摘要", ""])
        for p in with_state:
            tag_suffix = f" `{p['tag']}`" if p.get("tag") else ""
            lines.append(f"- **{p['name']}**{tag_suffix}：{p['state']}")

    lines.extend(["", "## 其余冷仓（按需懒加载）", ""])
    if cold:
        lines.extend(
            [
                "| 项目 | 简介 | 最近提交 | 标记 | 路径 |",
                "|---|---|---|---|---|",
            ]
        )
        for p in cold:
            lines.append(_format_project_row(p, COLD_DESC_MAX_CHARS))
    else:
        lines.append("当前无其余冷仓。")

    lines.append("")
    return "\n".join(lines)


def render_asks_md(open_asks: list[dict]) -> str:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Open Asks（全机跨项目待拍板汇总）",
        "",
        f"> 生成时间：`{now}` · 共 `{len(open_asks)}` 项待处理（来自各项目 `.homerepo/ASKS.md` / `orbital/ASKS.md` / `ASKS.md`）",
        "> **规则**：本文件由 `homerepo refresh` 自动折叠生成。推荐使用 `homerepo ask <repo> open|done|dropped ...` 安全写入原仓 `ASKS.md`。",
        "",
    ]
    if not open_asks:
        lines.append("当前无跨会话待拍板事项。")
    else:
        for a in open_asks:
            due = f"[due:{a['due']}] " if a.get("due") else ""
            created = f"{a['created']} " if a.get("created") else ""
            line = f"- **{a['project']}** (`{a['id']}`) {due}{created}{a['text']}"
            lines.append(line)
            if a.get("details"):
                lines.append(f"  > {a['details']}")
    lines.append("")
    return "\n".join(lines)
