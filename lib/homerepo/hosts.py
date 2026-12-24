"""Structured parser for local/hosts.md and project-to-host linkage."""

from __future__ import annotations

import re
from pathlib import Path

from .utils import clean_markdown_line

_TABLE_SEP_RE = re.compile(r"^\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$")


def _split_md_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells = re.split(r"(?<!\\)\|", s)
    return [clean_markdown_line(c.replace("\\|", "|")) for c in cells]


def _extract_host_aliases(raw_cell: str) -> list[str]:
    """Extract clean SSH host alias tokens from a markdown table cell like '`mac-mini` / `mac-mini-ts`'."""
    code_tokens = [m.strip() for m in re.findall(r"`([^`]+)`", raw_cell) if m.strip()]
    if code_tokens:
        raw_parts = code_tokens
    else:
        cleaned = clean_markdown_line(raw_cell)
        no_paren = re.sub(r"[（(][^）)]*[）)]", " ", cleaned)
        raw_parts = re.split(r"[/,、|]+", no_paren)

    aliases: list[str] = []
    for part in raw_parts:
        s = clean_markdown_line(part)
        m_range = re.fullmatch(r"([A-Za-z][A-Za-z0-9_-]*?)(\d+)-(\d+)", s)
        if m_range:
            prefix, start_s, end_s = m_range.groups()
            start_i, end_i = int(start_s), int(end_s)
            if 0 <= end_i - start_i <= 20:
                aliases.append(s)
                for num in range(start_i, end_i + 1):
                    aliases.append(f"{prefix}{num}")
                continue
        if s:
            aliases.append(s)
            if s.lower().startswith("ssh ") and len(s.split()) == 2:
                aliases.append(s.split()[1])
    return list(dict.fromkeys(aliases))


def _looks_like_host_header(headers: list[str]) -> bool:
    if not headers:
        return False
    first = headers[0].lower()
    return any(k in first for k in ("主机", "别名", "host", "alias", "节点", "server"))


def _map_host_columns(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {"alias": 0}
    for idx, h in enumerate(headers[1:], start=1):
        hl = h.lower()
        if "role" not in mapping and any(k in hl for k in ("角色", "项目", "用途", "承载", "role", "project", "purpose")):
            mapping["role"] = idx
        elif "channel" not in mapping and any(k in hl for k in ("通道", "连接", "网络", "tailscale", "channel", "access", "ssh", "ip")):
            mapping["channel"] = idx
        elif "services" not in mapping and any(k in hl for k in ("系统", "服务", "容器", "环境", "service", "os", "stack", "runtime")):
            mapping["services"] = idx
        elif "guardrail" not in mapping and any(k in hl for k in ("护栏", "边界", "红线", "限制", "guardrail", "policy", "safety")):
            mapping["guardrail"] = idx
        elif "notes" not in mapping and any(k in hl for k in ("备注", "说明", "状态", "note", "status", "remark")):
            mapping["notes"] = idx
    used = set(mapping.values())
    for key in ("role", "channel", "services", "notes"):
        if key not in mapping:
            for idx in range(1, len(headers)):
                if idx not in used:
                    mapping[key] = idx
                    used.add(idx)
                    break
    return mapping


def parse_hosts_md(data_dir: Path) -> list[dict]:
    """Parse local/hosts.md tables & detail sections into structured host records."""
    hosts_path = data_dir / "hosts.md"
    if not hosts_path.is_file():
        return []
    try:
        raw_text = hosts_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    lines = raw_text.splitlines()
    hosts: list[dict] = []
    hosts_by_key: dict[str, dict] = {}
    current_section = ""
    in_code = False

    # Pass 1: Extract structured host tables
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            i += 1
            continue
        if stripped.startswith("#"):
            current_section = clean_markdown_line(re.sub(r"^#+\s*", "", stripped))
            i += 1
            continue

        if "|" in stripped and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = _split_md_table_row(line)
            if _looks_like_host_header(headers) and len(headers) >= 2:
                col_map = _map_host_columns(headers)
                i += 2
                while i < len(lines):
                    row_line = lines[i].strip()
                    if not row_line or "|" not in row_line or row_line.startswith("#"):
                        break
                    if _TABLE_SEP_RE.match(row_line):
                        i += 1
                        continue
                    raw_row_parts = re.split(r"(?<!\\)\|", row_line.strip("|"))
                    raw_alias_cell = raw_row_parts[0].strip() if raw_row_parts else ""
                    cells = _split_md_table_row(row_line)
                    if not cells or not cells[0]:
                        i += 1
                        continue
                    alias_display = cells[0]
                    aliases = _extract_host_aliases(raw_alias_cell) or [alias_display]
                    key = aliases[0].lower()

                    def _get(field: str) -> str:
                        idx = col_map.get(field)
                        if idx is not None and idx < len(cells):
                            return cells[idx]
                        return ""

                    role = _get("role")
                    channel = _get("channel")
                    services = _get("services")
                    guardrail = _get("guardrail")
                    notes = _get("notes")

                    if key in hosts_by_key:
                        existing = hosts_by_key[key]
                        for a in aliases:
                            if a not in existing["aliases"]:
                                existing["aliases"].append(a)
                        for fld, val in (
                            ("role", role),
                            ("channel", channel),
                            ("services", services),
                            ("guardrail", guardrail),
                            ("notes", notes),
                        ):
                            if val and val not in existing[fld]:
                                existing[fld] = f"{existing[fld]} · {val}" if existing[fld] else val
                    else:
                        rec = {
                            "alias": alias_display,
                            "aliases": aliases,
                            "role": role,
                            "channel": channel,
                            "services": services,
                            "guardrail": guardrail,
                            "notes": notes,
                            "section": current_section,
                            "details": "",
                            "source": str(hosts_path),
                        }
                        hosts.append(rec)
                        for a in aliases:
                            hosts_by_key[a.lower()] = rec
                    i += 1
                continue
        i += 1

    # Pass 2: Attach detail paragraphs/bullets under headings to matching hosts
    if hosts:
        section_blocks: list[tuple[str, list[str]]] = []
        cur_heading = ""
        cur_lines: list[str] = []
        in_code = False
        for line in lines:
            st = line.strip()
            if st.startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                continue
            if st.startswith("##"):
                if cur_heading or cur_lines:
                    section_blocks.append((cur_heading, cur_lines))
                cur_heading = clean_markdown_line(re.sub(r"^#+\s*", "", st))
                cur_lines = []
            elif not st.startswith("|"):
                if st:
                    cur_lines.append(line)
        if cur_heading or cur_lines:
            section_blocks.append((cur_heading, cur_lines))

        alias_lookup: list[tuple[str, dict]] = []
        for h in hosts:
            for a in h["aliases"]:
                al = a.lower()
                if len(al) >= 2:
                    alias_lookup.append((al, h))
        alias_lookup.sort(key=lambda x: -len(x[0]))

        def _match_host_in_text(text: str) -> list[dict]:
            low = text.lower()
            matched: list[dict] = []
            for al, h in alias_lookup:
                if re.fullmatch(r"[a-z0-9_-]+", al):
                    if re.search(rf"(?<![a-z0-9_-]){re.escape(al)}(?![a-z0-9_-])", low):
                        if h not in matched:
                            matched.append(h)
                elif al in low:
                    if h not in matched:
                        matched.append(h)
            return matched

        for heading, blk_lines in section_blocks:
            heading_primary = re.sub(r"[（(][^）)]*[）)]", " ", heading)
            heading_hosts = _match_host_in_text(heading_primary) or _match_host_in_text(heading)
            active_bullet_hosts: list[dict] = []
            for ln in blk_lines:
                cleaned = clean_markdown_line(re.sub(r"^[-*]\s+", "", ln.strip()))
                if not cleaned:
                    continue
                is_top_bullet = bool(re.match(r"^[-*]\s+", ln))
                if is_top_bullet:
                    head_chunk = ln[:60]
                    b_hosts = _match_host_in_text(head_chunk)
                    active_bullet_hosts = b_hosts if b_hosts else heading_hosts
                targets = active_bullet_hosts if active_bullet_hosts else heading_hosts
                m_guard = re.match(r"^(?:操作护栏|安全护栏|护栏|安全红线|guardrail)\s*[:：]\s*(.+)$", cleaned, re.I)
                for h in targets:
                    if m_guard:
                        g_val = m_guard.group(1).strip()
                        if g_val and g_val not in h["guardrail"]:
                            h["guardrail"] = f"{h['guardrail']} · {g_val}" if h["guardrail"] else g_val
                    if cleaned not in h["details"]:
                        h["details"] = f"{h['details']} · {cleaned}" if h["details"] else cleaned
                        if len(h["details"]) > 2000:
                            h["details"] = h["details"][:2000]

    return hosts


def find_hosts_for_project(hosts: list[dict], project: dict) -> list[dict]:
    """Cross-link a local project to any remote host whose role/services/details reference it."""
    if not hosts:
        return []
    name = (project.get("name") or "").strip()
    if not name:
        return []

    tokens: list[str] = [name]
    for alias in project.get("aliases") or []:
        if isinstance(alias, str) and len(alias.strip()) >= 2:
            tokens.append(alias.strip())

    # Deduplicate while preserving priority (repo name first)
    unique_tokens = list(dict.fromkeys(tokens))
    matched_hosts: list[dict] = []

    for h in hosts:
        haystack = " ".join(
            [
                h.get("alias") or "",
                h.get("role") or "",
                h.get("services") or "",
                h.get("notes") or "",
                h.get("details") or "",
            ]
        ).lower()
        if not haystack:
            continue

        hit = False
        for tok in unique_tokens:
            tl = tok.lower()
            if len(tl) < 2:
                continue
            if re.fullmatch(r"[a-z0-9._-]+", tl):
                # Require token boundary for ASCII names (avoid "fm" matching "ffmpeg" or "ai" matching "mail")
                if len(tl) <= 2 and tl != name.lower():
                    continue
                boundary = r"[a-z0-9_.-]" if "." in tl else r"[a-z0-9_-]"
                if re.search(rf"(?<!{boundary}){re.escape(tl)}(?!{boundary})", haystack):
                    hit = True
                    break
            else:
                if tl in haystack:
                    hit = True
                    break
        if hit:
            matched_hosts.append(
                {
                    "alias": h["alias"],
                    "channel": h.get("channel") or "",
                    "role": h.get("role") or "",
                    "services": h.get("services") or "",
                    "guardrail": h.get("guardrail") or "",
                }
            )
    return matched_hosts
