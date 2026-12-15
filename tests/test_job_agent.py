from datetime import date

import pytest

from job_agent.match import Match, evaluate, has, required_years
from job_agent.output import cover_letter, write_draft, write_report
from job_agent.sources import Job, clean, iso_date
from job_agent.store import Store

TODAY = date(2026, 12, 15)
PROFILE = {
    "name": "Test Person", "location": "Helsinki, Finland", "headline": "Developer", "links": {},
    "years_experience": 1, "home_country": "Finland", "languages": ["English"], "max_age_days": 45,
    "roles": {"software engineer": 22, "pega": 30}, "entry_roles": {"ai": 26},
    "skills": ["Python", "Java"], "answers": {"Right to work": "CHECK"},
    "evidence": [{"label": "API", "skills": ["Python"], "text": "I built a Python API."}],
}


def job(title="Junior Software Engineer", location="Helsinki", text="We use Python.", **extra):
    return Job("Acme", title, location, "https://example.com/1", text, "manual", "2026-12-14", **extra)


def check(*args, **kwargs):
    return evaluate(job(*args, **kwargs), PROFILE, TODAY)


@pytest.mark.parametrize("kwargs, reason", [
    ({"title": "Senior Software Engineer"}, "too senior"),
    ({"title": "Software Engineer 3, Kubernetes"}, "too senior"),
    ({"title": "Software Engineer II"}, "too senior"),
    ({"title": "AI Strategist"}, "different role"),
    ({"location": "London"}, "outside EU"),
    ({"location": "Remote - US", "remote": True}, "outside EU"),
    ({"title": "Software Engineer", "text": "4 + years working on codebases"}, "too much experience required"),
])
def test_filters(kwargs, reason):
    assert check(**kwargs) == reason


def test_old_posting_is_filtered():
    old = job()
    old.posted = "2026-09-01"
    assert evaluate(old, PROFILE, TODAY) == "too old"


def test_entry_titles_accept_broader_roles():
    assert isinstance(check("Associate AI Solution Consultant"), Match)


def test_home_based_worldwide_is_remote():
    assert "remote" in check(location="Home based - Worldwide").reasons


def test_language_requirement_lowers_score():
    result = check(text="We use Python. Fluent German is required.")
    assert "may require German" in result.warnings
    assert result.score < check().score


@pytest.mark.parametrize("text, years", [
    ("3+ years building services", 3), ("~3–5 years in security", 3), ("2 to 5 years of experience", 2),
    ("at least 2 years of C++", 2), ("up to 60 days per year", None), ("7 billion images a year", None),
])
def test_required_years(text, years):
    assert required_years(text) == years


def test_terms_match_whole_words():
    assert not has("Java", "JavaScript")
    assert not has("Go", "go to market")
    assert has("C++", "modern C++ code")


def test_source_helpers():
    assert clean("&lt;p&gt;A &amp;amp; B&lt;/p&gt;") == "A & B"
    assert iso_date(1797350122) == iso_date(1797350122000) == "2026-12-15"


def test_status_survives_refresh_and_closed_jobs_are_hidden():
    store, posting = Store(":memory:"), job()
    assert store.save(posting, Match(50))
    store.set_status(posting.id, "skipped")
    assert not store.save(posting, Match(60))
    assert store.get(posting.id)["status"] == "skipped"
    other = job("Pega Developer")
    store.save(other, Match(50))
    store.close_missing({"manual"}, set())
    assert [r["id"] for r in store.rows()] == [posting.id]


def test_draft_uses_only_profile_facts_and_keeps_edits(tmp_path):
    match = check()
    assert "I built a Python API." in cover_letter(job(), match, PROFILE)
    folder = write_draft(job(), match, PROFILE, tmp_path)
    (folder / "cover-letter.txt").write_text("edited", encoding="utf-8")
    write_draft(job(), match, PROFILE, tmp_path)
    assert (folder / "cover-letter.txt").read_text(encoding="utf-8") == "edited"


def test_report_marks_todays_jobs(tmp_path):
    for seen, marked in ((date.today().isoformat(), True), ("2020-01-01", False)):
        row = {"id": "1", "job": job(), "match": Match(1), "status": "new", "first_seen": seen}
        write_report([row], tmp_path / "r.html")
        assert ("NEW TODAY" in (tmp_path / "r.html").read_text(encoding="utf-8")) is marked


def test_report_escapes_untrusted_text(tmp_path):
    bad = job("<script>alert(1)</script>")
    bad.url = "javascript:alert(1)"
    write_report([{"id": "1", "job": bad, "match": Match(1), "status": "new"}], tmp_path / "r.html")
    page = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert "<script>" not in page and "javascript:" not in page
