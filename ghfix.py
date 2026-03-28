#!/usr/bin/env python3
"""
GitHub Repo Cleanup Tool
========================
Analyzes your GitHub repos and helps you:
  1. Identify & archive stale repos
  2. Identify & delete old forks
  3. Bulk-add topics (tags)
  4. Transfer repos to organizations
  5. Star your most active repos

Requires: gh CLI (authenticated)
"""

import json
import subprocess
import sys
from datetime import datetime, timezone
from collections import defaultdict

# ── Helpers ──────────────────────────────────────────────────────────────────

BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
MAGENTA = "\033[95m"
RESET = "\033[0m"

def run_gh(args, check=True):
    """Run a gh CLI command and return stdout."""
    result = subprocess.run(
        ["gh"] + args,
        capture_output=True, text=True
    )
    if check and result.returncode != 0:
        print(f"{RED}gh error:{RESET} {result.stderr.strip()}")
        return None
    return result.stdout.strip()

def ago(iso_date):
    """Return a human-readable 'X ago' string."""
    if not iso_date:
        return "never"
    dt = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
    delta = datetime.now(timezone.utc) - dt
    days = delta.days
    if days < 1:
        return "today"
    if days < 30:
        return f"{days}d ago"
    if days < 365:
        return f"{days // 30}mo ago"
    return f"{days // 365}y ago"

def days_since(iso_date):
    if not iso_date:
        return 9999
    dt = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - dt).days

def prompt_confirm(msg):
    try:
        return input(f"{msg} [y/N] ").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        print()
        return False

def prompt_choice(msg, options):
    """Prompt user to pick from a list. Returns list of selected indices."""
    print(msg)
    for i, opt in enumerate(options):
        print(f"  {CYAN}{i + 1}{RESET}) {opt}")
    print(f"  {DIM}Enter numbers separated by commas, 'a' for all, or 'q' to skip{RESET}")
    try:
        choice = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return []
    if choice.lower() == "q" or choice == "":
        return []
    if choice.lower() == "a":
        return list(range(len(options)))
    try:
        return [int(x.strip()) - 1 for x in choice.split(",") if 0 < int(x.strip()) <= len(options)]
    except ValueError:
        print(f"{RED}Invalid input.{RESET}")
        return []


# ── Fetch repos ──────────────────────────────────────────────────────────────

def fetch_repos(username):
    print(f"\n{BOLD}Fetching repos for {username}...{RESET}")
    raw = run_gh([
        "repo", "list", username,
        "--limit", "500",
        "--json", "name,isFork,isArchived,pushedAt,createdAt,description,repositoryTopics,stargazerCount,url,owner,visibility",
    ])
    if not raw:
        print(f"{RED}Failed to fetch repos. Make sure 'gh auth login' is done.{RESET}")
        sys.exit(1)
    repos = json.loads(raw)
    print(f"  Found {GREEN}{len(repos)}{RESET} repositories.\n")
    return repos


# ── Analysis ─────────────────────────────────────────────────────────────────

def analyze(repos):
    """Categorize repos and return analysis dict."""
    stale_days = 365  # no push in 1+ year
    fork_stale_days = 180  # forks not pushed in 6 months

    categories = {
        "stale": [],         # not pushed in 1+ year, not archived, not fork
        "old_forks": [],     # forks not pushed in 6+ months
        "no_topics": [],     # repos with no topics that are active
        "already_archived": [],
        "active": [],
    }

    for r in repos:
        topics = [t["name"] for t in r.get("repositoryTopics", [])] if r.get("repositoryTopics") else []
        r["_topics"] = topics
        r["_days"] = days_since(r.get("pushedAt"))
        r["_ago"] = ago(r.get("pushedAt"))

        if r.get("isArchived"):
            categories["already_archived"].append(r)
        elif r.get("isFork") and r["_days"] > fork_stale_days:
            categories["old_forks"].append(r)
        elif not r.get("isFork") and r["_days"] > stale_days:
            categories["stale"].append(r)
        else:
            categories["active"].append(r)
            if not topics:
                categories["no_topics"].append(r)

    # sort stale/old_forks by age descending
    categories["stale"].sort(key=lambda r: -r["_days"])
    categories["old_forks"].sort(key=lambda r: -r["_days"])
    categories["active"].sort(key=lambda r: r["_days"])

    return categories


# ── Display ──────────────────────────────────────────────────────────────────

def show_dashboard(cats, total):
    print(f"{BOLD}{'=' * 60}{RESET}")
    print(f"{BOLD}  GITHUB REPO CLEANUP DASHBOARD{RESET}")
    print(f"{BOLD}{'=' * 60}{RESET}")
    print(f"  Total repos:        {BOLD}{total}{RESET}")
    print(f"  Already archived:   {DIM}{len(cats['already_archived'])}{RESET}")
    print(f"  Active:             {GREEN}{len(cats['active'])}{RESET}")
    print(f"  Stale (>1yr):       {YELLOW}{len(cats['stale'])}{RESET}  {DIM}candidates to archive{RESET}")
    print(f"  Old forks (>6mo):   {RED}{len(cats['old_forks'])}{RESET}  {DIM}candidates to delete{RESET}")
    print(f"  Missing topics:     {MAGENTA}{len(cats['no_topics'])}{RESET}  {DIM}among active repos{RESET}")
    print(f"{BOLD}{'=' * 60}{RESET}\n")


def repo_line(r, show_owner=False):
    name = f"{r['owner']['login']}/{r['name']}" if show_owner else r["name"]
    vis = f" {DIM}[private]{RESET}" if r.get("visibility") == "PRIVATE" else ""
    topics = f" {DIM}[{', '.join(r['_topics'])}]{RESET}" if r["_topics"] else ""
    desc = f" {DIM}- {r['description'][:50]}{RESET}" if r.get("description") else ""
    return f"{name}{vis}  {DIM}pushed {r['_ago']}{RESET}{topics}{desc}"


# ── Actions ──────────────────────────────────────────────────────────────────

def action_archive(cats):
    repos = cats["stale"]
    if not repos:
        print(f"{GREEN}No stale repos to archive!{RESET}\n")
        return
    print(f"\n{BOLD}{YELLOW}STALE REPOS (no push in 1+ year) — candidates to archive:{RESET}\n")
    options = [repo_line(r) for r in repos]
    selected = prompt_choice("Select repos to archive:", options)
    if not selected:
        return
    for i in selected:
        r = repos[i]
        full = f"{r['owner']['login']}/{r['name']}"
        print(f"  Archiving {BOLD}{full}{RESET}...", end=" ")
        out = run_gh(["repo", "archive", full, "--yes"], check=False)
        if out is not None:
            print(f"{GREEN}done{RESET}")
        else:
            print(f"{RED}failed{RESET}")


def action_delete_forks(cats):
    repos = cats["old_forks"]
    if not repos:
        print(f"{GREEN}No old forks to clean up!{RESET}\n")
        return
    print(f"\n{BOLD}{RED}OLD FORKS (no push in 6+ months) — candidates to delete:{RESET}\n")
    options = [repo_line(r) for r in repos]
    selected = prompt_choice("Select forks to delete:", options)
    if not selected:
        return
    print(f"\n  {RED}{BOLD}WARNING: Deleting repos is PERMANENT and cannot be undone.{RESET}")
    if not prompt_confirm(f"  Are you sure you want to delete {len(selected)} fork(s)?"):
        print("  Cancelled.")
        return
    for i in selected:
        r = repos[i]
        full = f"{r['owner']['login']}/{r['name']}"
        print(f"  Deleting {BOLD}{full}{RESET}...", end=" ")
        out = run_gh(["repo", "delete", full, "--yes"], check=False)
        if out is not None:
            print(f"{GREEN}done{RESET}")
        else:
            print(f"{RED}failed{RESET}")


def action_add_topics(cats):
    repos = cats["no_topics"]
    if not repos:
        print(f"{GREEN}All active repos already have topics!{RESET}\n")
        return
    print(f"\n{BOLD}{MAGENTA}ACTIVE REPOS WITHOUT TOPICS:{RESET}\n")
    suggested_topics = ["work", "personal", "side-project", "fork", "legacy", "tool", "library", "experiment", "learning"]
    print(f"  {DIM}Suggested topics: {', '.join(suggested_topics)}{RESET}\n")

    for r in repos:
        full = f"{r['owner']['login']}/{r['name']}"
        desc = f" — {r['description'][:60]}" if r.get("description") else ""
        print(f"  {BOLD}{full}{RESET}{desc}  {DIM}(pushed {r['_ago']}){RESET}")
        try:
            topics_input = input(f"    Topics (comma-separated, Enter to skip): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Stopped.")
            return
        if not topics_input:
            continue
        topics = [t.strip().lower().replace(" ", "-") for t in topics_input.split(",") if t.strip()]
        for topic in topics:
            run_gh(["repo", "edit", full, "--add-topic", topic], check=False)
        print(f"    {GREEN}Added: {', '.join(topics)}{RESET}")


def action_transfer(cats, username):
    all_non_archived = cats["active"] + cats["stale"]
    owned = [r for r in all_non_archived if r["owner"]["login"] == username and not r.get("isFork")]
    if not owned:
        print(f"{GREEN}No repos to transfer.{RESET}\n")
        return
    print(f"\n{BOLD}{CYAN}TRANSFER REPOS TO AN ORGANIZATION:{RESET}")
    try:
        org = input(f"  Target organization name (or Enter to skip): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if not org:
        return
    print(f"\n  Repos owned by {BOLD}{username}{RESET}:\n")
    options = [repo_line(r) for r in owned]
    selected = prompt_choice("Select repos to transfer:", options)
    if not selected:
        return
    if not prompt_confirm(f"  Transfer {len(selected)} repo(s) to {BOLD}{org}{RESET}?"):
        print("  Cancelled.")
        return
    for i in selected:
        r = owned[i]
        full = f"{r['owner']['login']}/{r['name']}"
        print(f"  Transferring {BOLD}{full}{RESET} → {org}...", end=" ")
        out = run_gh(["repo", "rename", "--repo", full, f"{r['name']}",  "-R", f"{org}/{r['name']}"], check=False)
        # gh doesn't have a direct transfer command, use the API
        out = run_gh([
            "api", "-X", "POST", f"/repos/{full}/transfer",
            "-f", f"new_owner={org}",
        ], check=False)
        if out is not None:
            print(f"{GREEN}done{RESET}")
        else:
            print(f"{RED}failed{RESET}")


def action_star_active(cats, username):
    active = [r for r in cats["active"] if not r.get("isFork")]
    if not active:
        print(f"{GREEN}No active repos to star.{RESET}\n")
        return
    # Show top 10 most recently pushed
    top = active[:15]
    print(f"\n{BOLD}MOST ACTIVE REPOS — star your favorites:{RESET}\n")
    options = [repo_line(r) for r in top]
    selected = prompt_choice("Select repos to star:", options)
    if not selected:
        return
    for i in selected:
        r = top[i]
        full = f"{r['owner']['login']}/{r['name']}"
        print(f"  Starring {BOLD}{full}{RESET}...", end=" ")
        out = run_gh(["api", "-X", "PUT", f"/user/starred/{full}"], check=False)
        if out is not None:
            print(f"{GREEN}done{RESET}")
        else:
            print(f"{RED}failed{RESET}")


def action_overview(cats):
    """Show a detailed list of all repos grouped by category."""
    for label, key, color in [
        ("ACTIVE", "active", GREEN),
        ("STALE (>1yr no push)", "stale", YELLOW),
        ("OLD FORKS (>6mo)", "old_forks", RED),
        ("ALREADY ARCHIVED", "already_archived", DIM),
    ]:
        repos = cats[key]
        print(f"\n{BOLD}{color}── {label} ({len(repos)}) ──{RESET}")
        if not repos:
            print(f"  {DIM}(none){RESET}")
        for r in repos[:30]:
            print(f"  {repo_line(r)}")
        if len(repos) > 30:
            print(f"  {DIM}... and {len(repos) - 30} more{RESET}")
    print()


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    print(f"""
{BOLD}{CYAN}╔══════════════════════════════════════════════════╗
║        GitHub Repo Cleanup Tool                  ║
║   Based on: Managing Many GitHub Repositories    ║
╚══════════════════════════════════════════════════╝{RESET}
""")

    # Get username
    username = run_gh(["api", "/user", "--jq", ".login"])
    if not username:
        print(f"{RED}Could not determine GitHub username. Run 'gh auth login' first.{RESET}")
        sys.exit(1)
    print(f"  Logged in as: {BOLD}{username}{RESET}")

    repos = fetch_repos(username)
    cats = analyze(repos)
    show_dashboard(cats, len(repos))

    menu = [
        ("View detailed repo breakdown", lambda: action_overview(cats)),
        ("Archive stale repos (>1yr inactive)", lambda: action_archive(cats)),
        ("Delete old forks (>6mo inactive)", lambda: action_delete_forks(cats)),
        ("Add topics to untagged repos", lambda: action_add_topics(cats)),
        ("Transfer repos to an organization", lambda: action_transfer(cats, username)),
        ("Star your most active repos", lambda: action_star_active(cats, username)),
        ("Refresh data", None),  # sentinel
        ("Quit", None),
    ]

    while True:
        print(f"{BOLD}What would you like to do?{RESET}")
        for i, (label, _) in enumerate(menu):
            print(f"  {CYAN}{i + 1}{RESET}) {label}")
        try:
            choice = input(f"\n{BOLD}>{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{DIM}Bye!{RESET}")
            break
        if not choice.isdigit() or not (1 <= int(choice) <= len(menu)):
            print(f"{RED}Invalid choice.{RESET}\n")
            continue

        idx = int(choice) - 1
        if idx == len(menu) - 1:  # Quit
            print(f"{DIM}Bye!{RESET}")
            break
        elif idx == len(menu) - 2:  # Refresh
            repos = fetch_repos(username)
            cats = analyze(repos)
            show_dashboard(cats, len(repos))
        else:
            menu[idx][1]()
            print()


if __name__ == "__main__":
    main()
