"""Configuration loading, constants, and path resolution for HomeRepo."""

from __future__ import annotations

import json
import os
from pathlib import Path

VERSION = "0.1.0"

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"
DEFAULT_DATA_DIR = REPO_ROOT / "local"

STATE_CANDIDATES = (
    ".homerepo/STATE.md",
    ".dotbox/STATE.md",
    "orbital/PROJECT_STATE.md",
    "STATE.md",
)
ASKS_CANDIDATES = (
    ".homerepo/ASKS.md",
    ".dotbox/ASKS.md",
    "orbital/ASKS.md",
    "ASKS.md",
)
DECISIONS_CANDIDATES = (
    ".homerepo/DECISIONS.md",
    ".dotbox/DECISIONS.md",
    "orbital/DECISIONS.md",
    "DECISIONS.md",
)
LESSONS_CANDIDATES = (
    ".homerepo/LESSONS.md",
    ".dotbox/LESSONS.md",
    "orbital/LESSONS.md",
    "LESSONS.md",
)
DOC_CANDIDATES = (
    "README.md",
    "README.zh-CN.md",
    "readme.md",
    "AGENTS.md",
    "CLAUDE.md",
)
INIT_TOP_TEMPLATES = (
    "homerepo.json",
    "profile.md",
    "machine.md",
    "domains.md",
    "hosts.md",
)
INIT_SYSTEM_TEMPLATES = (
    "README.md",
    "services.md",
    "storage.md",
    "ops-runbook.md",
)

STATE_MAX_LINES = 8
STATE_MAX_CHARS = 320
STATE_RECOMMENDED_MAX_LINES = 45
DESC_MAX_CHARS = 140
COLD_DESC_MAX_CHARS = 96
DEFAULT_ACTIVE_DAYS = 14
DEFAULT_STALE_DIRTY_DAYS = 7
DEFAULT_STALE_ASK_DAYS = 30
DEFAULT_COLD_DAYS = 90
INDEX_CACHE_FILENAME = ".index.json"
MANIFEST_FILENAME = "manifest.json"
DEFAULT_WORKTREES_ROOT = "~/.homerepo-worktrees"
INDEX_CACHE_VERSION = 2
DEFAULT_CACHE_TTL_SECONDS = 900  # 15 minutes

TAG_SYNONYMS: dict[str, tuple[str, ...]] = {
    "wechat": ("小程序", "微信", "微信小程序", "miniprogram", "wx", "wechat"),
    "miniprogram": ("小程序", "微信", "微信小程序", "miniprogram", "wechat"),
    "client": ("客户", "外包", "交付", "client"),
    "mobile": ("移动端", "app", "ios", "android", "mobile"),
}


def resolve_data_dir(raw: str | None) -> Path:
    if raw:
        p = Path(raw).expanduser().resolve()
        # Allow passing either repo root (~/homerepo) or data dir (~/homerepo/local)
        if (p / "local" / "homerepo.json").is_file() and not (p / "homerepo.json").is_file():
            return (p / "local").resolve()
        return p
    env = os.environ.get("HOMEREPO_DATA")
    if env:
        return Path(env).expanduser().resolve()
    return DEFAULT_DATA_DIR.resolve()


def load_config(data_dir: Path) -> dict:
    cfg_path = data_dir / "homerepo.json"
    if not cfg_path.is_file():
        raise SystemExit(f"error: {cfg_path} not found. Run `homerepo init` first.")
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"error: failed to parse {cfg_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit(f"error: {cfg_path} must be a JSON object.")
    return data


def parse_code_roots(cfg: dict) -> list[dict]:
    """Normalize code_roots entries: supports both string paths and {"path": ..., "tag": ...} objects."""
    raw_roots = cfg.get("code_roots")
    if not raw_roots:
        raw_roots = ["~/code"]
    out: list[dict] = []
    for item in raw_roots:
        if isinstance(item, str) and item.strip():
            raw_path = item.strip()
            out.append(
                {
                    "raw": raw_path,
                    "path": Path(raw_path).expanduser().resolve(),
                    "tag": "",
                    "exclude_names": set(),
                    "valid": True,
                }
            )
        elif isinstance(item, dict):
            raw_path = str(item.get("path") or "").strip()
            tag = str(item.get("tag") or "").strip()
            local_excl = {str(x).strip() for x in (item.get("exclude_names") or []) if str(x).strip()}
            if raw_path:
                out.append(
                    {
                        "raw": raw_path,
                        "path": Path(raw_path).expanduser().resolve(),
                        "tag": tag,
                        "exclude_names": local_excl,
                        "valid": True,
                    }
                )
            else:
                out.append(
                    {
                        "raw": json.dumps(item, ensure_ascii=False),
                        "path": None,
                        "tag": tag,
                        "exclude_names": local_excl,
                        "valid": False,
                    }
                )
    return out


def _ingest_desc_dict(source: dict, target: dict[str, str]) -> None:
    for k, v in source.items():
        if not isinstance(k, str) or k.startswith("_"):
            continue
        if isinstance(v, str) and v.strip():
            target[k] = v.strip()
        elif isinstance(v, dict):
            summary = v.get("summary") or v.get("description") or v.get("desc") or ""
            if isinstance(summary, str) and summary.strip():
                target[k] = summary.strip()


def load_descriptions_map(cfg: dict) -> dict[str, str]:
    """Load project summaries from optional external descriptions_file + inline cfg['descriptions'] overrides."""
    out: dict[str, str] = {}
    raw = cfg.get("descriptions_file")
    if raw:
        path = Path(str(raw)).expanduser()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    _ingest_desc_dict(data, out)
            except (OSError, json.JSONDecodeError):
                pass
    inline = cfg.get("descriptions")
    if isinstance(inline, dict):
        _ingest_desc_dict(inline, out)
    return out


def resolve_aliases(cfg: dict, project_names: list[str]) -> dict[str, list[str]]:
    raw = cfg.get("aliases")
    if not isinstance(raw, dict):
        return {}
    lower_to_real = {name.lower(): name for name in project_names}
    result: dict[str, list[str]] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k.strip():
            continue
        if isinstance(v, list):
            target = lower_to_real.get(k.strip().lower())
            if target:
                result.setdefault(target, []).extend(str(a).strip() for a in v if str(a).strip())
        elif isinstance(v, str) and v.strip():
            k_target = lower_to_real.get(k.strip().lower())
            v_target = lower_to_real.get(v.strip().lower())
            if k_target and not v_target:
                result.setdefault(k_target, []).append(v.strip())
            elif v_target:
                result.setdefault(v_target, []).append(k.strip())
    return result


def lookup_alias_targets(cfg: dict, query_lower: str) -> list[str]:
    """Return candidate repo names referenced by an alias (exact, case-insensitive) without scanning all repos."""
    raw = cfg.get("aliases")
    if not isinstance(raw, dict):
        return []
    candidates: list[str] = []
    for k, v in raw.items():
        if not isinstance(k, str) or not k.strip():
            continue
        ks = k.strip()
        if isinstance(v, list):
            if any(str(a).strip().lower() == query_lower for a in v):
                candidates.append(ks)
        elif isinstance(v, str) and v.strip():
            vs = v.strip()
            if ks.lower() == query_lower:
                candidates.append(vs)
            elif vs.lower() == query_lower:
                candidates.append(ks)
    return list(dict.fromkeys(candidates))
