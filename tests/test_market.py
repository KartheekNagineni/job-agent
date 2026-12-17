import subprocess
from datetime import date

import pytest

from job_agent.market import publish, summarise, write_market_report
from job_agent.sources import Job

DAY = date(2026, 12, 17)
JOBS = [
    Job("A", "Junior Software Developer", "Helsinki", "https://a", "Python and SQL", "x"),
    Job("A", "Junior Software Developer", "Helsinki", "https://a", "Python and SQL", "y"),  # duplicate
    Job("B", "Senior Data Engineer", "Berlin", "https://b", "Python", "x"),
    Job("C", "Software Engineer", "London", "https://c", "Go", "x"),
    Job("D", "Junior Accountant", "Helsinki", "https://d", "SQL", "x"),
]


def test_summary_counts():
    row, skills, entry_skills = summarise(JOBS, 1, DAY)
    assert (row["finland_tech"], row["finland_entry"], row["europe_tech"], row["europe_entry"]) == (1, 1, 2, 1)
    assert skills["Python"] == 2 and entry_skills["Python"] == 1


def test_same_day_is_replaced(tmp_path):
    for day in (date(2026, 12, 16), DAY, DAY):
        write_market_report(JOBS, 0, tmp_path / "reports", day)
    assert len((tmp_path / "reports" / "history.csv").read_text(encoding="utf-8").splitlines()) == 3


@pytest.fixture
def repo(tmp_path):
    def run(*args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or work, check=True, capture_output=True, text=True).stdout
    work = tmp_path / "work"
    work.mkdir()
    run("init", "-q", "--bare", "-b", "main", str(tmp_path / "remote.git"), cwd=tmp_path)
    run("init", "-q", "-b", "main")
    run("config", "user.name", "Test")
    run("config", "user.email", "t@example.com")
    (work / "code.py").write_text("1")
    run("add", ".")
    run("commit", "-qm", "Start")
    run("remote", "add", "origin", str(tmp_path / "remote.git"))
    run("push", "-q", "origin", "main")
    return work, run


def test_publish_pushes_only_reports(repo):
    work, run = repo
    write_market_report(JOBS, 0, work / "reports", DAY)
    (work / "code.py").write_text("unfinished")
    (work / "private.txt").write_text("secret")
    run("add", "private.txt")  # even a staged file must stay out
    assert publish(work, DAY) == "Report published."
    assert set(run("show", "--name-only", "--format=", "origin/main").split()) == {"reports/README.md", "reports/history.csv"}
    assert publish(work, DAY) == "Nothing new to publish."


def test_publish_stops_when_other_commits_wait(repo):
    work, run = repo
    (work / "code.py").write_text("2")
    run("commit", "-qam", "Not approved yet")
    write_market_report(JOBS, 0, work / "reports", DAY)
    assert "other commits" in publish(work, DAY)
    assert run("log", "--format=%s", "origin/main").strip() == "Start"
