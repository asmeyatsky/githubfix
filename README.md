# GitHub Repo Cleanup Tool

Interactive CLI tool that helps you manage 250+ GitHub repositories by analyzing and organizing them.

## Features

- **Dashboard** — See a breakdown of your repos by status (active, stale, archived, old forks, untagged)
- **Archive stale repos** — Bulk-archive repos with no push in 1+ year
- **Delete old forks** — Identify and remove forks untouched for 6+ months
- **Add topics** — Tag untagged repos for easier search and filtering
- **Transfer to orgs** — Move repos to GitHub Organizations
- **Star active repos** — Star your most-used repos so they surface on your dashboard

## Requirements

- Python 3.8+
- [GitHub CLI (`gh`)](https://cli.github.com/) — authenticated via `gh auth login`

## Usage

```bash
python3 ghfix.py
```

The tool fetches your repos, displays a summary dashboard, and presents an interactive menu to take action. All destructive operations require explicit confirmation.
