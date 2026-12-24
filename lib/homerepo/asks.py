"""Append-only ASKS.md parser and atomic writer (HomeRepo + Orbital compatible)."""

from __future__ import annotations

import re
import secrets
from pathlib import Path

from .utils import clean_markdown_line

ASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,40}$")
_ASK_OPEN_RE = re.compile(
    r"^-\s+open\s+(?:due:(\d{4}-\d{2}-\d{2})\s+)?(?:([A-Za-z0-9_-]{2,40})\s+)?(.+?)\s*$"
)
_ASK_CLOSE_ID_RE = re.compile(
    r"^-\s+(done|dropped)\s+([A-Za-z0-9_-]{2,40})(?:\s+(.*))?\s*$"
)
_ASK_CLOSE_TEXT_RE = re.compile(r"^-\s+(done|dropped)\s+(.+?)\s*$")
_LEADING_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$")


def _normalize_ask_fingerprint(text: str) -> str:
    """Normalize an ask body for matching ID-less Orbital open/done pairs."""
    s = clean_markdown_line(text).lower()
    # Strip trailing quoted closure rationale if present: ... "user words"
    s = re.sub(r'\s+"[^"]*"\s*$', "", s)
    s = re.sub(r"\s+options:.*$", "", s)
    s = re.sub(r"[\s，。！？、；：:,.!?\-\"'`]+", "", s)
    return s


def _split_date_prefix(body: str) -> tuple[str, str]:
    m = _LEADING_DATE_RE.match(body.strip())
    if m:
        return m.group(1), m.group(2).strip()
    return "", body.strip()


def _format_details_snippet(detail_lines: list[str], max_chars: int = 160) -> str:
    cleaned_bits: list[str] = []
    for raw in detail_lines:
        s = clean_markdown_line(raw)
        if not s:
            continue
        cleaned_bits.append(s)
        if len(" · ".join(cleaned_bits)) >= max_chars:
            break
    joined = " · ".join(cleaned_bits)
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1] + "…"
    return joined


def parse_open_asks(asks_path: Path, project_name: str, repo_path: Path) -> list[dict]:
    """Parse open asks, honoring ID closures, ID-less text closures, and indented context lines."""
    try:
        lines = asks_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    items: dict[str, dict] = {}
    seq = 0
    current_open_key: str | None = None

    for line in lines:
        # Ignore HTML format comments
        stripped = line.strip()
        if not stripped or stripped.startswith("<!--"):
            continue

        # 2+ space indented lines belong to the active open ask as context details
        if (line.startswith("  ") or line.startswith("\t")) and current_open_key and current_open_key in items:
            items[current_open_key]["detail_lines"].append(stripped)
            continue

        # Any non-indented top-level line ends the previous open item's indented block
        if line.startswith("- "):
            current_open_key = None

            m_close_id = _ASK_CLOSE_ID_RE.match(line)
            if m_close_id:
                _, ask_id, _ = m_close_id.groups()
                if ask_id in items:
                    items.pop(ask_id, None)
                    continue

            m_close_text = _ASK_CLOSE_TEXT_RE.match(line)
            if m_close_text:
                _, rest_body = m_close_text.groups()
                close_fp = _normalize_ask_fingerprint(rest_body)
                if close_fp:
                    matched_key = None
                    for k, item in items.items():
                        item_fp = _normalize_ask_fingerprint(item["text"])
                        if not item_fp:
                            continue
                        if close_fp == item_fp or (
                            len(item_fp) >= 8 and (close_fp.startswith(item_fp) or item_fp.startswith(close_fp))
                        ):
                            matched_key = k
                            break
                    if matched_key is not None:
                        items.pop(matched_key, None)
                        continue
                # Even if no matching open item existed, a close line is never an open item
                continue

            m_open = _ASK_OPEN_RE.match(line)
            if m_open:
                due, ask_id, body = m_open.groups()
                # Avoid misclassifying a pure YYYY-MM-DD date token as an ask ID if no real ID was given
                if ask_id and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ask_id):
                    body = f"{ask_id} {body}"
                    ask_id = None
                created_at, clean_body = _split_date_prefix(body)
                seq += 1
                key = ask_id or f"line-{seq}"
                items[key] = {
                    "project": project_name,
                    "repo": str(repo_path),
                    "source": str(asks_path),
                    "id": key,
                    "due": due or "",
                    "created": created_at,
                    "text": clean_body,
                    "detail_lines": [],
                    "details": "",
                }
                current_open_key = key

    result: list[dict] = []
    for item in items.values():
        d_lines = item.pop("detail_lines", [])
        item["details"] = _format_details_snippet(d_lines)
        result.append(item)
    return result


def parse_all_ask_ids(asks_path: Path) -> set[str]:
    if not asks_path.is_file():
        return set()
    ids: set[str] = set()
    try:
        lines = asks_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ids
    for line in lines:
        m_close = _ASK_CLOSE_ID_RE.match(line)
        if m_close:
            ids.add(m_close.group(2))
            continue
        m_open = _ASK_OPEN_RE.match(line)
        if m_open and m_open.group(2):
            ids.add(m_open.group(2))
    return ids


def sanitize_single_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def escape_note(text: str) -> str:
    cleaned = sanitize_single_line(text)
    return cleaned.replace("\\", "\\\\").replace('"', '\\"')


def generate_ask_id(existing_ids: set[str]) -> str:
    for _ in range(32):
        candidate = secrets.token_hex(3)
        if candidate not in existing_ids:
            return candidate
    return secrets.token_hex(4)
