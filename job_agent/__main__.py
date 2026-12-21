"""Command line: python -m job_agent {search,daily,list,draft,apply,status,add}"""
from __future__ import annotations

import argparse
import os
import re
import sys
import traceback
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import yaml

from .market import publish, write_market_report
from .match import evaluate
from .output import write_draft, write_report
from .sources import Job, fetch_all
from .store import STATUSES, Store

ROOT = Path(__file__).resolve().parent.parent
DONE = ROOT / "data" / "last_daily.txt"  # date of the last complete daily run


def load(name: str) -> dict:
    path = ROOT / name
    if not path.exists():
        sys.exit(f"{name} is missing. Copy profile.example.yaml to profile.yaml and fill it in.")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def search(store: Store, profile: dict) -> tuple[int, list[Job], int, int]:
    """Update the saved jobs. Returns the new matches, all ads, and how many sources failed and worked."""
    jobs, succeeded, errors = fetch_all(load("companies.yaml"))
    best, rejected = {}, Counter()
    for job in jobs:
        match = evaluate(job, profile)
        if isinstance(match, str):
            rejected[match] += 1
        elif match.score < profile["home_min_score" if match.home else "min_score"]:
            rejected["low score"] += 1
        elif job.id not in best or match.score > best[job.id][1].score:
            best[job.id] = (job, match)
    new = sum(store.save(job, match) for job, match in best.values())
    store.close_missing(succeeded, set(best))
    print(f"Checked {len(jobs)} postings: {len(best)} matches, {new} new.")
    print("Filtered out: " + ", ".join(f"{n} {why}" for why, n in rejected.most_common()))
    for error in errors:
        print(f"Could not check {error}", file=sys.stderr)
    return new, jobs, len(errors), len(succeeded)


def write_letters(store: Store, profile: dict) -> None:
    """Prepare a cover letter for every job that is still waiting."""
    for row in store.rows():
        if row["status"] in ("new", "drafted"):
            write_draft(row["job"], row["match"], profile, ROOT / "output" / "drafts")


def daily(store: Store, profile: dict) -> None:
    """Unattended search: log the outcome and open the list only when something is new."""
    report = ROOT / "output" / "jobs.html"
    new, jobs, failed, worked = search(store, profile)
    write_letters(store, profile)
    write_report(store.rows(), report)
    if new and hasattr(os, "startfile"):
        os.startfile(report)
    if failed > worked / 10:
        print("No market report: too many sources failed, perhaps no internet. Trying again within an hour.")
        return
    write_market_report(jobs, failed, ROOT / "reports")
    if profile.get("publish_reports"):
        result = publish(ROOT)
        print(result)
    else:
        print("Market report saved, not published (publish_reports is off).")
    if not profile.get("publish_reports") or not result.startswith("Not published"):
        DONE.write_text(date.today().isoformat(), encoding="utf-8")


def ran_today() -> bool:
    return DONE.exists() and DONE.read_text(encoding="utf-8").strip() == date.today().isoformat()


def log_output() -> None:
    """A scheduled run has no window, so send messages and errors to a log file."""
    path = ROOT / "data" / "daily.log"
    path.parent.mkdir(exist_ok=True)
    sys.stdout = sys.stderr = path.open("w", encoding="utf-8", buffering=1)
    print(f"Started {datetime.now():%Y-%m-%d %H:%M}")


def choose(store: Store, limit: int = 20) -> str | None:
    """Let the person pick a job by number: today's new jobs first, then the best of the rest."""
    today = date.today().isoformat()
    while True:
        waiting = [row for row in store.rows() if row["status"] in ("new", "drafted")]
        fresh = [row for row in waiting if row["first_seen"] == today]
        older = [row for row in waiting if row["first_seen"] != today]
        rows = fresh + older[:max(limit - len(fresh), 10)]
        print(f"\nNEW TODAY ({len(fresh)})" if fresh else "\nNo new jobs today.")
        for number, row in enumerate(rows, 1):
            if number == len(fresh) + 1:
                print("\nSTILL OPEN FROM EARLIER DAYS")
            print(f"{number:>3}. {row['job'].title.strip()} | {row['job'].company} | {row['job'].location[:45]}")
        print("\nTo hide a job you do not want, type skip and its number, for example: skip 2")
        answer = input("STEP 1 of 3: Type the number of the job and press Enter: ").strip()
        if not answer:
            print("No job chosen, so nothing was opened.")
            return None
        skip = re.fullmatch(r"skip\s+(\d+)", answer, re.I)
        number = int(skip[1]) if skip else int(answer) if answer.isdigit() else None
        if number is None and not answer.lower().startswith("skip"):
            return answer  # a job ID
        if number is None or not 1 <= number <= len(rows):
            print(f"Please type a number from 1 to {len(rows)}.")
        elif skip:
            store.set_status(rows[number - 1]["id"], "skipped")
            print(f"Hidden: {rows[number - 1]['job'].title.strip()}")
        else:
            return rows[number - 1]["id"]


def apply_to(store: Store, profile: dict, job_id: str, preview: bool) -> None:
    from .forms import BrowserError, assist  # only this command needs a browser

    row = store.get(job_id)
    contact = profile.get("contact") or {}
    missing = [f"contact: {name}" for name in ("first_name", "last_name", "email", "phone") if not contact.get(name)]
    if not profile.get("resume") or not Path(profile["resume"]).is_file():
        missing.append("resume (path to your PDF)")
    if missing:
        print("Missing in profile.yaml: " + ", ".join(missing))
        if not preview:
            sys.exit("Fill these in first.")
    if row["status"] not in ("new", "drafted") and not preview:
        sys.exit(f"This job is already marked {row['status']}.")
    letter = write_draft(row["job"], row["match"], profile, ROOT / "output" / "drafts") / "cover-letter.txt"
    if not preview:
        print(f"\nYOUR COVER LETTER FOR {row['job'].company.upper()}\n{'-' * 60}\n{letter.read_text(encoding='utf-8')}{'-' * 60}")
        print(f"To change it, edit and save this file first: {letter}")
        print("Next, the form opens and your name, email, phone, resume and letter are filled in. The company's\n"
              "site may receive these before you submit. Nothing is submitted for you.")
        if input("\nSTEP 2 of 3: Press Enter to continue, or type no to stop: ").strip().lower() in ("no", "n", "quit"):
            print("Stopped. Nothing was opened or sent.")
            return
    try:
        submitted = assist(row["job"].url, profile, letter, preview)
    except (BrowserError, RuntimeError) as error:
        sys.exit(f"The form could not be used: {error}")
    if submitted:
        store.set_status(job_id, "applied")
        print("Marked as applied.")


def show(rows: list[dict]) -> None:
    previous = None
    for row in rows:
        job, home = row["job"], row["match"].home
        if home != previous:
            print("\nPREFERRED COUNTRY" if home else "\nREST OF EUROPE AND REMOTE")
            previous = home
        print(f"{row['id']}  {row['score']:>3}  {row['status']:<9}  {job.title} | {job.company} | {job.location[:60]}")


def main() -> None:
    if sys.argv[1:2] == ["daily"]:
        if ran_today():  # the task repeats every hour in case the computer was asleep or offline
            return
        log_output()
    else:
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="job_agent", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("search", help="check all job boards and update the list")
    commands.add_parser("daily", help="scheduled search: writes data/daily.log, opens the list if jobs are new")
    listing = commands.add_parser("list", help="show saved jobs")
    listing.add_argument("--status", choices=STATUSES)
    commands.add_parser("draft", help="prepare an application").add_argument("id")
    apply = commands.add_parser("apply", help="open the form and fill in routine fields; you submit it")
    apply.add_argument("id", nargs="?", help="leave out to choose from a list")
    apply.add_argument("--preview", action="store_true", help="show what would be filled, entering nothing")
    status = commands.add_parser("status", help="record what happened with a job")
    status.add_argument("id")
    status.add_argument("value", choices=STATUSES)
    add = commands.add_parser("add", help="add a job by hand, e.g. one found on LinkedIn")
    for option in ("company", "title", "location", "url"):
        add.add_argument(f"--{option}", required=True)
    add.add_argument("--description", required=True, type=Path, help="text file with the job description")
    args = parser.parse_args()

    profile, store = load("profile.yaml"), Store(ROOT / "data" / "jobs.db")
    try:
        if args.command == "search":
            search(store, profile)
            write_letters(store, profile)
        elif args.command == "daily":
            daily(store, profile)
        elif args.command == "list":
            show(store.rows(args.status))
        elif args.command == "draft":
            row = store.get(args.id)
            print(f"Draft saved in {write_draft(row['job'], row['match'], profile, ROOT / 'output' / 'drafts')}")
            if row["status"] == "new":
                store.set_status(args.id, "drafted")
        elif args.command == "apply":
            job_id = args.id or choose(store)
            if job_id:
                apply_to(store, profile, job_id, args.preview)
        elif args.command == "status":
            store.set_status(args.id, args.value)
        elif args.command == "add":
            job = Job(args.company, args.title, args.location, args.url,
                      args.description.read_text(encoding="utf-8"), "manual", date.today().isoformat())
            match = evaluate(job, profile)
            if isinstance(match, str):
                sys.exit(f"Not added: {match}")
            store.save(job, match)
            print(f"Added {job.id} with score {match.score}")
    except KeyError as error:
        sys.exit(str(error.args[0]))
    write_report(store.rows(), ROOT / "output" / "jobs.html")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
