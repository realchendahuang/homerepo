"""Shared filesystem, git, markdown cleaning, and text tokenization utilities."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .config import DESC_MAX_CHARS, DOC_CANDIDATES, STATE_CANDIDATES, STATE_MAX_CHARS, STATE_MAX_LINES

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)
_HTML_HEADING_RE = re.compile(r"^\s*<h[1-6]\b", re.I)
_MD_BADGE_START_RE = re.compile(r"^\s*(?:!\[|\[!\[)")
_HTML_IMG_RE = re.compile(r"<img\b[^>]*>", re.I)
_HTML_LINK_RE = re.compile(r"<a\b[^>]*>.*?</a>", re.I)
_HTML_BR_RE = re.compile(r"<br\s*/?>", re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_NAV_SEP_RE = re.compile(r"[\s·|•/\\\-—–,:;()\[\]{}]+")
_LANG_TOKENS = {
    "english",
    "简体中文",
    "繁體中文",
    "中文",
    "日本語",
    "한국어",
    "français",
    "deutsch",
    "español",
}
_LANG_SWITCH_RE = re.compile(
    r"^(?:English|简体中文|繁體中文|中文|日本語|한국어)(?:\s*[|·/]\s*(?:English|简体中文|繁體中文|中文|日本語|한국어))+$",
    re.I,
)
ASCII_WORD_RE = re.compile(r"[a-z0-9]+")
CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def sh_git(args: list[str], cwd: Path | None = None) -> str:
    try:
        res = subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except (subprocess.SubprocessError, OSError):
        return ""


def atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _is_nav_or_badge_line(raw_line: str) -> bool:
    if _MD_BADGE_START_RE.match(raw_line) or _HTML_HEADING_RE.match(raw_line):
        return True
    no_imgs = _HTML_IMG_RE.sub("", _MD_IMG_RE.sub("", raw_line))
    html_links = _HTML_LINK_RE.findall(no_imgs)
    without_html_links = _HTML_LINK_RE.sub(" ", no_imgs)
    md_links = _MD_LINK_RE.findall(without_html_links)
    n_links = len(html_links) + len(md_links)
    if n_links == 0:
        return False
    outside = _MD_LINK_RE.sub(" ", without_html_links)
    outside = _HTML_TAG_RE.sub(" ", outside)
    outside = html.unescape(outside)
    rem = _NAV_SEP_RE.sub("", outside).strip()
    if not rem or rem.lower() in _LANG_TOKENS:
        return True
    if n_links >= 2 and len(rem) < 8:
        return True
    return False


def clean_markdown_line(raw_line: str) -> str:
    s = raw_line.strip()
    s = re.sub(r"^(?:>\s*)+", "", s).strip()
    s = _HTML_IMG_RE.sub("", s)
    s = _MD_IMG_RE.sub("", s)
    s = _HTML_BR_RE.sub(" ", s)
    s = _MD_LINK_RE.sub(r"\1", s)
    s = _HTML_TAG_RE.sub("", s)
    s = html.unescape(s)
    s = re.sub(r"\*\*|__|[*`]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def first_meaningful_line(path: Path, max_chars: int = DESC_MAX_CHARS) -> str:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")[:6000]
    except OSError:
        return ""
    text = _FRONTMATTER_RE.sub("", raw)
    text = _HTML_COMMENT_RE.sub("", text)
    in_code = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s:
            continue
        if s.startswith("#") or s.startswith("---") or s.startswith("===") or s.startswith("***"):
            continue
        if s.startswith("|") and s.endswith("|"):
            continue
        if _is_nav_or_badge_line(s):
            continue
        cleaned = clean_markdown_line(s)
        cleaned = re.sub(r"^[-*]\s+", "", cleaned).strip()
        if not cleaned:
            continue
        if _LANG_SWITCH_RE.match(cleaned) or cleaned.lower() in _LANG_TOKENS:
            continue
        if len(cleaned) >= 6:
            return (cleaned[: max_chars - 1] + "…") if len(cleaned) > max_chars else cleaned
    return ""


def read_package_description(repo: Path) -> str:
    pkg = repo / "package.json"
    if pkg.is_file():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8", errors="replace"))
            desc = data.get("description")
            if isinstance(desc, str) and desc.strip():
                cleaned = clean_markdown_line(desc)
                return (cleaned[: DESC_MAX_CHARS - 1] + "…") if len(cleaned) > DESC_MAX_CHARS else cleaned
        except (OSError, json.JSONDecodeError):
            pass
    pyproj = repo / "pyproject.toml"
    if pyproj.is_file():
        try:
            text = pyproj.read_text(encoding="utf-8", errors="replace")[:3000]
            m = re.search(r'^\s*description\s*=\s*"([^"]+)"', text, re.M)
            if m and m.group(1).strip():
                cleaned = clean_markdown_line(m.group(1))
                return (cleaned[: DESC_MAX_CHARS - 1] + "…") if len(cleaned) > DESC_MAX_CHARS else cleaned
        except OSError:
            pass
    return ""


def find_first(repo: Path, candidates: tuple[str, ...]) -> Path | None:
    for rel in candidates:
        p = repo / rel
        if p.is_file():
            return p
    return None


def extract_summary(repo: Path, desc_map: dict[str, str], state_path: Path | None = None) -> str:
    if repo.name in desc_map:
        s = clean_markdown_line(desc_map[repo.name])
        return (s[: DESC_MAX_CHARS - 1] + "…") if len(s) > DESC_MAX_CHARS else s
    pkg_desc = read_package_description(repo)
    if pkg_desc:
        return pkg_desc
    for rel in DOC_CANDIDATES:
        p = repo / rel
        if p.is_file():
            line = first_meaningful_line(p)
            if line:
                return line
    sp = state_path or find_first(repo, STATE_CANDIDATES)
    if sp and sp.is_file():
        line = first_meaningful_line(sp)
        if line:
            return line
    return "（暂无简介）"


def read_state_snippet(state_path: Path) -> str:
    try:
        raw = state_path.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return ""
    text = _FRONTMATTER_RE.sub("", raw)
    text = _HTML_COMMENT_RE.sub("", text)
    lines: list[str] = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("# "):
            continue
        if s.startswith("#"):
            heading = re.sub(r"^#+\s*", "", s).strip()
            if heading:
                lines.append(f"[{heading}]")
        else:
            s = re.sub(r"^(?:>\s*)+", "", s).strip()
            s = re.sub(r"^[-*]\s+", "", s).strip()
            if s:
                lines.append(s)
        if len(lines) >= STATE_MAX_LINES:
            break
    joined = " · ".join(lines)
    if len(joined) > STATE_MAX_CHARS:
        joined = joined[: STATE_MAX_CHARS - 1] + "…"
    return joined


def read_state_full(state_path: Path, max_chars: int = 8000) -> str:
    try:
        return state_path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def extract_query_terms(query: str) -> tuple[list[str], list[str], list[str]]:
    q_low = query.strip().lower()
    ascii_tokens = list(dict.fromkeys(ASCII_WORD_RE.findall(q_low)))
    cjk_runs = list(dict.fromkeys(CJK_RUN_RE.findall(q_low)))
    cjk_bigrams: list[str] = []
    for run in cjk_runs:
        if len(run) >= 3:
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in cjk_bigrams:
                    cjk_bigrams.append(bg)
    return ascii_tokens, cjk_runs, cjk_bigrams
