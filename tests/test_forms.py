import re

import pytest
from playwright.sync_api import sync_playwright

from job_agent.forms import OWN_WORDS, answer_for, fill, form_url, has_form, launch

PROFILE = {
    "contact": {"first_name": "Test", "last_name": "Person", "email": "t@example.com", "phone": "+358 1"},
    "links": {"LinkedIn": "https://linkedin.com/in/test", "GitHub": "https://github.com/test"},
    "extra_fields": {"Most Recent Employer": "Acme"},
}
FORM = """<form onsubmit="window.submitted = true; return false">
<label>First Name*<input id=first required></label><label>Email*<input id=email type=email required></label>
<label>LinkedIn Profile*<input id=li required></label><label>Phone<input id=phone value="already here"></label>
<label>Country*<input id=country role=combobox required></label>
<label>Are you legally authorized to work in this country?*<input id=auth required></label>
<label>Salary Expectation*<input id=salary required></label>
<label>I accept the privacy notice<input id=privacy type=checkbox required></label>
<label>Name<input id=trap style="display:none"></label>
<label>Attach<input id=resume type=file></label><label>Attach<input id=cover_letter type=file></label>
<button id=send>Submit</button></form>"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        try:
            instance = launch(playwright, headless=True)
        except RuntimeError as error:
            pytest.skip(str(error))
        yield instance
        instance.close()


@pytest.fixture
def setup(browser, tmp_path):
    resume, letter = tmp_path / "resume.pdf", tmp_path / "cover-letter.txt"
    resume.write_bytes(b"%PDF-1.4")
    letter.write_text("Dear team", encoding="utf-8")
    page = browser.new_page()
    page.set_content(FORM)
    yield page, {**PROFILE, "resume": str(resume)}, letter
    page.close()


def files(page, selector):
    return page.eval_on_selector(selector, "e => e.files.length")


def test_fills_routine_fields_and_never_submits(setup):
    page, profile, letter = setup
    result = fill(page, profile, letter)
    assert page.input_value("#first") == "Test"
    assert page.input_value("#email") == "t@example.com"
    assert page.input_value("#phone") == "already here"
    assert files(page, "#resume") == files(page, "#cover_letter") == 1
    for untouched in ("#auth", "#salary", "#country", "#trap"):
        assert page.input_value(untouched) == ""
    assert not page.is_checked("#privacy")
    assert page.evaluate("window.submitted") is None
    assert {"Salary Expectation", "I accept the privacy notice", "Country"} <= set(result.todo)


def test_teamtailor_style_labels_and_letter_text(setup):
    page, profile, letter = setup
    page.set_content("""<label for=a>First name*<br>Required</label><input id=a>
        <label for=b>Cover letter</label><textarea id=b></textarea>
        <label for=c>Where are you based?*<br>Required</label><textarea id=c></textarea>""")
    result = fill(page, profile, letter)
    assert page.input_value("#a") == "Test" and page.input_value("#b") == "Dear team"
    assert result.todo == ["Where are you based?"]


def test_filling_again_does_not_upload_again(setup):
    page, profile, letter = setup
    uploaded = set()
    fill(page, profile, letter, uploaded=uploaded)
    page.set_content(FORM)  # like a site that clears the field after an upload
    fill(page, profile, letter, uploaded=uploaded)
    assert files(page, "#resume") == files(page, "#cover_letter") == 0


def test_only_application_forms_are_filled_automatically(setup):
    page, _, _ = setup
    assert has_form(page)
    page.set_content("<label>Email<input type=email></label><button>Subscribe</button>")
    assert not has_form(page)


def test_preview_enters_nothing(setup):
    page, profile, letter = setup
    assert fill(page, profile, letter, preview=True).filled
    assert page.input_value("#first") == "" and files(page, "#resume") == 0


def test_unfinished_letter_is_held_back(setup):
    page, profile, letter = setup
    letter.write_text("Dear team [ADD: reason]", encoding="utf-8")
    assert "Cover letter" in fill(page, profile, letter).todo
    assert files(page, "#cover_letter") == 0


def test_own_words_rule_holds_back_letter(setup):
    page, profile, letter = setup
    page.set_content("<p>I agree to use only my own words.</p>" + FORM)
    assert fill(page, profile, letter).own_words
    assert files(page, "#cover_letter") == 0


@pytest.mark.parametrize("label, expected", [
    ("Full name ✱", "Test Person"), ("Email Address *", "t@example.com"), ("Most Recent Employer*", "Acme"),
    ("Please share the link to your LinkedIn profile page", "https://linkedin.com/in/test"),
    ("Did you find this job on LinkedIn?", None), ("Name of your manager", None), ("Notice period", None),
])
def test_answer_for(label, expected):
    assert answer_for(label, PROFILE) == expected


def test_form_url():
    assert form_url("https://jobs.ashbyhq.com/a/1") == "https://jobs.ashbyhq.com/a/1/application"
    assert form_url("https://jobs.lever.co/a/1?x=2") == "https://jobs.lever.co/a/1/apply"
    assert form_url("https://x.teamtailor.com/jobs/1-dev") == "https://x.teamtailor.com/jobs/1-dev/applications/new"
    assert form_url("https://example.com/job?id=1") == "https://example.com/job?id=1"


@pytest.mark.parametrize("text, rule", [
    ("I agree to use only my own words", True), ("Please do not use ChatGPT", True),
    ("Write this without the help of AI tools", True),
    ("If you do not wish AI to be used in the evaluation of your application, contact us", False),
])
def test_own_words_detection(text, rule):
    assert bool(re.search(OWN_WORDS, text, re.I)) is rule
