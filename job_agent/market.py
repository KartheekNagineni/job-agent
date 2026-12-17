"""Daily summary of the tech job market, built from public ads. It contains totals only, no personal data."""
from __future__ import annotations

import csv
import os
import re
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

from .match import ENTRY, SENIOR, TECH, eu_places, has
from .sources import Job

TECH_TITLE = (r"software|developer|programmer|data (?:engineer|scientist|analyst|science)|machine learning|\bml\b|\bai\b|"
              r"devops|back[- ]?end|front[- ]?end|full[- ]?stack|cloud engineer|platform engineer|"
              r"security engineer|test automation|\bqa\b|web developer")
FIELDS = ["date", "ads_checked", "sources_failed", "finland_tech", "finland_entry", "europe_tech", "europe_entry"]


def summarise(jobs: list[Job], failed: int, today: date) -> tuple[dict, Counter, Counter]:
    """Return the day's totals, plus skill counts for all tech ads and for entry-level ones."""
    unique = {job.id: job for job in jobs}.values()
    row = dict.fromkeys(FIELDS, 0) | {"date": today.isoformat(), "ads_checked": len(jobs), "sources_failed": failed}
    skills, entry_skills = Counter(), Counter()
    for job in unique:
        places = eu_places(job.location)
        if not places or not re.search(TECH_TITLE, job.title, re.I):
            continue
        entry = bool(re.search(rf"\b({ENTRY})\b", job.title, re.I)) and not re.search(rf"\b({SENIOR})\b", job.title, re.I)
        found = [skill for skill in TECH if has(skill, job.description)]
        row["europe_tech"] += 1
        row["europe_entry"] += entry
        row["finland_tech"] += "Finland" in places
        row["finland_entry"] += entry and "Finland" in places
        skills.update(found)
        if entry:
            entry_skills.update(found)
    return row, skills, entry_skills


def update_history(row: dict, path: Path) -> list[dict]:
    """Add the day's totals, replacing an earlier run from the same day."""
    rows = []
    if path.exists():
        with path.open(encoding="utf-8", newline="") as file:
            rows = [old for old in csv.DictReader(file) if old["date"] != row["date"]]
    rows = sorted([*rows, {key: str(value) for key, value in row.items()}], key=lambda item: item["date"])
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return rows


def skill_table(counts: Counter, total: int, limit: int = 12) -> str:
    if not total:
        return "No ads today."
    lines = [f"| {skill} | {count} | {count / total:.0%} |" for skill, count in counts.most_common(limit)]
    return "\n".join(["| Skill | Ads | Share |", "|---|---:|---:|", *lines])


def write_market_report(jobs: list[Job], failed: int, folder: Path, today: date | None = None) -> Path:
    folder.mkdir(exist_ok=True)
    row, skills, entry_skills = summarise(jobs, failed, today or date.today())
    history = update_history(row, folder / "history.csv")
    trend = "\n".join(
        f"| {r['date']} | {r['finland_tech']} | {r['finland_entry']} | {r['europe_tech']} | {r['europe_entry']} |"
        for r in reversed(history[-14:]))
    path = folder / "README.md"
    path.write_text(f"""# Tech job market report: {row['date']}

*Generated automatically by [job-agent](../README.md) from public job ads.*

| | Tech jobs | Entry-level tech jobs |
|---|---:|---:|
| Finland | {row['finland_tech']} | {row['finland_entry']} |
| EU countries, including Finland | {row['europe_tech']} | {row['europe_entry']} |

## Skills in entry-level ads

{skill_table(entry_skills, row['europe_entry'])}

## Skills in all tech ads

{skill_table(skills, row['europe_tech'])}

## Last 14 reports

| Date | Finland | Finland, entry level | EU | EU, entry level |
|---|---:|---:|---:|---:|
{trend}

## How to read this

- It covers the employers in `companies.yaml` plus recent Arbeitnow ads, not the whole market.
- Adding employers changes the totals, so small changes are not always real trends.
- A job counts as entry level when its title says so, for example junior, graduate, trainee or intern.
- Skills are found by keyword, so an ad may mention a skill without requiring it.
- {row['ads_checked']:,} ads were checked. Sources that failed today: {row['sources_failed']}.
""", encoding="utf-8", newline="\n")
    return path


def git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    result = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8",
                            timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()[:300]}")
    return result.stdout.strip()


def publish(root: Path, today: date | None = None) -> str:
    """Commit and push the reports folder, and refuse if anything else would be published with it."""
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        return "Not published: this folder is not its own Git repository."
    if git(root, "branch", "--show-current") != "main":
        return "Not published: the main branch is not checked out."
    git(root, "fetch", "origin", "main")
    if git(root, "rev-list", "HEAD..origin/main"):
        return "Not published: GitHub has changes that are not on this computer."
    waiting = git(root, "log", "--name-only", "--format=", "origin/main..HEAD").splitlines()
    if any(name and not name.startswith("reports/") for name in waiting):
        return "Not published: other commits are waiting to be pushed by hand."
    git(root, "add", "--", "reports")
    if git(root, "status", "--porcelain", "--", "reports"):
        message = f"Automatic job market report for {(today or date.today()).isoformat()}"
        git(root, "commit", "-m", message, "--", "reports")
    elif not waiting:
        return "Nothing new to publish."
    git(root, "push", "origin", "main")
    return "Report published."
