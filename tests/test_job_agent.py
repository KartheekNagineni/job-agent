from datetime import date

import pytest

from job_agent import sources
from job_agent.__main__ import choose
from job_agent.match import Match, evaluate, has, languages_required, required_years
from job_agent.output import cover_letter, job_kind, tidy_title, write_draft, write_report
from job_agent.sources import Job, clean, iso_date
from job_agent.store import Store

TODAY = date(2026, 12, 15)
PROFILE = {
    "name": "Test Person", "location": "Helsinki, Finland", "headline": "Developer", "links": {},
    "min_score": 45, "home_min_score": 35, "home_max_age_days": 450, "years_experience": 1, "home_country": "Finland", "languages": ["English"], "max_age_days": 45,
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
    old = job(location="Berlin")
    old.posted = "2026-09-01"
    assert evaluate(old, PROFILE, TODAY) == "too old"


def test_old_posting_in_preferred_country_is_kept_with_a_warning():
    old = job()
    old.posted = "2026-09-01"
    assert any("still open" in warning for warning in evaluate(old, PROFILE, TODAY).warnings)


def test_entry_titles_accept_broader_roles():
    assert isinstance(check("Associate AI Solution Consultant"), Match)


def test_home_based_worldwide_is_remote():
    assert "remote" in check(location="Home based - Worldwide").reasons


def test_jobs_needing_another_language_are_filtered():
    french = "We use Python. Excellent communication skills and fluency in English and French is a must."
    assert check(text=french) == "needs a language you do not speak"
    assert check("Junior Software Engineer (German speaker)") == "needs a language you do not speak"
    assert isinstance(evaluate(job(text=french), {**PROFILE, "languages": ["English", "French"]}, TODAY), Match)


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


@pytest.mark.parametrize("text, languages", [
    ("Fluent Finnish and English", {"Finnish"}), ("Finnish language skills", {"Finnish"}),
    ("Fluent in English or German", set()), ("Fluent German or French", {"German", "French"}),
    ("Ideally fluent Finnish, on top of English", set()), ("Excellent English skills", set()),
    ("The Finnish Security Service, if you start working for a customer", set()),
    ("Finnish skills are a plus", set()), ("We serve Finnish customers", set()),
])
def test_languages_required(text, languages):
    assert languages_required(text) == languages


def test_preferred_country_is_listed_first():
    store, abroad, home = Store(":memory:"), job("Pega Developer", "Berlin"), job()
    store.save(abroad, Match(90))
    store.save(home, evaluate(home, PROFILE, TODAY))
    assert [r["id"] for r in store.rows()] == [home.id, abroad.id]


def test_picker_shows_new_jobs_first_and_skips(monkeypatch, capsys):
    store, old, new = Store(":memory:"), job("Pega Developer"), job()
    store.save(old, Match(90))
    store.save(new, Match(50))
    store.db.execute("UPDATE jobs SET first_seen='2020-01-01' WHERE id=?", (old.id,))
    answers = iter(["9", "skip 1", "1"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert choose(store) == old.id
    assert store.get(new.id)["status"] == "skipped"
    assert "NEW TODAY (1)" in capsys.readouterr().out


def test_teamtailor_feed(monkeypatch):
    feed = b"""<rss xmlns:tt="https://teamtailor.com/locations"><channel><item><title>AI Engineer</title>
    <description>&lt;p&gt;Python&lt;/p&gt;</description><pubDate>Mon, 07 Dec 2026 16:41:23 +0200</pubDate>
    <link>https://x.teamtailor.com/jobs/1</link><remoteStatus>hybrid</remoteStatus><tt:locations><tt:location>
    <tt:city>Helsinki</tt:city><tt:country>Finland</tt:country></tt:location></tt:locations></item></channel></rss>"""

    class Response:
        content = feed

        def raise_for_status(self):
            pass

    monkeypatch.setattr(sources.requests, "get", lambda *args, **kwargs: Response())
    [found] = sources.teamtailor("x")
    assert (found.title, found.location, found.description, found.posted, found.remote) == (
        "AI Engineer", "Helsinki, Finland", "Python", "2026-12-07", False)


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


def test_letter_is_complete_and_suits_the_role():
    profile = {**PROFILE, "introduction": "I am a student.", "motivations": {"security": "I like security."},
               "evidence": [*PROFILE["evidence"], {"label": "Lab", "skills": [], "for": ["security"], "text": "I tested a lab."}]}
    letter = cover_letter(job("Security Engineer (m/w/d)"), Match(50, skills=["Python", "LLM", "API"]), profile)
    assert "the Security Engineer position. I am a student." in letter and "I like security." in letter
    assert letter.index("I tested a lab.") < letter.index("I built a Python API.")
    assert "Python and large language models" in letter and "[" not in letter


def test_old_placeholder_draft_is_replaced(tmp_path):
    folder = write_draft(job(), check(), PROFILE, tmp_path)
    (folder / "cover-letter.txt").write_text("Hello [ADD: reason]", encoding="utf-8")
    write_draft(job(), check(), PROFILE, tmp_path)
    assert "Dear Acme" in (folder / "cover-letter.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("title, kind, shown", [
    ("AI Developer (m/w/d)", "ai", "AI Developer"), ("Consultant Data Analyst - F/H", "data", "Consultant Data Analyst"),
    ("Pega Developer", "integration", "Pega Developer"), ("Software Engineer (Python)", "software", "Software Engineer (Python)"),
])
def test_job_titles(title, kind, shown):
    assert (job_kind(title), tidy_title(title)) == (kind, shown)


def test_daily_run_happens_once_a_day(tmp_path, monkeypatch):
    from job_agent import __main__ as cli
    monkeypatch.setattr(cli, "DONE", tmp_path / "last_daily.txt")
    assert not cli.ran_today()
    cli.DONE.write_text("2020-01-01", encoding="utf-8")
    assert not cli.ran_today()
    cli.DONE.write_text(date.today().isoformat(), encoding="utf-8")
    assert cli.ran_today()


def test_vague_trainee_title_is_judged_by_the_ad():
    text = "Python and Java skills. Tell us in your own words why you want to join."
    match = evaluate(job("Summer Trainee, Science", text=text), PROFILE, TODAY)
    assert match.home and "trainee using Python and Java" in match.reasons[0]
    assert any("own words" in warning for warning in match.warnings)
    assert evaluate(job("Summer Trainee, Marketing", text="Use Python."), PROFILE, TODAY) == "different role"
    assert evaluate(job("Summer Trainee, Science", "Berlin", text), PROFILE, TODAY) == "different role"
