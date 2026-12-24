"""Read-only whole-machine repository & asks tidying radar for HomeRepo."""

from __future__ import annotations

import datetime
from pathlib import Path

from .config import (
    DEFAULT_ACTIVE_DAYS,
    DEFAULT_COLD_DAYS,
    DEFAULT_STALE_ASK_DAYS,
    DEFAULT_STALE_DIRTY_DAYS,
    STATE_RECOMMENDED_MAX_LINES,
)
from .render import is_active_project


def _days_since(iso_date: str, ref_today: datetime.date) -> int | None:
    if not iso_date:
        return None
    try:
        d = datetime.date.fromisoformat(iso_date)
    except ValueError:
        return None
    return (ref_today - d).days


def _short_path(raw: str) -> str:
    return raw.replace(str(Path.home()), "~", 1)


def build_tidy_report(
    projects: list[dict],
    open_asks: list[dict],
    cfg: dict,
    *,
    stale_days: int = DEFAULT_STALE_DIRTY_DAYS,
    ask_stale_days: int = DEFAULT_STALE_ASK_DAYS,
    cold_days: int = DEFAULT_COLD_DAYS,
    max_state_lines: int = STATE_RECOMMENDED_MAX_LINES,
    today: datetime.date | None = None,
    duplicate_skills: list[dict] | None = None,
) -> dict:
    """Analyze scanned projects & open asks into an actionable, read-only tidying report."""
    ref_today = today or datetime.date.today()
    active_days = int(cfg.get("active_days", DEFAULT_ACTIVE_DAYS))

    stale_dirty: list[dict] = []
    unpushed: list[dict] = []
    no_remote: list[dict] = []
    state_over_limit: list[dict] = []
    state_missing_active: list[dict] = []
    cold_repos: list[dict] = []

    for p in projects:
        age = _days_since(p.get("last_date") or "", ref_today)
        active = is_active_project(p, ref_today, active_days)

        if p.get("dirty") and (age is None or age >= stale_days):
            stale_dirty.append(
                {
                    "name": p["name"],
                    "tag": p.get("tag", ""),
                    "path": p["path"],
                    "branch": p.get("branch", ""),
                    "last_date": p.get("last_date", ""),
                    "age_days": age,
                    "dirty_count": p.get("dirty_count", 0),
                }
            )

        if p.get("is_git"):
            if int(p.get("ahead") or 0) > 0:
                unpushed.append(
                    {
                        "name": p["name"],
                        "path": p["path"],
                        "branch": p.get("branch", ""),
                        "ahead": int(p["ahead"]),
                        "last_date": p.get("last_date", ""),
                    }
                )
            elif not p.get("has_remote"):
                no_remote.append(
                    {
                        "name": p["name"],
                        "tag": p.get("tag", ""),
                        "path": p["path"],
                        "last_date": p.get("last_date", ""),
                    }
                )

        state_ptr = (p.get("pointers") or {}).get("state")
        state_lines = int(p.get("state_lines") or 0)
        if state_ptr and state_lines > max_state_lines:
            state_over_limit.append(
                {
                    "name": p["name"],
                    "path": state_ptr,
                    "lines": state_lines,
                    "max_lines": max_state_lines,
                }
            )
        elif active and not state_ptr:
            state_missing_active.append(
                {
                    "name": p["name"],
                    "tag": p.get("tag", ""),
                    "path": p["path"],
                    "last_date": p.get("last_date", ""),
                    "dirty": bool(p.get("dirty")),
                }
            )

        if (
            not p.get("dirty")
            and not p.get("open_asks")
            and age is not None
            and age >= cold_days
        ):
            cold_repos.append(
                {
                    "name": p["name"],
                    "tag": p.get("tag", ""),
                    "path": p["path"],
                    "last_date": p.get("last_date", ""),
                    "age_days": age,
                }
            )

    stale_asks: list[dict] = []
    for a in open_asks:
        due_str = a.get("due") or ""
        created_str = a.get("created") or ""
        due_delta = _days_since(due_str, ref_today) if due_str else None
        created_age = _days_since(created_str, ref_today) if created_str else None
        overdue = due_delta is not None and due_delta > 0
        aged = created_age is not None and created_age >= ask_stale_days
        if overdue or aged:
            stale_asks.append(
                {
                    "project": a["project"],
                    "id": a["id"],
                    "due": due_str,
                    "created": created_str,
                    "overdue_days": due_delta if overdue else 0,
                    "age_days": created_age,
                    "overdue": overdue,
                    "text": a["text"],
                }
            )

    stale_dirty.sort(key=lambda x: (-(x["age_days"] if x["age_days"] is not None else 99999), x["name"].lower()))
    unpushed.sort(key=lambda x: (-x["ahead"], x["name"].lower()))
    no_remote.sort(key=lambda x: x["name"].lower())
    state_over_limit.sort(key=lambda x: (-x["lines"], x["name"].lower()))
    state_missing_active.sort(key=lambda x: (0 if x["dirty"] else 1, x["name"].lower()))
    cold_repos.sort(key=lambda x: (-x["age_days"], x["name"].lower()))
    stale_asks.sort(
        key=lambda x: (
            0 if x["overdue"] else 1,
            -(x["overdue_days"] or 0),
            -(x["age_days"] or 0),
            x["project"].lower(),
        )
    )

    dup_skills = list(duplicate_skills or [])
    actionable = (
        len(stale_dirty)
        + len(unpushed)
        + len(no_remote)
        + len(stale_asks)
        + len(state_over_limit)
        + len(state_missing_active)
        + len(dup_skills)
    )

    return {
        "generated_on": ref_today.isoformat(),
        "thresholds": {
            "stale_days": stale_days,
            "ask_stale_days": ask_stale_days,
            "cold_days": cold_days,
            "max_state_lines": max_state_lines,
        },
        "summary": {
            "total_projects": len(projects),
            "dirty_total": sum(1 for p in projects if p.get("dirty")),
            "stale_dirty": len(stale_dirty),
            "unpushed": len(unpushed),
            "no_remote": len(no_remote),
            "stale_asks": len(stale_asks),
            "state_over_limit": len(state_over_limit),
            "state_missing_active": len(state_missing_active),
            "duplicate_skills": len(dup_skills),
            "cold_repos": len(cold_repos),
            "actionable_count": actionable,
        },
        "stale_dirty": stale_dirty,
        "unpushed": unpushed,
        "no_remote": no_remote,
        "stale_asks": stale_asks,
        "state_over_limit": state_over_limit,
        "state_missing_active": state_missing_active,
        "duplicate_skills": dup_skills,
        "cold_repos": cold_repos,
    }


def format_tidy_report(report: dict, *, cached: bool = False) -> str:
    s = report["summary"]
    th = report["thresholds"]
    cache_tag = " [cached]" if cached else ""
    lines = [
        f"# HomeRepo Tidy Report ({report['generated_on']}){cache_tag}",
        (
            f"Scanned {s['total_projects']} projects · {s['dirty_total']} dirty · "
            f"{s['actionable_count']} actionable item(s) · {s['cold_repos']} cold repo(s) (>={th['cold_days']}d)"
        ),
    ]

    if report["stale_dirty"]:
        lines.append(f"\n## 1. Stale Dirty Worktrees (>={th['stale_days']}d since last commit) [{len(report['stale_dirty'])}]")
        for item in report["stale_dirty"]:
            age_lbl = f"{item['age_days']}d ago" if item["age_days"] is not None else "no commits"
            cnt_lbl = f", {item['dirty_count']} changed" if item.get("dirty_count") else ""
            lines.append(
                f"- **{item['name']}** ({item['last_date'] or '—'}, {age_lbl}{cnt_lbl}) -> `{_short_path(item['path'])}`"
            )

    if report["unpushed"]:
        lines.append(f"\n## 2. Unpushed Local Commits [{len(report['unpushed'])}]")
        for item in report["unpushed"]:
            lines.append(
                f"- **{item['name']}** ({item['branch'] or 'HEAD'}, ahead {item['ahead']}) -> `{_short_path(item['path'])}`"
            )

    if report["no_remote"]:
        lines.append(f"\n## 3. Local-Only Git Repos (No Remote) [{len(report['no_remote'])}]")
        for item in report["no_remote"]:
            lines.append(f"- **{item['name']}** ({item['last_date'] or '—'}) -> `{_short_path(item['path'])}`")

    if report["stale_asks"]:
        lines.append(f"\n## 4. Overdue / Stale Asks (>={th['ask_stale_days']}d) [{len(report['stale_asks'])}]")
        for item in report["stale_asks"]:
            tag = f"OVERDUE +{item['overdue_days']}d" if item["overdue"] else f"age {item['age_days']}d"
            lines.append(f"- **{item['project']}** (`{item['id']}`, {tag}): {item['text']}")
            lines.append(f"    hint: `homerepo ask {item['project']} done|dropped {item['id']} \"<conclusion>\"`")

    if report["state_over_limit"] or report["state_missing_active"]:
        lines.append("\n## 5. STATE.md Hygiene")
        for item in report["state_over_limit"]:
            lines.append(
                f"- [OVER LIMIT] **{item['name']}**: {item['lines']}/{item['max_lines']} lines (`{_short_path(item['path'])}`)"
            )
        for item in report["state_missing_active"]:
            dirty_sfx = " · dirty" if item.get("dirty") else ""
            lines.append(
                f"- [MISSING] **{item['name']}** ({item['last_date'] or '—'}{dirty_sfx}) -> `homerepo state {item['name']} --init`"
            )

    if report.get("duplicate_skills"):
        lines.append(f"\n## 6. Duplicate / Diverged Skills Across Repos [{len(report['duplicate_skills'])}]")
        for item in report["duplicate_skills"][:10]:
            tag = "DIVERGED" if item.get("status") == "diverged" else "IDENTICAL"
            lines.append(
                f"- [{tag}] **{item['name']}** ({item['copy_count']} copies; newest: `{item['newest_path']}`)"
            )
        lines.append("    hint: run `homerepo skills audit` for full four-bucket details")

    if report["cold_repos"]:
        sec_num = 7 if report.get("duplicate_skills") else 6
        lines.append(f"\n## {sec_num}. Cold Repos (>={th['cold_days']}d clean & idle) [{len(report['cold_repos'])}]")
        for item in report["cold_repos"][:12]:
            lines.append(f"- **{item['name']}** ({item['last_date']}, {item['age_days']}d) -> `{_short_path(item['path'])}`")
        if len(report["cold_repos"]) > 12:
            lines.append(f"- ... (+{len(report['cold_repos']) - 12} more; use `--json` for full list)")

    if s["actionable_count"] == 0:
        lines.append("\nResult: CLEAN — no urgent project tidying items found.")
    else:
        lines.append(f"\nResult: {s['actionable_count']} actionable item(s) ready for review (read-only scan).")
    return "\n".join(lines)
