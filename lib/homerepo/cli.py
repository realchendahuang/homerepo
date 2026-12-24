"""Command-line handlers and argument parser for HomeRepo."""

from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

from .asks import (
    ASK_ID_RE,
    escape_note,
    generate_ask_id,
    parse_all_ask_ids,
    parse_open_asks,
    sanitize_single_line,
)
from .audit import audit_skills, format_skills_audit
from .config import (
    ASKS_CANDIDATES,
    DEFAULT_COLD_DAYS,
    DEFAULT_DATA_DIR,
    DEFAULT_STALE_ASK_DAYS,
    DEFAULT_STALE_DIRTY_DAYS,
    INIT_SYSTEM_TEMPLATES,
    INIT_TOP_TEMPLATES,
    STATE_CANDIDATES,
    STATE_RECOMMENDED_MAX_LINES,
    TEMPLATES_DIR,
    VERSION,
    load_config,
    resolve_data_dir,
)
from .doctor import run_doctor
from .hosts import find_hosts_for_project, parse_hosts_md
from .manifest import ensure_repos, lookup_manifest_entry, sync_manifest
from .render import render_asks_md, render_projects_md
from .router import route_all, scan_system_docs
from .skills import list_managed_skills, sync_project_skills
from .scanner import (
    load_index_cache,
    resolve_target_repo,
    save_index_cache,
    scan_projects,
)
from .setup import run_setup
from .status import build_status_report, format_status_report
from .tidy import build_tidy_report, format_tidy_report
from .utils import atomic_write_text, find_first, read_state_full, sh_git
from .worktree import add_worktree, list_secondary_worktrees, remove_worktree, resolve_worktrees_root


def cmd_init(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []

    for name in INIT_TOP_TEMPLATES:
        dst = data_dir / name
        if dst.exists():
            skipped.append(name)
            continue
        atomic_write_text(dst, (TEMPLATES_DIR / name).read_text(encoding="utf-8"))
        created.append(name)

    sys_dir = data_dir / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    for name in INIT_SYSTEM_TEMPLATES:
        rel = f"system/{name}"
        dst = sys_dir / name
        if dst.exists():
            skipped.append(rel)
            continue
        atomic_write_text(dst, (TEMPLATES_DIR / "system" / name).read_text(encoding="utf-8"))
        created.append(rel)

    print(f"HomeRepo private data initialized at: {data_dir}")
    if created:
        print("  created:", ", ".join(created))
    if skipped:
        print("  kept existing:", ", ".join(skipped))
    return 0


def cmd_refresh(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    projects, open_asks = scan_projects(cfg, include_state_full=True)
    atomic_write_text(data_dir / "projects.md", render_projects_md(projects, cfg))
    atomic_write_text(data_dir / "asks.md", render_asks_md(open_asks))
    save_index_cache(data_dir, cfg, projects, open_asks)
    manifest_msg = ""
    if not getattr(args, "no_manifest", False):
        mres = sync_manifest(
            data_dir,
            projects,
            cfg,
            prune=bool(getattr(args, "prune_manifest", False)),
        )
        manifest_msg = f", {mres['total']} repos -> manifest.json"
        if mres["preserved_missing"]:
            manifest_msg += f" ({len(mres['preserved_missing'])} missing locally)"
    skill_msg = ""
    if not getattr(args, "no_skills", False):
        res = sync_project_skills(
            projects,
            cfg,
            data_dir,
            prune=bool(getattr(args, "prune", False)),
            apply_prune=bool(getattr(args, "prune", False)),
        )
        skill_msg = (
            f", skills +{len(res['created'])}/~{len(res['updated'])}"
            f"/={len(res['unchanged'])}"
            + (f"/-{len(res['pruned'])}" if res["pruned"] else "")
        )
        if res["orphans"] and not res["pruned"]:
            skill_msg += f" (orphans: {len(res['orphans'])}, run `homerepo refresh --prune` to clean)"
    print(
        f"Refreshed {data_dir}: {len(projects)} projects -> projects.md, "
        f"{len(open_asks)} open asks -> asks.md{manifest_msg}{skill_msg}"
    )
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    action = args.skills_action

    if action == "list":
        from .skills import default_skills_dir

        items = list_managed_skills(default_skills_dir(data_dir=data_dir))
        if args.json:
            print(json.dumps({"total": len(items), "skills": items}, ensure_ascii=False, indent=2))
            return 0
        print(f"Managed Project Skills ({len(items)}):")
        for it in items:
            kb = it["size_bytes"] / 1024.0
            print(f"  /{it['slug']:30} [{it['tier']:6}] {kb:4.1f} KB  {it['repo_path']}  — {it['description']}")
        return 0

    if action == "audit":
        cfg = load_config(data_dir)
        cached = None if getattr(args, "live", False) else load_index_cache(data_dir, cfg)
        if cached is not None:
            projects, _ = cached
        else:
            projects, _ = scan_projects(cfg, include_state_full=False)
        report = audit_skills(
            projects,
            data_dir,
            include_user_dirs=not bool(getattr(args, "no_user", False)),
        )
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        print(format_skills_audit(report))
        return 0

    cfg = load_config(data_dir)
    projects, _ = scan_projects(cfg, include_state_full=True)
    if action == "prune":
        res = sync_project_skills(
            projects,
            cfg,
            data_dir,
            prune=True,
            apply_prune=bool(args.apply),
            dry_run=not bool(args.apply),
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if not res["orphans"]:
            print("No orphan managed project skills found.")
            return 0
        if args.apply:
            print(f"Pruned {len(res['pruned'])} orphan project skill(s): {', '.join(res['pruned'])}")
            if res["backed_up"]:
                print(f"Backed up manual notes to: {', '.join(res['backed_up'])}")
        else:
            print(f"[dry-run] Would prune {len(res['orphans'])} orphan skill(s): {', '.join(res['orphans'])}")
            print("Re-run with `--apply` to delete them.")
        return 0

    # sync
    res = sync_project_skills(
        projects,
        cfg,
        data_dir,
        prune=bool(args.prune),
        apply_prune=bool(args.prune and args.apply),
        dry_run=bool(args.dry_run),
        only_repo=args.repo,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    prefix = "[dry-run] " if args.dry_run else ""
    print(
        f"{prefix}Synced {res['total_target']} project skills in {res['skills_dir']}: "
        f"created={len(res['created'])}, updated={len(res['updated'])}, unchanged={len(res['unchanged'])}"
    )
    if res["skipped_unmanaged"]:
        print(f"  WARN skipped unmanaged (kept untouched): {', '.join(res['skipped_unmanaged'])}")
    if res["orphans"]:
        if res["pruned"]:
            print(f"  pruned orphans: {', '.join(res['pruned'])}")
        else:
            print(f"  orphans detected ({len(res['orphans'])}): {', '.join(res['orphans'])} (use `--prune --apply` to remove)")
    return 0


def cmd_hosts(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    hosts_path = data_dir / "hosts.md"
    if not hosts_path.is_file():
        raise SystemExit(f"error: {hosts_path} not found. Run `homerepo init` first.")
    hosts = parse_hosts_md(data_dir)

    if args.json:
        print(
            json.dumps(
                {"source": str(hosts_path), "total": len(hosts), "hosts": hosts},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"Remote Hosts ({len(hosts)} entries from {hosts_path})")
    if not hosts:
        print("  No host tables found in local/hosts.md.")
        return 0

    for idx, h in enumerate(hosts, start=1):
        sec = f" [{h['section']}]" if h.get("section") else ""
        print(f"\n{idx}. {h['alias']}{sec}")
        if h.get("role"):
            print(f"   role:     {h['role']}")
        if h.get("channel"):
            print(f"   channel:  {h['channel']}")
        if h.get("services"):
            print(f"   services: {h['services']}")
        if h.get("guardrail"):
            print(f"   guardrail:{' '}{h['guardrail']}")
        if h.get("notes"):
            print(f"   notes:    {h['notes']}")
    return 0


def cmd_route(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    query = " ".join(args.query).strip()
    if not query:
        raise SystemExit("error: query must not be empty.")

    used_cache = False
    projects: list[dict] = []
    if args.kind in ("all", "project"):
        cached = None if args.live else load_index_cache(data_dir, cfg)
        if cached is not None:
            projects, _ = cached
            used_cache = True
        else:
            projects, _ = scan_projects(cfg, include_state_full=True)

    hosts = parse_hosts_md(data_dir) if args.kind in ("all", "host") else []
    system_docs = scan_system_docs(data_dir) if args.kind in ("all", "system") else []
    matches = route_all(projects, hosts, system_docs, query, top=args.top, kind=args.kind)

    if args.json:
        print(
            json.dumps(
                {
                    "query": query,
                    "kind": args.kind,
                    "cached": used_cache,
                    "total_scanned": len(projects),
                    "total_hosts": len(hosts),
                    "total_system": len(system_docs),
                    "matches": matches,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    cache_tag = " [cached]" if used_cache else ""
    print(
        f"Query: {query} (top {len(matches)} across "
        f"{len(projects)} projects, {len(hosts)} hosts, {len(system_docs)} system docs){cache_tag}"
    )
    if not matches:
        print("  No matching targets found.")
        return 0

    for idx, m in enumerate(matches, start=1):
        kind = m["kind"]
        meta_bits: list[str] = []
        if kind == "project":
            if m.get("tag"):
                meta_bits.append(f"project:{m['tag']}")
            if m.get("dirty"):
                meta_bits.append("dirty")
            if m.get("branch"):
                meta_bits.append(m["branch"])
            if m.get("last_date"):
                meta_bits.append(m["last_date"])
        elif kind == "host":
            meta_bits.append("host")
            if m.get("channel"):
                meta_bits.append(m["channel"])
        elif kind == "system":
            meta_bits.append("system")

        meta = f" ({' · '.join(meta_bits)})" if meta_bits else ""
        print(f"\n{idx}. {m['name']}  [score: {m['score']}]{meta}")
        print(f"   path:     {m['path']}")
        print(f"   summary:  {m['summary']}")
        if kind == "host" and m.get("aliases"):
            print(f"   aliases:  {', '.join(m['aliases'])}")
        ptrs = [f"{k.upper()}={v}" for k, v in m["pointers"].items() if v]
        print(f"   pointers: {' | '.join(ptrs) if ptrs else '(none)'}")
        if m["reasons"]:
            print(f"   matched:  {', '.join(m['reasons'])}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    # Fast path: inspect only the target repo directly (falls back to full scan only on miss)
    try:
        proj = resolve_target_repo(args.repo, cfg, projects=None, include_state_full=True)
    except SystemExit as exc:
        entry = lookup_manifest_entry(data_dir, args.repo, cfg=cfg)
        if entry is not None:
            raise SystemExit(
                f"error: repo '{entry['name']}' is in local/manifest.json "
                f"(remote: {entry.get('remote') or '—'}) but missing locally at {entry.get('path')}. "
                f"Run: homerepo ensure {entry['name']}"
            ) from exc
        raise
    repo_path = Path(proj["path"])

    last_commit = ""
    status_lines: list[str] = []
    if proj["is_git"]:
        last_commit = sh_git(["log", "-1", "--format=%cs %h %s"], repo_path)
        raw_status = sh_git(["status", "--short"], repo_path)
        status_lines = [ln for ln in raw_status.splitlines() if ln.strip()]

    state_content = proj.get("state_full") or ""
    if not state_content and proj["pointers"].get("state"):
        state_content = read_state_full(Path(proj["pointers"]["state"]))

    hosts = parse_hosts_md(data_dir)
    deployed_hosts = find_hosts_for_project(hosts, proj)

    state_lines = len(state_content.splitlines()) if state_content else int(proj.get("state_lines") or 0)

    payload = {
        "name": proj["name"],
        "tag": proj.get("tag", ""),
        "path": proj["path"],
        "summary": proj["summary"],
        "is_git": proj["is_git"],
        "branch": proj["branch"],
        "dirty": proj["dirty"],
        "has_remote": proj.get("has_remote", False),
        "ahead": proj.get("ahead", 0),
        "last_commit": last_commit,
        "status_short": status_lines,
        "pointers": proj["pointers"],
        "deployed_hosts": deployed_hosts,
        "state_lines": state_lines,
        "state_content": state_content,
        "open_asks": proj["open_asks"],
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    tag_label = f" [{proj['tag']}]" if proj.get("tag") else ""
    print(f"# {proj['name']}{tag_label}")
    print(f"Path:    {proj['path']}")
    print(f"Summary: {proj['summary']}")
    if proj["is_git"]:
        dirty_label = f"dirty ({len(status_lines)} changed)" if proj["dirty"] else "clean"
        git_bits = [f"branch={proj['branch'] or '—'}", dirty_label]
        if int(proj.get("ahead") or 0) > 0:
            git_bits.append(f"ahead {proj['ahead']}")
        elif not proj.get("has_remote"):
            git_bits.append("no remote")
        print(f"Git:     {' · '.join(git_bits)}")
        if last_commit:
            print(f"Commit:  {last_commit}")
        if status_lines:
            preview = status_lines[:10]
            print("Changes:")
            for ln in preview:
                print(f"  {ln}")
            if len(status_lines) > 10:
                print(f"  ... (+{len(status_lines) - 10} more)")
    else:
        print("Git:     (not a git repository)")

    if deployed_hosts:
        print("\n## Deployed Hosts")
        for dh in deployed_hosts:
            ch = f" · {dh['channel']}" if dh.get("channel") else ""
            print(f"- **{dh['alias']}**{ch}")
            if dh.get("services"):
                print(f"  services:  {dh['services']}")
            if dh.get("guardrail"):
                print(f"  guardrail: {dh['guardrail']}")

    ptrs = proj["pointers"]
    print("\n## Context Pointers")
    print(f"- AGENTS.md: {ptrs['agents'] or '(absent)'}")
    print(f"- CLAUDE.md: {ptrs['claude'] or '(absent)'}")
    print(f"- STATE:     {ptrs['state'] or '(absent)'}")
    print(f"- DECISIONS: {ptrs['decisions'] or '(absent)'}")
    print(f"- LESSONS:   {ptrs.get('lessons') or '(absent)'}")
    print(f"- ASKS:      {ptrs['asks'] or '(absent)'}")

    if state_content.strip():
        over_tag = f" ⚠ over {STATE_RECOMMENDED_MAX_LINES}" if state_lines > STATE_RECOMMENDED_MAX_LINES else ""
        print(f"\n## STATE ({state_lines}/{STATE_RECOMMENDED_MAX_LINES} lines{over_tag})")
        print(state_content.rstrip())
    else:
        print("\n## STATE")
        print("（暂无原地 STATE 文件）")

    asks = proj["open_asks"]
    print(f"\n## Open Asks ({len(asks)})")
    if asks:
        for a in asks:
            due = f"[due:{a['due']}] " if a.get("due") else ""
            created = f"{a['created']} " if a.get("created") else ""
            print(f"- ({a['id']}) {due}{created}{a['text']}")
            if a.get("details"):
                print(f"    {a['details']}")
    else:
        print("（无未关闭事项）")
    return 0


def _sync_asks_summary_after_write(data_dir: Path, cfg: dict, proj: dict, updated_repo_asks: list[dict]) -> None:
    """Keep local/asks.md and .index.json immediately consistent after `homerepo ask` without full git scan."""
    cached = load_index_cache(data_dir, cfg, max_age_seconds=365 * 86400)
    if cached is not None:
        projects, _ = cached
        open_asks: list[dict] = []
        for p in projects:
            if p["name"] == proj["name"]:
                p["open_asks"] = updated_repo_asks
                p["markers"] = [m for m in p.get("markers", []) if not m.startswith("ASKS:")]
                if updated_repo_asks:
                    p["markers"].append(f"ASKS:{len(updated_repo_asks)}")
            if p.get("open_asks"):
                open_asks.extend(p["open_asks"])
        open_asks.sort(key=lambda a: (0 if a["due"] else 1, a["due"] or "9999-99-99", a["project"].lower()))
        atomic_write_text(data_dir / "asks.md", render_asks_md(open_asks))
        save_index_cache(data_dir, cfg, projects, open_asks)
    elif (data_dir / "asks.md").is_file():
        # No cache yet, but asks.md exists -> refresh asks cleanly
        projects, open_asks = scan_projects(cfg, include_state_full=True)
        atomic_write_text(data_dir / "asks.md", render_asks_md(open_asks))
        save_index_cache(data_dir, cfg, projects, open_asks)


def cmd_ask(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    proj = resolve_target_repo(args.repo, cfg, projects=None, include_state_full=False)
    repo_path = Path(proj["path"])

    if args.file:
        custom = Path(args.file).expanduser()
        target = custom if custom.is_absolute() else (repo_path / custom)
    else:
        existing = find_first(repo_path, ASKS_CANDIDATES)
        target = existing if existing else (repo_path / ".homerepo" / "ASKS.md")

    action = args.action
    rest = args.rest

    if action == "open":
        due_part = ""
        if args.due:
            try:
                datetime.date.fromisoformat(args.due)
            except ValueError as exc:
                raise SystemExit(f"error: invalid --due date '{args.due}', expected YYYY-MM-DD.") from exc
            due_part = f"due:{args.due} "

        body = sanitize_single_line(" ".join(rest))
        if not body:
            raise SystemExit("error: open ask requires non-empty text.")

        existing_ids = parse_all_ask_ids(target)
        if args.id:
            if not ASK_ID_RE.match(args.id):
                raise SystemExit(f"error: invalid --id '{args.id}' (must match [A-Za-z0-9_-]{{2,40}}).")
            ask_id = args.id
        else:
            ask_id = generate_ask_id(existing_ids)

        new_line = f"- open {due_part}{ask_id} {body}"
        if target.is_file():
            existing_text = target.read_text(encoding="utf-8", errors="replace")
        else:
            tpl = TEMPLATES_DIR / "project-asks.md"
            existing_text = tpl.read_text(encoding="utf-8") if tpl.is_file() else "# ASKS\n"

        if existing_text and not existing_text.endswith("\n"):
            existing_text += "\n"
        atomic_write_text(target, existing_text + new_line + "\n")

        if not args.file:
            updated_asks = parse_open_asks(target, proj["name"], repo_path)
            _sync_asks_summary_after_write(data_dir, cfg, proj, updated_asks)

        if args.json:
            print(
                json.dumps(
                    {
                        "action": action,
                        "repo": proj["name"],
                        "id": ask_id,
                        "due": args.due or "",
                        "file": str(target),
                        "line": new_line,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"[{action}] {proj['name']} ({ask_id}) -> {target}")
            print(f"  {new_line}")
        return 0

    # done | dropped
    ask_id = rest[0].strip()
    if not ASK_ID_RE.match(ask_id):
        raise SystemExit(f"error: invalid ask id '{ask_id}'.")
    if not target.is_file():
        raise SystemExit(f"error: ASKS file not found: {target}")

    open_items = parse_open_asks(target, proj["name"], repo_path)
    open_ids = {item["id"] for item in open_items}
    if ask_id not in open_ids:
        raise SystemExit(f"error: ask '{ask_id}' is not currently open in {target}")

    note = " ".join(rest[1:]).strip()
    if note:
        new_line = f'- {action} {ask_id} "{escape_note(note)}"'
    else:
        new_line = f"- {action} {ask_id}"

    existing_text = target.read_text(encoding="utf-8", errors="replace")
    if existing_text and not existing_text.endswith("\n"):
        existing_text += "\n"
    atomic_write_text(target, existing_text + new_line + "\n")

    if not args.file:
        updated_asks = parse_open_asks(target, proj["name"], repo_path)
        _sync_asks_summary_after_write(data_dir, cfg, proj, updated_asks)

    if args.json:
        print(
            json.dumps(
                {
                    "action": action,
                    "repo": proj["name"],
                    "id": ask_id,
                    "file": str(target),
                    "line": new_line,
                },
                ensure_ascii=False,
            )
        )
    else:
        print(f"[{action}] {proj['name']} ({ask_id}) -> {target}")
        print(f"  {new_line}")
    return 0


def cmd_state(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    proj = resolve_target_repo(args.repo, cfg, projects=None, include_state_full=True)
    repo_path = Path(proj["path"])
    existing = find_first(repo_path, STATE_CANDIDATES)
    created = False

    if args.init:
        if existing is None:
            target = repo_path / ".homerepo" / "STATE.md"
            tpl_path = TEMPLATES_DIR / "project-state.md"
            tpl = tpl_path.read_text(encoding="utf-8") if tpl_path.is_file() else "# STATE\n"
            header = f"# STATE · {proj['name']}"
            if tpl.startswith("# STATE\n"):
                content = header + tpl[len("# STATE") :]
            else:
                content = f"{header}\n\n{tpl}"
            atomic_write_text(target, content)
            existing = target
            created = True

    if existing is None:
        if args.json:
            print(
                json.dumps(
                    {
                        "repo": proj["name"],
                        "exists": False,
                        "path": str(repo_path / ".homerepo" / "STATE.md"),
                        "lines": 0,
                        "over_limit": False,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"{proj['name']}: no STATE file found. Run `homerepo state {proj['name']} --init` to create one.")
        return 1 if args.check else 0

    text = existing.read_text(encoding="utf-8", errors="replace")
    line_count = len(text.splitlines())
    max_lines = args.max_lines
    over_limit = line_count > max_lines

    if args.json:
        print(
            json.dumps(
                {
                    "repo": proj["name"],
                    "exists": True,
                    "created": created,
                    "path": str(existing),
                    "lines": line_count,
                    "max_lines": max_lines,
                    "over_limit": over_limit,
                },
                ensure_ascii=False,
            )
        )
    else:
        status = "CREATED" if created else ("WARN: over limit" if over_limit else "OK")
        print(f"[{status}] {proj['name']} -> {existing} ({line_count}/{max_lines} lines)")
        if not args.check and not created:
            print()
            print(text.rstrip())

    if args.check and over_limit:
        return 1
    return 0


def cmd_tidy(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    used_cache = False
    cached = None if args.live else load_index_cache(data_dir, cfg)
    if cached is not None:
        projects, open_asks = cached
        used_cache = True
    else:
        projects, open_asks = scan_projects(cfg, include_state_full=False)

    include_user_skills = data_dir.resolve() == DEFAULT_DATA_DIR.resolve()
    skill_audit = audit_skills(projects, data_dir, include_user_dirs=include_user_skills)

    report = build_tidy_report(
        projects,
        open_asks,
        cfg,
        stale_days=args.stale_days,
        ask_stale_days=args.ask_days,
        cold_days=args.cold_days,
        max_state_lines=args.max_lines,
        duplicate_skills=skill_audit["duplicate"],
    )
    report["cached"] = used_cache

    sys_report = None
    if getattr(args, "system", False):
        sys_report = build_status_report(
            data_dir=data_dir,
            cfg=cfg,
            tidy_report=report,
            live=args.live,
        )
        report["system"] = sys_report

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print(format_tidy_report(report, cached=used_cache))
    if sys_report is not None:
        print()
        print(format_status_report(sys_report, include_tidy=False))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir) if (data_dir / "homerepo.json").is_file() else None
    report = build_status_report(data_dir=data_dir, cfg=cfg, live=args.live)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(format_status_report(report))
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    return run_setup(
        dry_run=args.dry_run,
        install_hooks=args.hooks,
        alias_hr=getattr(args, "alias_hr", False),
        json_output=args.json,
    )


def cmd_ensure(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    res = ensure_repos(
        data_dir,
        targets=args.repos or None,
        active_only=bool(args.active),
        all_repos=bool(args.all),
        dry_run=bool(args.dry_run),
    )

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if (res.get("failed") or res.get("not_found")) else 0

    if res["mode"] == "status":
        print(
            f"Manifest ({res['manifest_path']}): "
            f"{res['total']} repo(s) — {res['present']} present, {res['missing']} missing locally"
        )
        missing_items = [r for r in res["results"] if r["status"] == "missing"]
        if missing_items:
            print("\nMissing locally (run `homerepo ensure <name>` or `homerepo ensure --active`):")
            for item in missing_items:
                tier_tag = f" [{item['tier']}]" if item.get("tier") else ""
                print(f"  - {item['name']}{tier_tag} -> {item['portable_path']}  ({item['remote']})")
        elif res["total"] == 0:
            print("  (empty — run `homerepo refresh` to populate local/manifest.json)")
        else:
            print("  All manifest repositories are present on disk.")
        return 0

    prefix = "[dry-run] " if args.dry_run else ""
    for item in res["results"]:
        st = item["status"].upper()
        detail = item.get("error") or item.get("remote") or ""
        print(f"  {prefix}[{st}] {item['name']} -> {item['portable_path']} ({detail})")
    for nf in res["not_found"]:
        print(f"  [NOT_FOUND] '{nf}' is not in local/manifest.json (run `homerepo refresh` or check spelling)")

    print(
        f"{prefix}Ensure summary: present={res['present']}, cloned={res['cloned']}, "
        f"would_clone={res['would_clone']}, failed={res['failed']}, not_found={len(res['not_found'])}"
    )
    return 1 if (res["failed"] or res["not_found"]) else 0


def cmd_wt(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.dir)
    cfg = load_config(data_dir)
    wt_root = resolve_worktrees_root(cfg)
    action = args.wt_action

    if action == "list":
        if args.repo:
            proj = resolve_target_repo(args.repo, cfg, projects=None, include_state_full=False)
            repos = [proj]
        else:
            cached = load_index_cache(data_dir, cfg)
            if cached is not None:
                repos, _ = cached
            else:
                repos, _ = scan_projects(cfg, include_state_full=False)
        items = list_secondary_worktrees(repos)
        if args.json:
            print(json.dumps({"worktrees_root": str(wt_root), "total": len(items), "worktrees": items}, ensure_ascii=False, indent=2))
            return 0
        if not items:
            print(f"No secondary git worktrees found (root: {wt_root}).")
            return 0
        print(f"Active Secondary Worktrees ({len(items)}):")
        for it in items:
            flags: list[str] = []
            if it["dirty"]:
                flags.append(f"dirty:{it['dirty_count']}")
            if not it["exists"]:
                flags.append("missing")
            if it["prunable"]:
                flags.append("prunable")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            print(f"  - {it['repo']} ({it['branch']} @ {it['head']}){flag_str} -> {it['path']}")
        return 0

    if action == "add":
        if not args.repo or not args.task:
            raise SystemExit("error: `homerepo wt add <repo> <task>` requires both <repo> and <task>.")
        proj = resolve_target_repo(args.repo, cfg, projects=None, include_state_full=False)
        res = add_worktree(
            proj,
            args.task,
            worktrees_root=wt_root,
            base=args.base,
            branch=args.branch,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        print(f"[{res['status'].upper()}] {res['repo']} ({res['branch']}) -> {res['path']}")
        print(f"  cleanup: homerepo wt remove {res['repo']} {res['task']}")
        return 0

    # remove
    if not args.repo or not args.task:
        raise SystemExit("error: `homerepo wt remove <repo> <task|branch|path>` requires both <repo> and <target>.")
    proj = resolve_target_repo(args.repo, cfg, projects=None, include_state_full=False)
    res = remove_worktree(
        proj,
        args.task,
        worktrees_root=wt_root,
        force=bool(args.force),
        delete_branch=bool(args.delete_branch),
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    br_sfx = " (branch deleted)" if res["branch_deleted"] else ""
    print(f"[REMOVED] {res['repo']} ({res['branch']}){br_sfx} <- {res['path']}")
    return 0


def cmd_bootstrap_prompt(args: argparse.Namespace) -> int:
    lang = getattr(args, "lang", "en") or "en"
    filename = "BOOTSTRAP_PROMPT.zh-CN.md" if lang == "zh" else "BOOTSTRAP_PROMPT.md"
    prompt_path = TEMPLATES_DIR / filename
    if not prompt_path.is_file():
        raise SystemExit(f"error: bootstrap prompt template missing at {prompt_path}")
    print(prompt_path.read_text(encoding="utf-8").rstrip())
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    return run_doctor(
        args.dir,
        check_drift=args.drift,
        strict=args.strict,
        public_only=args.public_only,
        secrets_only=args.secrets_only,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="homerepo", description="HomeRepo personal AI control plane CLI")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize private local/ data directory (with hosts.md & system/)")
    p_init.add_argument("dir", nargs="?", help="Data directory (default: <repo>/local)")
    p_init.set_defaults(func=cmd_init)

    p_setup = sub.add_parser(
        "setup",
        help="Idempotently link CLI & agent skills, ensure global .homerepo/ ignore, and optionally install git hooks",
    )
    p_setup.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files or symlinks")
    p_setup.add_argument("--hooks", action="store_true", help="Install pre-commit secret-guard hook")
    p_setup.add_argument("--alias-hr", action="store_true", help="Also symlink ~/.local/bin/hr as a short alias")
    p_setup.add_argument("--json", action="store_true", help="Output JSON")
    p_setup.set_defaults(func=cmd_setup)

    p_ref = sub.add_parser("refresh", help="Refresh projects.md, asks.md, manifest.json, .index.json, and workspace project skills")
    p_ref.add_argument("dir", nargs="?", help="Data directory (default: <repo>/local)")
    p_ref.add_argument("--no-skills", action="store_true", help="Skip syncing .agents/skills/p-* project skills")
    p_ref.add_argument("--no-manifest", action="store_true", help="Skip syncing declarative local/manifest.json")
    p_ref.add_argument("--prune", action="store_true", help="Also delete orphan managed project skills for removed repos")
    p_ref.add_argument("--prune-manifest", action="store_true", help="Remove missing local repos from local/manifest.json")
    p_ref.set_defaults(func=cmd_refresh)

    p_ensure = sub.add_parser(
        "ensure",
        help="Inspect declarative local/manifest.json or clone missing repositories on demand",
    )
    p_ensure.add_argument("repos", nargs="*", help="Repo name(s) or alias(es) to ensure locally")
    p_ensure.add_argument("--active", action="store_true", help="Ensure all active-tier manifest repos exist locally")
    p_ensure.add_argument("--all", action="store_true", help="Ensure every manifest repo exists locally")
    p_ensure.add_argument("--dry-run", action="store_true", help="Preview git clone operations without executing")
    p_ensure.add_argument("--json", action="store_true", help="Output JSON")
    p_ensure.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_ensure.set_defaults(func=cmd_ensure)

    p_skills = sub.add_parser(
        "skills",
        help="Sync, list, prune workspace project skills (.agents/skills/p-*) or audit cross-repo skill duplicates",
    )
    p_skills.add_argument(
        "skills_action",
        choices=("sync", "list", "prune", "audit"),
        help="Skill management action",
    )
    p_skills.add_argument("--repo", default=None, help="Only sync a single repo name or p-<slug>")
    p_skills.add_argument("--dry-run", action="store_true", help="Preview sync without modifying files")
    p_skills.add_argument("--prune", action="store_true", help="Include orphan detection/pruning during sync")
    p_skills.add_argument("--apply", action="store_true", help="Actually delete orphan managed skills")
    p_skills.add_argument("--no-user", action="store_true", help="Exclude user-level ~/.agents|~/.claude skill dirs during audit")
    p_skills.add_argument("--live", action="store_true", help="Bypass .index.json cache when auditing skills")
    p_skills.add_argument("--json", action="store_true", help="Output JSON")
    p_skills.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_skills.set_defaults(func=cmd_skills)

    p_wt = sub.add_parser(
        "wt",
        help="Manage isolated git worktrees for parallel multi-agent editing on the same repo",
    )
    wt_sub = p_wt.add_subparsers(dest="wt_action", required=True)

    p_wt_add = wt_sub.add_parser("add", help="Create or reuse an isolated git worktree for a task")
    p_wt_add.add_argument("repo", help="Repository name, alias, or directory path")
    p_wt_add.add_argument("task", help="Task slug (e.g. fix-auth)")
    p_wt_add.add_argument("--base", default=None, help="Base git ref for `wt add` (default: HEAD)")
    p_wt_add.add_argument("--branch", default=None, help="Explicit branch name for `wt add` (default: wt/<task>)")
    p_wt_add.add_argument("--json", action="store_true", help="Output JSON")
    p_wt_add.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_wt_add.set_defaults(func=cmd_wt)

    p_wt_list = wt_sub.add_parser("list", help="List active secondary git worktrees")
    p_wt_list.add_argument("repo", nargs="?", default=None, help="Optional repository name, alias, or path")
    p_wt_list.add_argument("--json", action="store_true", help="Output JSON")
    p_wt_list.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_wt_list.set_defaults(func=cmd_wt)

    p_wt_rm = wt_sub.add_parser("remove", help="Safely remove an isolated git worktree and prune")
    p_wt_rm.add_argument("repo", help="Repository name, alias, or directory path")
    p_wt_rm.add_argument("task", help="Task slug, branch name, or worktree path")
    p_wt_rm.add_argument("--force", action="store_true", help="Force removal even if worktree has uncommitted changes")
    p_wt_rm.add_argument("--delete-branch", action="store_true", help="Also delete the worktree branch on removal")
    p_wt_rm.add_argument("--json", action="store_true", help="Output JSON")
    p_wt_rm.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_wt_rm.set_defaults(func=cmd_wt)

    p_bp = sub.add_parser(
        "bootstrap-prompt",
        help="Print the interactive round-by-round Meta Workspace bootstrap prompt (pipe to pbcopy)",
    )
    p_bp.add_argument(
        "--lang",
        choices=("en", "zh"),
        default="en",
        help="Prompt language: en (default) or zh",
    )
    p_bp.set_defaults(func=cmd_bootstrap_prompt)

    p_hosts = sub.add_parser("hosts", help="List remote SSH hosts & deployed projects from local/hosts.md")
    p_hosts.add_argument("--json", action="store_true", help="Output JSON")
    p_hosts.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_hosts.set_defaults(func=cmd_hosts)

    p_route = sub.add_parser("route", help="Route a query across local repos, remote hosts, and system ops (zero LLM)")
    p_route.add_argument("query", nargs="+", help="Search keywords or intent description")
    p_route.add_argument("--top", "-n", type=int, default=3, help="Max candidates to return (default: 3)")
    p_route.add_argument(
        "--kind",
        "-k",
        choices=("all", "project", "host", "system"),
        default="all",
        help="Filter target kind (default: all)",
    )
    p_route.add_argument("--live", action="store_true", help="Bypass .index.json cache and scan live repos")
    p_route.add_argument("--json", action="store_true", help="Output JSON")
    p_route.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_route.set_defaults(func=cmd_route)

    p_show = sub.add_parser("show", help="Print handoff briefing for a target repo (with linked deploy hosts)")
    p_show.add_argument("repo", help="Repository name, alias, or directory path")
    p_show.add_argument("--json", action="store_true", help="Output JSON")
    p_show.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_show.set_defaults(func=cmd_show)

    p_ask = sub.add_parser("ask", help="Append open/done/dropped entry to a repo's ASKS.md atomically")
    p_ask.add_argument("repo", help="Repository name, alias, or directory path")
    p_ask.add_argument("action", choices=("open", "done", "dropped"), help="Append-only ask action")
    p_ask.add_argument("rest", nargs="+", help="Text for 'open', or '<id> [note...]' for 'done'/'dropped'")
    p_ask.add_argument("--due", default=None, help="Optional due date YYYY-MM-DD (for 'open')")
    p_ask.add_argument("--id", default=None, help="Optional explicit ask ID (for 'open')")
    p_ask.add_argument("--file", default=None, help="Override target ASKS.md path (relative to repo or absolute)")
    p_ask.add_argument("--json", action="store_true", help="Output JSON")
    p_ask.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_ask.set_defaults(func=cmd_ask)

    p_state = sub.add_parser("state", help="Inspect, lazy-init, or check line budget of a repo's STATE.md")
    p_state.add_argument("repo", help="Repository name, alias, or directory path")
    p_state.add_argument("--init", action="store_true", help="Create .homerepo/STATE.md from template if absent")
    p_state.add_argument("--check", action="store_true", help="Exit non-zero if STATE.md is missing or exceeds max lines")
    p_state.add_argument(
        "--max-lines",
        type=int,
        default=STATE_RECOMMENDED_MAX_LINES,
        help=f"Recommended max line count for STATE.md (default: {STATE_RECOMMENDED_MAX_LINES})",
    )
    p_state.add_argument("--json", action="store_true", help="Output JSON")
    p_state.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_state.set_defaults(func=cmd_state)

    p_tidy = sub.add_parser(
        "tidy",
        help="Read-only whole-machine tidying radar (stale dirty repos, unpushed, orphan repos, stale asks, STATE hygiene)",
    )
    p_tidy.add_argument("dir", nargs="?", help="Data directory (default: <repo>/local)")
    p_tidy.add_argument(
        "--stale-days",
        type=int,
        default=DEFAULT_STALE_DIRTY_DAYS,
        help=f"Flag dirty repos idle for >= N days (default: {DEFAULT_STALE_DIRTY_DAYS})",
    )
    p_tidy.add_argument(
        "--ask-days",
        type=int,
        default=DEFAULT_STALE_ASK_DAYS,
        help=f"Flag open asks aged >= N days (default: {DEFAULT_STALE_ASK_DAYS})",
    )
    p_tidy.add_argument(
        "--cold-days",
        type=int,
        default=DEFAULT_COLD_DAYS,
        help=f"List clean idle repos >= N days as cold (default: {DEFAULT_COLD_DAYS})",
    )
    p_tidy.add_argument(
        "--max-lines",
        type=int,
        default=STATE_RECOMMENDED_MAX_LINES,
        help=f"Recommended max line count for STATE.md (default: {STATE_RECOMMENDED_MAX_LINES})",
    )
    p_tidy.add_argument("--live", action="store_true", help="Bypass .index.json cache and scan live repos")
    p_tidy.add_argument("--system", action="store_true", help="Append read-only whole-machine system status report")
    p_tidy.add_argument("--json", action="store_true", help="Output JSON")
    p_tidy.set_defaults(func=cmd_tidy)

    p_status = sub.add_parser(
        "status",
        help="Read-only, zero-LLM whole-machine cockpit status (disk, LaunchAgents, ~/.ssh, homerepo, home radar, repos)",
    )
    p_status.add_argument("--dir", "-d", default=None, help="Data directory (default: <repo>/local)")
    p_status.add_argument("--live", action="store_true", help="Bypass .index.json cache and scan live repos")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.set_defaults(func=cmd_status)

    p_doc = sub.add_parser("doctor", help="Check repo secret hygiene, global gitignore, drift & backup status")
    p_doc.add_argument("dir", nargs="?", help="Data directory (default: <repo>/local)")
    p_doc.add_argument("--drift", action="store_true", help="Include SSH config, LaunchAgents & skill link drift checks")
    p_doc.add_argument("--strict", action="store_true", help="Treat drift/staleness warnings as non-zero failures")
    p_doc.add_argument(
        "--secrets-only",
        action="store_true",
        help="Only check tracked/staged files for secrets, key files & cache (fast mode for pre-commit hooks)",
    )
    p_doc.add_argument(
        "--public-only",
        action="store_true",
        help="Strict public-export audit (requires local/ untracked & zero personal home paths)",
    )
    p_doc.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)
