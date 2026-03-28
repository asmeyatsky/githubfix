#!/usr/bin/env python3
"""
GitHub Repo Cleanup — Web UI
Wraps the same `gh` CLI calls as ghfix.py in a browser-friendly interface.

Usage:
    python3 app.py          # opens http://localhost:5111
"""

import json
import subprocess
import sys
import webbrowser
import threading
from datetime import datetime, timezone
from flask import Flask, render_template, jsonify, request

app = Flask(__name__)

# ── gh CLI helpers ──────────────────────────────────────────────────────────

def run_gh(args):
    result = subprocess.run(["gh"] + args, capture_output=True, text=True)
    if result.returncode != 0:
        return None, result.stderr.strip()
    return result.stdout.strip(), None


def get_username():
    out, err = run_gh(["api", "/user", "--jq", ".login"])
    return out


def fetch_orgs():
    out, err = run_gh(["api", "/user/orgs", "--jq", ".[].login"])
    if not out:
        return []
    return out.strip().splitlines()


def _list_repos(owner):
    out, err = run_gh([
        "repo", "list", owner,
        "--limit", "500",
        "--json", "name,isFork,isArchived,pushedAt,createdAt,description,repositoryTopics,stargazerCount,url,owner,visibility",
    ])
    if not out:
        return []
    return json.loads(out)


def fetch_repos(username):
    repos = _list_repos(username)
    seen = {r["url"] for r in repos}
    for org in fetch_orgs():
        for r in _list_repos(org):
            if r["url"] not in seen:
                repos.append(r)
                seen.add(r["url"])
    return repos


def days_since(iso_date):
    if not iso_date:
        return 9999
    dt = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - dt).days


def ago(iso_date):
    if not iso_date:
        return "never"
    days = days_since(iso_date)
    if days < 1:
        return "today"
    if days < 30:
        return f"{days}d ago"
    if days < 365:
        return f"{days // 30}mo ago"
    return f"{days // 365}y ago"


def analyze(repos):
    categories = {
        "stale": [],
        "old_forks": [],
        "no_topics": [],
        "already_archived": [],
        "active": [],
    }
    for r in repos:
        topics = [t["name"] for t in r.get("repositoryTopics", [])] if r.get("repositoryTopics") else []
        r["topics"] = topics
        r["days_inactive"] = days_since(r.get("pushedAt"))
        r["pushed_ago"] = ago(r.get("pushedAt"))
        r["full_name"] = f"{r['owner']['login']}/{r['name']}"

        if r.get("isArchived"):
            categories["already_archived"].append(r)
        elif r.get("isFork") and r["days_inactive"] > 180:
            categories["old_forks"].append(r)
        elif not r.get("isFork") and r["days_inactive"] > 365:
            categories["stale"].append(r)
        else:
            categories["active"].append(r)
            if not topics:
                categories["no_topics"].append(r)

    categories["stale"].sort(key=lambda r: -r["days_inactive"])
    categories["old_forks"].sort(key=lambda r: -r["days_inactive"])
    categories["active"].sort(key=lambda r: r["days_inactive"])
    return categories


# ── Cache ───────────────────────────────────────────────────────────────────

_cache = {"username": None, "repos": [], "categories": {}, "orgs": []}


def refresh_data():
    _cache["username"] = get_username()
    if not _cache["username"]:
        return False
    _cache["orgs"] = fetch_orgs()
    _cache["repos"] = fetch_repos(_cache["username"])
    _cache["categories"] = analyze(_cache["repos"])
    return True


# ── Routes ──────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    if not _cache["username"]:
        if not refresh_data():
            return "Could not authenticate. Run <code>gh auth login</code> first.", 500
    return render_template("index.html")


@app.route("/api/data")
def api_data():
    if not _cache["username"]:
        refresh_data()
    cats = _cache["categories"]
    return jsonify({
        "username": _cache["username"],
        "orgs": _cache["orgs"],
        "total": len(_cache["repos"]),
        "counts": {k: len(v) for k, v in cats.items()},
        "stale": cats.get("stale", []),
        "old_forks": cats.get("old_forks", []),
        "no_topics": cats.get("no_topics", []),
        "active": cats.get("active", []),
        "already_archived": cats.get("already_archived", []),
    })


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    ok = refresh_data()
    if not ok:
        return jsonify({"error": "Auth failed"}), 500
    return jsonify({"ok": True})


@app.route("/api/orgs")
def api_orgs():
    """Always fetch fresh orgs from GitHub."""
    orgs = fetch_orgs()
    _cache["orgs"] = orgs
    return jsonify({"orgs": orgs})


@app.route("/api/archive", methods=["POST"])
def api_archive():
    repos = request.json.get("repos", [])
    results = []
    for full_name in repos:
        _, err = run_gh(["repo", "archive", full_name, "--yes"])
        results.append({"repo": full_name, "ok": err is None, "error": err})
    refresh_data()
    return jsonify({"results": results})


@app.route("/api/delete", methods=["POST"])
def api_delete():
    repos = request.json.get("repos", [])
    results = []
    for full_name in repos:
        _, err = run_gh(["repo", "delete", full_name, "--yes"])
        results.append({"repo": full_name, "ok": err is None, "error": err})
    refresh_data()
    return jsonify({"results": results})


@app.route("/api/star", methods=["POST"])
def api_star():
    repos = request.json.get("repos", [])
    results = []
    for full_name in repos:
        _, err = run_gh(["api", "-X", "PUT", f"/user/starred/{full_name}"])
        results.append({"repo": full_name, "ok": err is None, "error": err})
    return jsonify({"results": results})


@app.route("/api/topics", methods=["POST"])
def api_topics():
    items = request.json.get("items", [])  # [{repo: "...", topics: ["a","b"]}, ...]
    results = []
    for item in items:
        full_name = item["repo"]
        for topic in item["topics"]:
            run_gh(["repo", "edit", full_name, "--add-topic", topic])
        results.append({"repo": full_name, "ok": True, "topics": item["topics"]})
    refresh_data()
    return jsonify({"results": results})


@app.route("/api/transfer", methods=["POST"])
def api_transfer():
    repos = request.json.get("repos", [])
    org = request.json.get("org", "")
    if not org:
        return jsonify({"error": "No org specified"}), 400
    results = []
    for full_name in repos:
        _, err = run_gh([
            "api", "-X", "POST", f"/repos/{full_name}/transfer",
            "-f", f"new_owner={org}",
        ])
        results.append({"repo": full_name, "ok": err is None, "error": err})
    refresh_data()
    return jsonify({"results": results})


# ── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Loading GitHub data...")
    if not refresh_data():
        print("ERROR: Could not authenticate. Run 'gh auth login' first.")
        sys.exit(1)
    print(f"Logged in as {_cache['username']} — {len(_cache['repos'])} repos loaded.")
    threading.Timer(1.0, lambda: webbrowser.open("http://localhost:5111")).start()
    print("Starting server at http://localhost:5111")
    app.run(port=5111, debug=False)
