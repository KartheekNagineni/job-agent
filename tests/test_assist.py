import pytest

from job_agent import forms

PROFILE = {"contact": {"first_name": "Test", "last_name": "Person", "email": "t@example.com"}, "links": {}}
FORM = "<label>Email<input type=email></label><label>Resume<input type=file></label><button>Submit</button>"


@pytest.mark.parametrize("html, automatic", [(FORM, True), ("<a href=/form>Apply</a>", False)], ids=["form", "advert"])
def test_form_is_filled_without_typing_a_command(tmp_path, monkeypatch, capsys, html, automatic):
    """The whole last step against a stand-in page: nothing leaves this computer."""
    resume, letter, real_launch = tmp_path / "resume.pdf", tmp_path / "cover-letter.txt", forms.launch
    resume.write_bytes(b"%PDF-1.4")
    letter.write_text("Dear team", encoding="utf-8")

    def offline_browser(playwright, headless):
        browser = real_launch(playwright, headless=True)
        new_context = browser.new_context

        def context(**options):
            created = new_context(**options)
            created.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html"))
            return created
        browser.new_context = context
        return browser

    monkeypatch.setattr(forms, "launch", offline_browser)
    monkeypatch.setattr("builtins.input", lambda prompt: "submitted")
    assert forms.assist("https://jobs.example.com/1", {**PROFILE, "resume": str(resume)}, letter)
    shown = capsys.readouterr().out
    assert ("press Submit" in shown) is automatic and ("not on this page" in shown) is not automatic
