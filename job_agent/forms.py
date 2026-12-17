"""Fill in routine fields on an application form. Nothing here clicks a button or submits a form."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Frame, Page, Playwright

FORM_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com")  # forms other sites commonly embed
OWN_WORDS = (r"own words|AI[- ]generated|(?:do not|don't|without|refrain from)\s+(?:the\s+)?"
             r"(?:us(?:e|ing)|rely(?:ing)? on|help|assistance)\b[^.\n]{0,40}\b(?:AI|ChatGPT|LLMs?)\b")
PLACEHOLDER = "[ADD:"

READ_FIELD = """e => ({
  tag: e.tagName.toLowerCase(), type: (e.type || '').toLowerCase(),
  key: `${e.id} ${e.name}`, role: e.getAttribute('role') || '',
  label: (e.labels && e.labels.length ? e.labels[0].innerText : '') || e.getAttribute('aria-label') || e.placeholder || '',
  required: e.required || e.getAttribute('aria-required') === 'true',
  group: e.closest('fieldset')?.querySelector('legend, label')?.innerText || '',
  done: e.type === 'file' ? e.files.length > 0 : ['checkbox', 'radio'].includes(e.type) ? e.checked : !!e.value
})"""


@dataclass
class Result:
    filled: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)
    own_words: bool = False


def form_url(url: str) -> str:
    """Link straight to the form where the job board has a separate page for it."""
    host, base = urlsplit(url).hostname or "", url.split("?")[0].rstrip("/")
    if host == "jobs.ashbyhq.com" and not base.endswith("/application"):
        return base + "/application"
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and not base.endswith("/apply"):
        return base + "/apply"
    teamtailor = host.endswith(".teamtailor.com") or host.startswith("careers.")
    if teamtailor and re.search(r"/jobs/\d+-[^/]+$", base):
        return base + "/applications/new"
    return url


def tidy(label: str) -> str:
    label = re.sub(r"\n\s*required\s*$", "", label, flags=re.I)  # a note some forms put under the label
    return re.sub(r"\s+", " ", re.sub(r"[*✱]|\((?:required|optional)\)", " ", label, flags=re.I)).strip()


def answer_for(label: str, profile: dict) -> str | None:
    """Return the profile value for a routine question, or None when a person should answer."""
    text, contact, links = tidy(label).lower(), profile.get("contact") or {}, profile.get("links") or {}
    first, last = contact.get("first_name") or "", contact.get("last_name") or ""
    rules = (
        (r"(legal |preferred )?(first|given) name(\(s\))?", first),
        (r"(legal )?(last|family) name|surname", last),
        (r"(your |full |legal )*name", f"{first} {last}".strip()),
        (r"(confirm )?(your )?e-?mail( address)?", contact.get("email")),
        (r"(mobile |your )?(phone|telephone|mobile)( number)?", contact.get("phone")),
        (r"[^?]{0,40}\blinkedin\b[^?]{0,30}", links.get("LinkedIn")),
        (r"[^?]{0,30}\bgithub\b[^?]{0,20}", links.get("GitHub")),
    )
    for pattern, value in rules:
        if re.fullmatch(pattern, text):
            return str(value) if value else None
    extra = {name.lower(): value for name, value in (profile.get("extra_fields") or {}).items()}
    return str(extra[text]) if extra.get(text) else None


def form_frames(page: Page) -> list[Frame]:
    """The page itself plus embedded forms from known job boards, never other embedded sites."""
    def known(url: str) -> bool:
        host = urlsplit(url).hostname or ""
        return any(host == h or host.endswith("." + h) for h in FORM_HOSTS)
    return [page.main_frame] + [f for f in page.frames if f != page.main_frame and known(f.url)]


def fill(page: Page, profile: dict, letter: Path | None = None, preview: bool = False,
         uploaded: set[str] | None = None) -> Result:
    """Fill empty routine fields and list the rest. With preview=True nothing is entered.

    `uploaded` remembers attached files between calls, because many sites clear the field after an upload.
    """
    uploaded = set() if uploaded is None else uploaded
    result, resume_used = Result(), False
    frames = form_frames(page)
    result.own_words = any(re.search(OWN_WORDS, f.locator("body").inner_text(), re.I) for f in frames)
    usable_letter = None
    if letter and letter.exists() and not result.own_words:
        usable_letter = letter if PLACEHOLDER not in letter.read_text(encoding="utf-8") else None
    resume = Path(profile["resume"]) if profile.get("resume") else None

    def remember(items: list[str], text: str) -> None:
        if text and text not in items:
            items.append(text)

    for frame in frames:
        for element in frame.locator("input, textarea, select").element_handles():
            info = element.evaluate(READ_FIELD)
            label, kind = tidy(info["label"]), info["type"]
            info["required"] = info["required"] or bool(re.search(r"[*✱]|\n\s*required\s*$", info["label"], re.I))
            if info["done"] or kind in ("hidden", "submit", "button", "image", "reset", "password", "search"):
                continue
            if kind == "file":
                about = f"{info['key']} {label}".lower()
                path, name = None, label
                if "cover" in about:
                    path, name = usable_letter, "Cover letter"
                elif re.search(r"resume|résumé|\bcv\b", about) and not resume_used:
                    path, name = resume, "Resume"
                if name in uploaded:
                    resume_used = resume_used or name == "Resume"
                    remember(result.todo, f"{name}: already uploaded, check that it is still listed on the form")
                elif path and path.exists():
                    if not preview:
                        element.set_input_files(str(path))
                        uploaded.add(name)
                    resume_used = resume_used or name == "Resume"
                    remember(result.filled, f"{name}: {path.name}")
                elif info["required"] or name in ("Resume", "Cover letter"):
                    remember(result.todo, name)
                continue
            if not element.is_visible():
                continue
            value = None
            if info["tag"] in ("input", "textarea") and kind not in ("checkbox", "radio") and info["role"] != "combobox":
                value = answer_for(label, profile)
                if info["tag"] == "textarea" and label.lower() == "cover letter" and usable_letter:
                    value = usable_letter.read_text(encoding="utf-8")
            if value:
                try:
                    if not preview:
                        element.fill(value)
                    remember(result.filled, f"{label}: {value if len(value) < 100 else 'your drafted text'}")
                    continue
                except BrowserError:
                    pass  # fall through and leave it to the person
            if kind in ("checkbox", "radio"):
                remember(result.todo, tidy(info["group"]) or label)
            elif info["required"] or label.lower() == "cover letter" or info["role"] == "combobox" or info["tag"] == "select":
                remember(result.todo, label)
    return result


def launch(playwright: Playwright, headless: bool = False):
    """Use the Edge or Chrome already on the computer, in a clean session with no saved logins."""
    for channel in ("msedge", "chrome", None):
        try:
            return playwright.chromium.launch(channel=channel, headless=headless)
        except BrowserError:
            continue
    raise RuntimeError("No browser found. Install Edge or Chrome, or run: python -m playwright install chromium")


def has_form(page: Page) -> bool:
    """True when the page asks for an email address and a resume, so it is an application form."""
    fields = [element.evaluate(READ_FIELD) for frame in form_frames(page)
              for element in frame.locator("input").element_handles()]
    email = any(re.search(r"e-?mail", f"{f['key']} {f['label']}", re.I) for f in fields)
    return email and any(f["type"] == "file" for f in fields)


def describe(result: Result, preview: bool) -> None:
    print("\nWould fill:" if preview else "\nFilled:")
    print("\n".join(f"  + {item}" for item in result.filled) or "  nothing on this page")
    print("\nLeft for you (answer these in the browser):")
    print("\n".join(f"  - {item[:140]}" for item in result.todo) or "  nothing found, but check the whole form")
    if result.own_words:
        print("\nWARNING: this page mentions AI use or 'own words'. Read its rules and write your answers "
              "yourself. The drafted cover letter was not used.")


def assist(url: str, profile: dict, letter: Path | None, preview: bool = False) -> bool:
    """Open the form and fill it when asked. Returns True if the person says they submitted it."""
    from playwright.sync_api import sync_playwright

    if urlsplit(url).scheme != "https":
        raise RuntimeError("Only secure https:// application pages are supported.")
    if not preview:
        print("\nSTEP 3 of 3: Opening a new Edge or Chrome window. This can take up to a minute...")
    uploaded: set[str] = set()
    with sync_playwright() as playwright:
        browser = launch(playwright, headless=preview)
        context = browser.new_context(no_viewport=True) if not preview else browser.new_context()
        try:
            page = context.new_page()
            page.goto(form_url(url), timeout=60_000)
            page.wait_for_timeout(3000)  # forms are drawn after the page loads
            if preview:
                describe(fill(page, profile, letter, preview=True), True)
                return False
            page.bring_to_front()
            print("The window is open. If you cannot see it, look for the Edge or Chrome icon on the taskbar.")
            opened, current = urlsplit(form_url(url)).hostname, urlsplit(page.url)
            # The person agreed to share details with this job's site, so fill it only if we are still there.
            if current.scheme == "https" and current.hostname == opened and has_form(page):
                describe(fill(page, profile, letter, uploaded=uploaded), False)
                print("\nNOW: in the browser, answer the remaining questions, check everything and press Submit.")
            else:
                print("\nThe form is not on this page. Click Apply in the browser until you see it, then type fill here.")
            print("Keep this black window open until you have finished.")
            while True:
                page.wait_for_timeout(200)  # notice tabs opened meanwhile
                if not context.pages:
                    return input("The browser was closed. Did you submit the application? (yes/no) ").strip().lower() == "yes"
                page = context.pages[-1]
                site = urlsplit(page.url)
                answer = input(f"\nCurrent site: {site.hostname}\nWhen you have sent it, type submitted (or fill to fill in this page, quit to stop): ").strip().lower()
                if answer == "submitted":
                    return True
                if answer == "quit":
                    return False
                if answer != "fill":
                    print("Nothing was entered. Only fill, submitted and quit work here. "
                          "Answer the form's questions in the browser window.")
                else:
                    page.wait_for_timeout(200)
                    current = urlsplit(page.url) if not page.is_closed() else None
                    if current is None or (current.scheme, current.hostname) != ("https", site.hostname):
                        print("The page changed or is not secure. Check the site name and try again.")
                        continue
                    describe(fill(page, profile, letter, uploaded=uploaded), False)
        finally:
            browser.close()
