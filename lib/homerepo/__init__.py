"""HomeRepo — zero-dependency personal AI control plane package."""

from .asks import parse_all_ask_ids, parse_open_asks
from .cli import build_parser, main
from .config import (
    DEFAULT_DATA_DIR,
    REPO_ROOT,
    TEMPLATES_DIR,
    VERSION,
    load_config,
    load_descriptions_map,
    parse_code_roots,
    resolve_aliases,
    resolve_data_dir,
)
from .doctor import (
    check_agent_skill_links,
    check_global_gitignore,
    check_launchagents_drift,
    check_public_hygiene,
    check_repo_secret_hygiene,
    check_ssh_drift,
    run_doctor,
    scan_text_for_secrets,
)
from .hosts import find_hosts_for_project, parse_hosts_md
from .render import is_active_project, render_asks_md, render_projects_md
from .router import route_all, route_projects, scan_system_docs, score_host, score_project, score_system_doc
from .scanner import load_index_cache, resolve_target_repo, save_index_cache, scan_projects
from .setup import run_setup
from .tidy import build_tidy_report, format_tidy_report
from .utils import (
    atomic_write_text,
    clean_markdown_line,
    extract_summary,
    find_first,
    first_meaningful_line,
    read_package_description,
    read_state_full,
    read_state_snippet,
    sh_git,
)

__all__ = [
    "DEFAULT_DATA_DIR",
    "REPO_ROOT",
    "TEMPLATES_DIR",
    "VERSION",
    "atomic_write_text",
    "build_parser",
    "build_tidy_report",
    "check_agent_skill_links",
    "check_global_gitignore",
    "check_launchagents_drift",
    "check_public_hygiene",
    "check_repo_secret_hygiene",
    "check_ssh_drift",
    "clean_markdown_line",
    "extract_summary",
    "find_first",
    "find_hosts_for_project",
    "first_meaningful_line",
    "format_tidy_report",
    "is_active_project",
    "load_config",
    "load_descriptions_map",
    "load_index_cache",
    "main",
    "parse_all_ask_ids",
    "parse_code_roots",
    "parse_hosts_md",
    "parse_open_asks",
    "read_package_description",
    "read_state_full",
    "read_state_snippet",
    "render_asks_md",
    "render_projects_md",
    "resolve_aliases",
    "resolve_data_dir",
    "resolve_target_repo",
    "route_all",
    "route_projects",
    "run_doctor",
    "run_setup",
    "save_index_cache",
    "scan_projects",
    "scan_system_docs",
    "scan_text_for_secrets",
    "score_host",
    "score_project",
    "score_system_doc",
    "sh_git",
]
