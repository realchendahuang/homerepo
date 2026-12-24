"""Health, isolation, secret hygiene, and host-environment drift checks for HomeRepo."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from .config import DEFAULT_DATA_DIR, INIT_SYSTEM_TEMPLATES, REPO_ROOT, load_config, parse_code_roots, resolve_data_dir
from .hosts import parse_hosts_md
from .utils import sh_git

_PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI/API sk- token", re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"(?<![A-Za-z0-9_-])gh[pousr]_[A-Za-z0-9]{20,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9_-])xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}")),
    (
        "Database URI with password",
        re.compile(r"(?:postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?)://[^/\s:@]+:([^/\s@]{3,})@"),
    ),
)
_PLACEHOLDER_SECRETS = {
    "pass",
    "password",
    "passwd",
    "secret",
    "your_password",
    "your-password",
    "changeme",
    "example",
    "placeholder",
}
_STALE_INDEX_HOURS = 24
_PUBLIC_TEXT_SUFFIXES = {".md", ".py", ".json", ".sh", ".txt", ".yml", ".yaml", ".toml"}
_GENERIC_USERNAMES = {"user", "runner", "ubuntu", "root", "admin", "example", "you", "yourname", "alice", "bob"}


def check_global_gitignore(home_dir: Path | None = None) -> tuple[bool, Path, str]:
    configured = sh_git(["config", "--global", "--path", "core.excludesfile"])
    if configured:
        ignore_path = Path(configured).expanduser()
        source = "core.excludesfile"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if home_dir is not None:
            base = home_dir / ".config"
        else:
            base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
        ignore_path = base / "git" / "ignore"
        source = "XDG default"

    if not ignore_path.is_file():
        return False, ignore_path, f"file missing ({source})"

    try:
        lines = ignore_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return False, ignore_path, f"unreadable ({exc})"

    valid_rules = {".homerepo/", ".homerepo", "**/.homerepo/", "**/.homerepo"}
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s in valid_rules:
            return True, ignore_path, source
    return False, ignore_path, f"'.homerepo/' rule not found ({source})"


def scan_text_for_secrets(content: str) -> list[str]:
    """Return high-confidence secret/token labels detected in text (excluding obvious placeholders)."""
    hits: list[str] = []
    for label, pattern in _SECRET_PATTERNS:
        for m in pattern.finditer(content):
            matched = m.group(0)
            # Ignore obvious masked/example tokens
            if "xxxx" in matched.lower() or "****" in matched or "<" in matched:
                continue
            if m.lastindex:
                pw = m.group(1).strip().lower()
                if pw in _PLACEHOLDER_SECRETS or pw.startswith("<") or set(pw) <= {"*", "x", "."}:
                    continue
            if label not in hits:
                hits.append(label)
            break
    return hits


def _parse_ssh_config_aliases(ssh_config_path: Path) -> list[str]:
    if not ssh_config_path.is_file():
        return []
    aliases: list[str] = []
    try:
        lines = ssh_config_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^Host\s+(.+)$", s, re.I)
        if not m:
            continue
        for tok in m.group(1).split():
            if tok.startswith("!") or "*" in tok or "?" in tok:
                continue
            if tok not in aliases:
                aliases.append(tok)
    return aliases


def check_ssh_drift(data_dir: Path, ssh_config_path: Path | None = None) -> list[str]:
    """Compare ~/.ssh/config Host aliases against local/hosts.md text & parsed hosts."""
    cfg_path = ssh_config_path or (Path.home() / ".ssh" / "config")
    ssh_aliases = _parse_ssh_config_aliases(cfg_path)
    if not ssh_aliases:
        return []
    hosts_path = data_dir / "hosts.md"
    raw_text = hosts_path.read_text(encoding="utf-8", errors="replace").lower() if hosts_path.is_file() else ""
    known = set()
    for h in parse_hosts_md(data_dir):
        for a in h.get("aliases") or []:
            known.add(a.lower())
    undocumented: list[str] = []
    for a in ssh_aliases:
        al = a.lower()
        if al in known:
            continue
        if re.search(rf"(?<![a-z0-9_-]){re.escape(al)}(?![a-z0-9_-])", raw_text):
            continue
        undocumented.append(a)
    return undocumented


def check_launchagents_drift(data_dir: Path, agents_dir: Path | None = None) -> list[str]:
    """Compare ~/Library/LaunchAgents/*.plist against local/system/services.md."""
    la_dir = agents_dir or (Path.home() / "Library" / "LaunchAgents")
    if not la_dir.is_dir():
        return []
    svc_path = data_dir / "system" / "services.md"
    svc_text = svc_path.read_text(encoding="utf-8", errors="replace").lower() if svc_path.is_file() else ""
    undocumented: list[str] = []
    for plist in sorted(la_dir.glob("*.plist"), key=lambda p: p.name.lower()):
        stem = plist.stem
        if stem.lower() not in svc_text and plist.name.lower() not in svc_text:
            undocumented.append(stem)
    return undocumented


def check_agent_skill_links(home_dir: Path | None = None) -> list[tuple[str, bool, str]]:
    """Check unified ~/.agents/skills/homerepo hub and installed CLI-agent skill bridges."""
    expected = (REPO_ROOT / "skill").resolve()
    home = (home_dir or Path.home()).expanduser()
    candidates = [
        ("~/.agents/skills/homerepo", home / ".agents" / "skills", True),
        ("~/.gemini/config/skills/homerepo", home / ".gemini" / "config" / "skills", False),
        ("~/.claude/skills/homerepo", home / ".claude" / "skills", False),
        ("~/.codex/skills/homerepo", home / ".codex" / "skills", False),
        ("~/.pi/agent/skills/homerepo", home / ".pi" / "agent" / "skills", False),
    ]
    results: list[tuple[str, bool, str]] = []
    for label, parent, required in candidates:
        if not parent.is_dir():
            if required:
                results.append((label, False, "missing"))
            continue
        target = parent / "homerepo"
        if target.exists():
            try:
                if target.resolve() == expected:
                    results.append((label, True, "linked"))
                else:
                    results.append((label, False, f"points to {target.resolve()}"))
            except OSError:
                results.append((label, False, "broken symlink"))
        else:
            results.append((label, False, "missing"))
    return results


def check_repo_secret_hygiene(repo_root: Path | None = None) -> list[tuple[str, str]]:
    """Verify tracked/staged files in the private repo contain zero secrets, key files, or cache files."""
    root = (repo_root or REPO_ROOT).resolve()
    if not (root / ".git").exists():
        return []

    findings: list[tuple[str, str]] = []
    tracked = sh_git(["ls-files"], root).splitlines()
    staged = sh_git(["diff", "--cached", "--name-only"], root).splitlines()
    candidates = sorted({f.strip() for f in (*tracked, *staged) if f.strip()})

    for rel in candidates:
        if rel == "local/.index.json" or rel.endswith("/.index.json"):
            findings.append(("FAIL", f"derived index cache should not be tracked in git: {rel}"))
            continue
        p = root / rel
        if p.name in (".env", "id_rsa", "id_ed25519") or p.name.startswith(".env.") or p.suffix in (".pem", ".key"):
            findings.append(("FAIL", f"sensitive credential file tracked/staged in git: {rel}"))
            continue
        if rel.startswith("tests/") or not p.is_file():
            continue
        if p.suffix.lower() not in _PUBLIC_TEXT_SUFFIXES and rel != "bin/homerepo":
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _PRIVATE_KEY_RE.search(content):
            findings.append(("FAIL", f"private key block detected in tracked file: {rel}"))
        secret_hits = scan_text_for_secrets(content)
        if secret_hits:
            findings.append(("FAIL", f"potential secret/token ({', '.join(secret_hits)}) in tracked file: {rel}"))

    return findings


def check_public_hygiene(
    repo_root: Path | None = None,
    home_dir: Path | None = None,
) -> list[tuple[str, str]]:
    """Verify public repo files do not track local/, secrets, or hardcoded personal home paths."""
    root = (repo_root or REPO_ROOT).resolve()
    if not (root / ".git").exists():
        return []

    findings: list[tuple[str, str]] = []

    tracked_local = sh_git(["ls-files", "local"], root)
    staged_local = sh_git(["diff", "--cached", "--name-only", "--", "local"], root)
    leaked_local = sorted(set(tracked_local.splitlines()) | set(staged_local.splitlines()))
    leaked_local = [x for x in leaked_local if x.strip()]
    if leaked_local:
        findings.append(("FAIL", f"private files tracked/staged under local/: {', '.join(leaked_local[:5])}"))

    tracked_pskills = sh_git(["ls-files", ".agents/skills"], root)
    staged_pskills = sh_git(["diff", "--cached", "--name-only", "--", ".agents/skills"], root)
    leaked_pskills = sorted(
        x for x in (set(tracked_pskills.splitlines()) | set(staged_pskills.splitlines()))
        if x.strip().startswith(".agents/skills/p-")
    )
    if leaked_pskills:
        findings.append(("FAIL", f"private project skills tracked/staged under .agents/skills/: {', '.join(leaked_pskills[:5])}"))

    tracked = sh_git(["ls-files"], root).splitlines()
    staged = sh_git(["diff", "--cached", "--name-only"], root).splitlines()
    candidates = sorted({f.strip() for f in (*tracked, *staged) if f.strip()})

    raw_home = (home_dir or Path.home()).expanduser()
    resolved_home = raw_home.resolve()
    home_prefixes = list(
        dict.fromkeys(
            [
                str(raw_home).rstrip("/") + "/",
                str(resolved_home).rstrip("/") + "/",
            ]
        )
    )
    check_home_leak = resolved_home.name.lower() not in _GENERIC_USERNAMES and len(resolved_home.name) >= 3

    for rel in candidates:
        if rel.startswith("local/") or rel.startswith("tests/") or rel.startswith(".agents/skills/p-"):
            continue
        p = root / rel
        if not p.is_file():
            continue
        if p.suffix.lower() not in _PUBLIC_TEXT_SUFFIXES and rel != "bin/homerepo":
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _PRIVATE_KEY_RE.search(content):
            findings.append(("FAIL", f"private key block detected in public file: {rel}"))
        secret_hits = scan_text_for_secrets(content)
        if secret_hits:
            findings.append(("FAIL", f"potential secret/token ({', '.join(secret_hits)}) in public file: {rel}"))
        if check_home_leak:
            for hp in home_prefixes:
                if hp in content:
                    findings.append(("FAIL", f"personal home path '{hp}' hardcoded in public file: {rel}"))
                    break

    return findings


def check_repo_remote(repo_root: Path | None = None) -> tuple[bool, list[str]]:
    """Return (has_remote, sorted_remote_names) for the given git repository."""
    root = (repo_root or REPO_ROOT).resolve()
    if not (root / ".git").exists():
        return False, []
    remote_v = sh_git(["remote", "-v"], root)
    remotes = sorted({ln.split()[0] for ln in remote_v.splitlines() if ln.strip()})
    return bool(remotes), remotes


def run_doctor(
    data_dir_arg: str | None = None,
    check_drift: bool = False,
    strict: bool = False,
    public_only: bool = False,
    secrets_only: bool = False,
    repo_root: Path | None = None,
    home_dir: Path | None = None,
) -> int:
    root = (repo_root or REPO_ROOT).resolve()
    issues = 0
    drift_warnings = 0

    if secrets_only:
        print(f"HomeRepo doctor [secrets-only]: repo={root}")
        sec_findings = check_repo_secret_hygiene(repo_root=root)
        if sec_findings:
            for sev, msg in sec_findings:
                issues += 1
                print(f"  [{sev}] {msg}")
            print(f"Result: {issues} issue(s) found")
            return 1
        print("  [OK] repo secret hygiene: zero secrets/key files, derived cache ignored")
        print("Result: ALL GOOD")
        return 0

    if public_only:
        print(f"HomeRepo doctor [public-only]: repo={root}")
        pub_findings = check_public_hygiene(repo_root=root, home_dir=home_dir)
        if pub_findings:
            for sev, msg in pub_findings:
                issues += 1
                print(f"  [{sev}] {msg}")
            print(f"Result: {issues} issue(s) found")
            return 1
        print("  [OK] public hygiene: local/ untracked, zero secrets, zero personal home paths")
        print("Result: ALL GOOD")
        return 0

    data_dir = resolve_data_dir(data_dir_arg)
    cfg = load_config(data_dir)
    print(f"HomeRepo doctor: repo={root} | data={data_dir}")

    # 1. Verify unified private repo hygiene (zero secrets/key files, cache ignored)
    if (root / ".git").exists():
        sec_findings = check_repo_secret_hygiene(repo_root=root)
        if sec_findings:
            for sev, msg in sec_findings:
                issues += 1
                print(f"  [{sev}] {msg}")
        else:
            print("  [OK] repo hygiene: zero secrets/key files & cache ignored")

    # 2. Verify global git excludesfile ignores .homerepo/ so per-repo state never pollutes git status
    gi_ok, gi_path, gi_info = check_global_gitignore(home_dir=home_dir)
    if gi_ok:
        print(f"  [OK] global gitignore ignores .homerepo/ ({gi_path} via {gi_info})")
    else:
        issues += 1
        print(
            f"  [FAIL] global gitignore missing .homerepo/ ({gi_path}: {gi_info}). "
            "Fix: echo '.homerepo/' >> ~/.gitignore_global && git config --global core.excludesfile ~/.gitignore_global"
        )

    # 3. Required data files (including hosts.md)
    for name in ("homerepo.json", "profile.md", "machine.md", "domains.md", "hosts.md", "projects.md", "asks.md"):
        p = data_dir / name
        ok = p.is_file()
        if not ok:
            issues += 1
        print(f"  [{'OK' if ok else 'MISSING'}] local/{name}")

    # 4. System ops workspace (local/system/)
    sys_dir = data_dir / "system"
    if not sys_dir.is_dir():
        issues += 1
        print("  [MISSING] local/system/")
    else:
        missing_sys = [n for n in INIT_SYSTEM_TEMPLATES if not (sys_dir / n).is_file()]
        if missing_sys:
            issues += 1
            print(f"  [MISSING] local/system/ files: {', '.join(missing_sys)}")
        else:
            all_sys_docs = list(sys_dir.glob("*.md"))
            print(f"  [OK] local/system/ ({len(all_sys_docs)} docs)")

    # 5. Multi-format code roots & external refs
    for r in parse_code_roots(cfg):
        ok = r["valid"] and r["path"] is not None and r["path"].is_dir()
        if not ok:
            issues += 1
        tag_sfx = f" [{r['tag']}]" if r["tag"] else ""
        print(f"  [{'OK' if ok else 'BROKEN'}] code_root: {r['raw']}{tag_sfx}")

    for label, raw in (cfg.get("external_refs") or {}).items():
        ok = Path(str(raw)).expanduser().exists()
        if not ok:
            issues += 1
        print(f"  [{'OK' if ok else 'BROKEN'}] ref:{label} -> {raw}")

    desc_file = cfg.get("descriptions_file")
    if desc_file:
        ok = Path(str(desc_file)).expanduser().is_file()
        if not ok:
            issues += 1
        print(f"  [{'OK' if ok else 'BROKEN'}] descriptions_file -> {desc_file}")

    # 6. Hygiene & zero-secret check inside data_dir
    for item in data_dir.rglob("*"):
        if ".git" in item.parts or not item.is_file():
            continue
        if item.name == ".index.json":
            continue
        if item.name in (".env", "id_rsa", "id_ed25519") or item.suffix in (".pem", ".key"):
            issues += 1
            print(f"  [WARN] sensitive file inside local/: {item.relative_to(data_dir)}")
        elif item.stat().st_size > 2 * 1024 * 1024:
            issues += 1
            print(f"  [WARN] large file (>2MB) violates thin-pointer rule: {item.relative_to(data_dir)}")
        elif item.suffix.lower() in (".md", ".json"):
            try:
                content = item.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if _PRIVATE_KEY_RE.search(content):
                issues += 1
                print(f"  [FAIL] private key block detected inside local/: {item.relative_to(data_dir)}")
            secret_hits = scan_text_for_secrets(content)
            if secret_hits:
                issues += 1
                print(
                    f"  [FAIL] potential secret/token ({', '.join(secret_hits)}) detected inside local/: "
                    f"{item.relative_to(data_dir)}"
                )

    # 7. Freshness check on projects.md
    proj_index = data_dir / "projects.md"
    if proj_index.is_file():
        age_hours = (time.time() - proj_index.stat().st_mtime) / 3600.0
        if age_hours > _STALE_INDEX_HOURS:
            drift_warnings += 1
            print(f"  [STALE] local/projects.md is {age_hours:.1f}h old — run `homerepo refresh`")

    # 8. Host-environment drift & skill symlink checks (only for default local/ or explicit --drift)
    is_default_local = data_dir.resolve() == DEFAULT_DATA_DIR.resolve()
    if check_drift or is_default_local:
        undoc_ssh = check_ssh_drift(data_dir)
        if undoc_ssh:
            drift_warnings += 1
            print(f"  [DRIFT] ~/.ssh/config hosts not in local/hosts.md: {', '.join(undoc_ssh)}")
        else:
            print("  [OK] ssh drift: all ~/.ssh/config hosts covered in local/hosts.md")

        undoc_la = check_launchagents_drift(data_dir)
        if undoc_la:
            drift_warnings += 1
            print(f"  [DRIFT] ~/Library/LaunchAgents not in local/system/services.md: {', '.join(undoc_la)}")
        else:
            print("  [OK] launchd drift: all LaunchAgents covered in local/system/services.md")

        for label, ok, detail in check_agent_skill_links():
            if ok:
                print(f"  [OK] skill link: {label}")
            else:
                drift_warnings += 1
                print(f"  [DRIFT] skill link: {label} ({detail})")

    # 9. Git backup & remote status for local/ (informational / non-fatal)
    if is_default_local and (root / ".git").exists():
        tracked_local = [x for x in sh_git(["ls-files", "local"], root).splitlines() if x.strip()]
        if tracked_local:
            print(f"  [OK] local/ backup: {len(tracked_local)} file(s) tracked in unified private repo")
        elif (data_dir / ".git").exists():
            print("  [OK] local/ backup: independent private git repository detected")
        else:
            print("  [TIP] local/ backup: local/ is not yet tracked in git — run `git add local/` to version-control it")

        has_remote, remotes = check_repo_remote(root)
        if has_remote:
            print(f"  [OK] repo remote: {', '.join(remotes)}")
        else:
            print(
                f"  [WARN] repo remote: no git remote configured on {root} "
                "(local-only — consider adding a private remote for off-machine backup)"
            )

    if strict:
        issues += drift_warnings

    if issues == 0 and drift_warnings == 0:
        print("Result: ALL GOOD")
    elif issues == 0:
        print(f"Result: ALL GOOD ({drift_warnings} drift notice(s))")
    else:
        print(f"Result: {issues} issue(s) found")
    return 0 if issues == 0 else 1
