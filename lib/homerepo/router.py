"""Zero-LLM unified routing and scoring across local projects, remote hosts, and system ops docs."""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from .config import TAG_SYNONYMS
from .utils import ASCII_WORD_RE, clean_markdown_line, extract_query_terms, first_meaningful_line

# Cap cumulative low-signal body/content CJK bigram bonuses so long prose cannot drown out title/name matches.
_MAX_BODY_BIGRAM_PROJECT = 18.0
_MAX_BODY_BIGRAM_HOST = 16.0
_MAX_BODY_BIGRAM_SYSTEM = 15.0


def scan_system_docs(data_dir: Path) -> list[dict]:
    """Scan local/system/*.md for whole-computer ops routing."""
    sys_dir = data_dir / "system"
    if not sys_dir.is_dir():
        return []
    docs: list[dict] = []
    for path in sorted(sys_dir.glob("*.md"), key=lambda p: p.name.lower()):
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")[:12000]
        except OSError:
            continue
        title = path.stem
        headings: list[str] = []
        for ln in raw.splitlines():
            s = ln.strip()
            if s.startswith("# ") and title == path.stem:
                title = clean_markdown_line(s[2:])
            elif s.startswith("##"):
                hd = clean_markdown_line(re.sub(r"^#+\s*", "", s))
                if hd:
                    headings.append(hd)
        summary = first_meaningful_line(path) or title
        rel_name = f"system/{path.name}"
        docs.append(
            {
                "name": rel_name,
                "stem": path.stem,
                "title": title,
                "headings": headings,
                "summary": summary,
                "content": raw,
                "path": str(path),
                "is_index": path.name.lower() == "readme.md",
            }
        )
    return docs


def score_project(project: dict, query: str) -> tuple[float, list[str]]:
    q_low = query.strip().lower()
    if not q_low:
        return 0.0, []

    q_compact = re.sub(r"[-_\s]+", "", q_low)
    name_low = project["name"].lower()
    name_norm = re.sub(r"[-_\s]+", "", name_low)
    name_parts = set(ASCII_WORD_RE.findall(name_low))
    aliases_low = [a.lower() for a in project.get("aliases") or []]
    tag_low = (project.get("tag") or "").lower()
    tag_terms = set(TAG_SYNONYMS.get(tag_low, ()))
    if tag_low:
        tag_terms.add(tag_low)
    summary_low = (project.get("summary") or "").lower()
    state_low = (project.get("state_full") or project.get("state") or "").lower()

    score = 0.0
    reasons: list[str] = []

    # 1. Exact & full-query matches
    if q_low == name_low or (q_compact and q_compact == name_norm):
        score += 120.0
        reasons.append("exact:name")
    elif q_low in aliases_low or (q_compact and any(q_compact == re.sub(r"[-_\s]+", "", a) for a in aliases_low)):
        score += 110.0
        reasons.append("exact:alias")
    else:
        if len(q_low) >= 2:
            if q_low in name_low or (len(q_compact) >= 2 and q_compact in name_norm):
                score += 65.0
                reasons.append("substr:name")
            if any(q_low in a for a in aliases_low):
                score += 60.0
                reasons.append("substr:alias")
            if tag_low and (q_low == tag_low or q_low in tag_terms):
                score += 36.0
                reasons.append(f"tag:{tag_low}")
            if q_low in summary_low:
                score += 40.0
                reasons.append("substr:summary")
            if q_low in state_low:
                score += 24.0
                reasons.append("substr:state")

    # 2. Token & CJK bigram scoring
    ascii_tokens, cjk_runs, cjk_bigrams = extract_query_terms(q_low)
    groups_hit = 0
    body_bigram_bonus = 0.0

    for tok in ascii_tokens:
        hit = False
        if tok in name_parts:
            score += 32.0
            reasons.append(f"name:{tok}")
            hit = True
        elif len(tok) >= 2 and tok in name_low:
            score += 22.0
            reasons.append(f"name:{tok}")
            hit = True
        if any(tok in a for a in aliases_low):
            score += 26.0
            reasons.append(f"alias:{tok}")
            hit = True
        if tag_low and (tok == tag_low or tok in tag_terms):
            score += 18.0
            reasons.append(f"tag:{tag_low}")
            hit = True
        if tok in summary_low:
            score += 18.0 if len(tok) >= 2 else 6.0
            reasons.append(f"summary:{tok}")
            hit = True
        if tok in state_low:
            score += 10.0 if len(tok) >= 2 else 3.0
            reasons.append(f"state:{tok}")
            hit = True
        if hit:
            groups_hit += 1

    for run in cjk_runs:
        run_hit = False
        if run in name_low:
            score += 34.0
            reasons.append(f"name:{run}")
            run_hit = True
        if any(run in a for a in aliases_low):
            score += 30.0
            reasons.append(f"alias:{run}")
            run_hit = True
        if tag_low and any(run in t or t in run for t in tag_terms if len(t) >= 2):
            score += 22.0
            reasons.append(f"tag:{tag_low}")
            run_hit = True
        if run in summary_low:
            score += 24.0 if len(run) >= 2 else 6.0
            reasons.append(f"summary:{run}")
            run_hit = True
        if run in state_low:
            score += 14.0 if len(run) >= 2 else 3.0
            reasons.append(f"state:{run}")
            run_hit = True

        bg_hits_for_run = False
        if len(run) >= 3:
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in cjk_bigrams:
                    continue
                if bg in name_low:
                    score += 14.0
                    reasons.append(f"name:{bg}")
                    bg_hits_for_run = True
                if any(bg in a for a in aliases_low):
                    score += 14.0
                    reasons.append(f"alias:{bg}")
                    bg_hits_for_run = True
                if bg in summary_low:
                    score += 10.0
                    reasons.append(f"summary:{bg}")
                    bg_hits_for_run = True
                if bg in state_low:
                    body_bigram_bonus += 6.0
                    reasons.append(f"state:{bg}")
                    bg_hits_for_run = True
        if run_hit or bg_hits_for_run:
            groups_hit += 1

    score += min(body_bigram_bonus, _MAX_BODY_BIGRAM_PROJECT)

    if groups_hit >= 2:
        score += 12.0 * (groups_hit - 1)
    total_groups = len(ascii_tokens) + len(cjk_runs)
    if total_groups >= 2 and groups_hit == total_groups:
        score += 20.0
        reasons.append("all_terms")

    # 3. Fuzzy match against repo name & aliases (handles typos)
    if len(q_compact) >= 3:
        best_ratio = difflib.SequenceMatcher(None, q_compact, name_norm).ratio()
        for a in aliases_low:
            a_norm = re.sub(r"[-_\s]+", "", a)
            if a_norm:
                best_ratio = max(best_ratio, difflib.SequenceMatcher(None, q_compact, a_norm).ratio())
        if best_ratio >= 0.6:
            score += round(best_ratio * 35.0, 1)
            reasons.append(f"fuzzy:{best_ratio:.2f}")

    # 4. Small tie-breaker for active repos (never promotes 0-score matches)
    if score > 0:
        if project.get("state"):
            score += 2.0
        if project.get("dirty"):
            score += 1.0

    dedup_reasons = list(dict.fromkeys(reasons))[:8]
    return round(score, 2), dedup_reasons


def score_host(host: dict, query: str) -> tuple[float, list[str]]:
    q_low = query.strip().lower()
    if not q_low:
        return 0.0, []

    q_compact = re.sub(r"[-_\s]+", "", q_low)
    aliases_low = [a.lower() for a in host.get("aliases") or [host.get("alias", "")]]
    aliases_norm = [re.sub(r"[-_\s]+", "", a) for a in aliases_low]
    alias_parts: set[str] = set()
    for a in aliases_low:
        alias_parts.update(ASCII_WORD_RE.findall(a))

    role_low = (host.get("role") or "").lower()
    channel_low = (host.get("channel") or "").lower()
    services_low = (host.get("services") or "").lower()
    notes_low = (host.get("notes") or "").lower()
    details_low = (host.get("details") or "").lower()
    section_low = (host.get("section") or "").lower()
    body_low = f"{services_low} {channel_low} {notes_low} {section_low} {details_low}"

    # Smooth length damping for multi-tenant hub hosts instead of a brittle hard cutoff
    role_len_factor = 1.0 if len(role_low) <= 45 else max(0.55, 45.0 / len(role_low))

    score = 0.0
    reasons: list[str] = []

    if q_low in aliases_low or (q_compact and q_compact in aliases_norm):
        score += 115.0
        reasons.append("exact:host")
    else:
        if len(q_low) >= 2:
            if any(q_low in a for a in aliases_low) or (
                len(q_compact) >= 3 and any(q_compact in an for an in aliases_norm)
            ):
                score += 72.0
                reasons.append("substr:host")
            if q_low in role_low or (len(q_compact) >= 3 and q_compact in re.sub(r"[-_\s]+", "", role_low)):
                score += round(38.0 * role_len_factor, 1)
                reasons.append("substr:role")
            if q_low in body_low:
                score += 20.0
                reasons.append("substr:details")

    ascii_tokens, cjk_runs, cjk_bigrams = extract_query_terms(q_low)
    groups_hit = 0
    body_bigram_bonus = 0.0

    for tok in ascii_tokens:
        hit = False
        if tok in alias_parts:
            score += 34.0
            reasons.append(f"host:{tok}")
            hit = True
        elif len(tok) >= 2 and any(tok in a for a in aliases_low):
            score += 22.0
            reasons.append(f"host:{tok}")
            hit = True
        if tok in role_low:
            score += (round(18.0 * role_len_factor, 1) if len(tok) >= 2 else 4.0)
            reasons.append(f"role:{tok}")
            hit = True
        if tok in body_low:
            score += 8.0 if len(tok) >= 2 else 2.0
            reasons.append(f"details:{tok}")
            hit = True
        if hit:
            groups_hit += 1

    for run in cjk_runs:
        run_hit = False
        if run in role_low:
            score += (round(24.0 * role_len_factor, 1) if len(run) >= 2 else 4.0)
            reasons.append(f"role:{run}")
            run_hit = True
        if run in body_low:
            score += 10.0 if len(run) >= 2 else 2.0
            reasons.append(f"details:{run}")
            run_hit = True

        bg_hits = False
        if len(run) >= 3:
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in cjk_bigrams:
                    continue
                if bg in role_low:
                    score += round(10.0 * role_len_factor, 1)
                    reasons.append(f"role:{bg}")
                    bg_hits = True
                if bg in body_low:
                    body_bigram_bonus += 4.0
                    reasons.append(f"details:{bg}")
                    bg_hits = True
        if run_hit or bg_hits:
            groups_hit += 1

    score += min(body_bigram_bonus, _MAX_BODY_BIGRAM_HOST)

    if groups_hit >= 2:
        score += 10.0 * (groups_hit - 1)

    if len(q_compact) >= 3:
        best_ratio = 0.0
        for an in aliases_norm:
            if an:
                best_ratio = max(best_ratio, difflib.SequenceMatcher(None, q_compact, an).ratio())
        if best_ratio >= 0.65:
            score += round(best_ratio * 34.0, 1)
            reasons.append(f"fuzzy:{best_ratio:.2f}")

    dedup_reasons = list(dict.fromkeys(reasons))[:8]
    return round(score, 2), dedup_reasons


def score_system_doc(doc: dict, query: str) -> tuple[float, list[str]]:
    q_low = query.strip().lower()
    if not q_low:
        return 0.0, []

    q_compact = re.sub(r"[-_\s]+", "", q_low)
    stem_low = doc["stem"].lower()
    title_low = doc["title"].lower()
    headings_low = " ".join(doc.get("headings") or []).lower()
    summary_low = (doc.get("summary") or "").lower()
    content_low = (doc.get("content") or "").lower()

    score = 0.0
    reasons: list[str] = []

    if q_low == stem_low or q_low == doc["name"].lower():
        score += 100.0
        reasons.append("exact:system")
    else:
        if len(q_low) >= 2:
            if q_low in title_low or q_low in stem_low:
                score += 58.0
                reasons.append("title:system")
            if q_low in headings_low:
                score += 46.0
                reasons.append("heading:system")
            if q_low in summary_low:
                score += 24.0
                reasons.append("summary:system")
            if q_low in content_low:
                score += 18.0
                reasons.append("content:system")

    ascii_tokens, cjk_runs, cjk_bigrams = extract_query_terms(q_low)
    groups_hit = 0
    body_bigram_bonus = 0.0

    for tok in ascii_tokens:
        hit = False
        if len(tok) >= 2 and (tok in stem_low or tok in title_low):
            score += 24.0
            reasons.append(f"title:{tok}")
            hit = True
        if len(tok) >= 2 and tok in headings_low:
            score += 18.0
            reasons.append(f"heading:{tok}")
            hit = True
        if len(tok) >= 2 and tok in content_low:
            score += 10.0
            reasons.append(f"content:{tok}")
            hit = True
        if hit:
            groups_hit += 1

    for run in cjk_runs:
        run_hit = False
        if run in title_low:
            score += 28.0 if len(run) >= 2 else 6.0
            reasons.append(f"title:{run}")
            run_hit = True
        if run in headings_low:
            score += 22.0 if len(run) >= 2 else 4.0
            reasons.append(f"heading:{run}")
            run_hit = True
        if run in content_low:
            score += 12.0 if len(run) >= 2 else 2.0
            reasons.append(f"content:{run}")
            run_hit = True

        bg_hits = False
        if len(run) >= 3:
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in cjk_bigrams:
                    continue
                if bg in title_low:
                    score += 12.0
                    reasons.append(f"title:{bg}")
                    bg_hits = True
                if bg in headings_low:
                    score += 10.0
                    reasons.append(f"heading:{bg}")
                    bg_hits = True
                if bg in content_low:
                    body_bigram_bonus += 5.0
                    reasons.append(f"content:{bg}")
                    bg_hits = True
        if run_hit or bg_hits:
            groups_hit += 1

    score += min(body_bigram_bonus, _MAX_BODY_BIGRAM_SYSTEM)

    if groups_hit >= 2:
        score += 10.0 * (groups_hit - 1)

    if len(q_compact) >= 3:
        ratio = difflib.SequenceMatcher(None, q_compact, re.sub(r"[-_\s]+", "", stem_low)).ratio()
        if ratio >= 0.65:
            score += round(ratio * 28.0, 1)
            reasons.append(f"fuzzy:{ratio:.2f}")

    if score > 0 and doc.get("is_index"):
        score *= 0.65

    dedup_reasons = list(dict.fromkeys(reasons))[:8]
    return round(score, 2), dedup_reasons


def route_projects(projects: list[dict], query: str, top: int = 3) -> list[dict]:
    scored: list[tuple[float, dict, list[str]]] = []
    for p in projects:
        sc, reasons = score_project(p, query)
        if sc > 0:
            scored.append((sc, p, reasons))
    scored.sort(key=lambda item: (-item[0], item[1]["name"].lower()))
    out: list[dict] = []
    for sc, p, reasons in scored[: max(1, top)]:
        out.append(
            {
                "kind": "project",
                "name": p["name"],
                "tag": p.get("tag", ""),
                "score": sc,
                "path": p["path"],
                "summary": p["summary"],
                "branch": p["branch"],
                "dirty": p["dirty"],
                "last_date": p["last_date"],
                "pointers": p["pointers"],
                "reasons": reasons,
            }
        )
    return out


def route_all(
    projects: list[dict],
    hosts: list[dict],
    system_docs: list[dict],
    query: str,
    top: int = 3,
    kind: str = "all",
) -> list[dict]:
    scored: list[tuple[float, dict]] = []

    if kind in ("all", "project"):
        for p in projects:
            sc, reasons = score_project(p, query)
            if sc > 0:
                scored.append(
                    (
                        sc,
                        {
                            "kind": "project",
                            "name": p["name"],
                            "tag": p.get("tag", ""),
                            "score": sc,
                            "path": p["path"],
                            "summary": p["summary"],
                            "branch": p["branch"],
                            "dirty": p["dirty"],
                            "last_date": p["last_date"],
                            "pointers": p["pointers"],
                            "reasons": reasons,
                        },
                    )
                )

    if kind in ("all", "host"):
        for h in hosts:
            sc, reasons = score_host(h, query)
            if sc > 0:
                summary_bits = [b for b in (h.get("role"), h.get("services")) if b]
                summary = " · ".join(summary_bits) if summary_bits else (h.get("notes") or h["alias"])
                scored.append(
                    (
                        sc,
                        {
                            "kind": "host",
                            "name": h["alias"],
                            "aliases": h["aliases"],
                            "score": sc,
                            "path": h["source"],
                            "summary": summary,
                            "role": h["role"],
                            "channel": h["channel"],
                            "services": h["services"],
                            "notes": h["notes"],
                            "pointers": {"hosts": h["source"]},
                            "reasons": reasons,
                        },
                    )
                )

    if kind in ("all", "system"):
        for d in system_docs:
            sc, reasons = score_system_doc(d, query)
            if sc > 0:
                scored.append(
                    (
                        sc,
                        {
                            "kind": "system",
                            "name": d["name"],
                            "title": d["title"],
                            "score": sc,
                            "path": d["path"],
                            "summary": d["title"] if d["title"] != d["stem"] else d["summary"],
                            "headings": d["headings"],
                            "pointers": {"system_doc": d["path"]},
                            "reasons": reasons,
                        },
                    )
                )

    kind_rank = {"project": 0, "host": 1, "system": 2}
    scored.sort(key=lambda item: (-item[0], kind_rank.get(item[1]["kind"], 9), item[1]["name"].lower()))
    return [item[1] for item in scored[: max(1, top)]]
