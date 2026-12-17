"""Write application drafts and the HTML job list."""
from __future__ import annotations

import re
from datetime import date
from html import escape
from pathlib import Path

from .match import Match
from .sources import Job


def pick_evidence(match: Match, profile: dict, limit: int = 2, kind: str = "") -> list[dict]:
    """Prefer experience written for this kind of job (its "for" list), then shared skills."""
    wanted = set(match.skills)
    ranked = sorted(profile["evidence"], key=lambda e: len(wanted & set(e["skills"])) + 4 * (kind in e.get("for", [])),
                    reverse=True)
    return ranked[:limit]


KINDS = (  # first match wins; each kind has its own motivation in the profile
    ("integration", r"pega|low-code|process automation|\brpa\b"),
    ("ai", r"\bai\b|machine learning|\bml\b|\bllm|genai|agentic"),
    ("data", r"\bdata\b|analyst"),
    ("security", r"security|penetration"),
    ("support", r"support"),
    ("integration", r"integration|consultant|solutions?"),
)
VAGUE_SKILLS = {"API", "Agile", "GitHub"}  # true, but they say little in a letter
LETTER_WORDS = {"LLM": "large language models", "REST": "REST APIs", "Low-code": "low-code development",
                "Machine Learning": "machine learning", "Deep Learning": "deep learning",
                "Generative AI": "generative AI", "Unit Testing": "unit testing"}
# Job boards often give only a lower-case short name.
COMPANY_NAMES = {"iceye": "ICEYE", "upcloud": "UpCloud", "elevenlabs": "ElevenLabs", "isaraerospace": "Isar Aerospace",
                 "n26": "N26", "hellofresh": "HelloFresh", "mongodb": "MongoDB", "gitlab": "GitLab", "sumup": "SumUp",
                 "jetbrains": "JetBrains", "deepl": "DeepL", "openai": "OpenAI", "iqm": "IQM", "relex": "RELEX",
                 "smartlyio": "Smartly", "vismafinland": "Visma", "nightingalehealth": "Nightingale Health",
                 "columbiaroad": "Columbia Road", "knowitfinland": "Knowit", "twodayfinland": "twoday",
                 "black-forest-labs": "Black Forest Labs", "langdock": "Langdock", "hcompany": "H Company",
                 "wundermanthompson": "Wunderman Thompson", "vmlenterprisesolutions": "VML Enterprise Solutions"}


def job_kind(title: str) -> str:
    return next((kind for kind, pattern in KINDS if re.search(pattern, title, re.I)), "software")


def tidy_title(title: str) -> str:
    """Drop markers such as (m/w/d) and - H/F from a job title."""
    title = re.sub(r"\((?=[^)]*/)[a-z/\s*]{3,12}\)|\(all genders\)|\s-\s[HF]/[HF]\b", "", title, flags=re.I)
    return re.sub(r"\s+", " ", title).strip(" -")


def cover_letter(job: Job, match: Match, profile: dict) -> str:
    """Build a letter for this role from facts and motivations written in the profile."""
    plain = job.company.isalpha() and job.company.islower()
    company = COMPANY_NAMES.get(job.company.lower(), job.company.capitalize() if plain else job.company)
    kind = job_kind(job.title)
    contact = profile.get("contact") or {}
    name = f"{contact.get('first_name') or ''} {contact.get('last_name') or ''}".strip() or profile["name"]
    intro = profile.get("introduction") or f"My background: {profile['headline']}, based in {profile['location']}."
    skills = [LETTER_WORDS.get(skill, skill) for skill in match.skills if skill not in VAGUE_SKILLS][:4]
    motivation = (profile.get("motivations") or {}).get(kind, "")
    if len(skills) > 1:
        motivation += (f" Your ad mentions {', '.join(skills[:-1])} and {skills[-1]}, "
                       "which I have used in my work, studies or projects.")
    paragraphs = [
        f"Dear {company} hiring team,",
        f"I am applying for the {tidy_title(job.title)} position. {intro.strip()}",
        *(item["text"].strip() for item in pick_evidence(match, profile, kind=kind)),
        motivation.strip(),
        "Thank you for considering my application. I would be happy to tell you more about my work.",
        "\n".join(["Kind regards,", name, *(f"{label}: {url}" for label, url in profile["links"].items())]),
    ]
    return "\n\n".join(filter(None, paragraphs)) + "\n"


def draft_folder(job: Job) -> str:
    # Short folder names stay below the Windows 260-character path limit.
    slug = re.sub(r"[^a-z0-9]+", "-", job.company.lower())[:20].strip("-") or "job"
    return f"{slug}-{job.id}"


def write_draft(job: Job, match: Match, profile: dict, root: Path) -> Path:
    folder = root / draft_folder(job)
    folder.mkdir(parents=True, exist_ok=True)
    letter = folder / "cover-letter.txt"
    # Never overwrite the user's edits, but replace old drafts that still have an unfilled placeholder.
    if not letter.exists() or "[ADD:" in letter.read_text(encoding="utf-8"):
        letter.write_text(cover_letter(job, match, profile), encoding="utf-8")
    bullets = lambda items: "\n".join(f"- {i}" for i in items) or "- none"
    (folder / "application.md").write_text(f"""# {job.title} - {job.company}

- Apply: {job.url}
- Location: {job.location or 'Remote'}
- Match: {match.score}/100

## Check before applying
{bullets(match.warnings)}

## Put these first on the resume
{bullets(e['label'] for e in pick_evidence(match, profile, 3, job_kind(job.title)))}

## Matching skills to make visible
{bullets(match.skills)}

## In the ad but not on your resume
Only add one of these if you really have used it.
{bullets(match.gaps)}

## Form answers
{bullets(f'{q}: {a}' for q, a in profile['answers'].items())}
""", encoding="utf-8")
    return folder


def write_report(rows: list[dict], path: Path) -> None:
    cards, previous = [], None
    for row in rows:
        if row["match"].home != previous:
            previous = row["match"].home
            heading = "Preferred country" if previous else "Rest of Europe and remote"
            cards.append(f'<tr><td colspan="3"><h2>{heading}</h2></td></tr>')
        job, match = row["job"], row["match"]
        link = escape(job.url, quote=True) if job.url.startswith(("https://", "http://")) else "#"
        saved = f"drafts/{draft_folder(job)}/cover-letter.txt"
        letter = f'<div><a href="{saved}" target="_blank">Read cover letter</a></div>' if (path.parent / saved).exists() else ""
        badge = "<b>NEW TODAY</b><br>" if row.get("first_seen") == date.today().isoformat() else ""
        cards.append(f"""<tr><td class="score">{match.score}</td><td><a href="{link}" target="_blank" rel="noopener">{escape(job.title)}</a>
<div>{escape(job.company)} · {escape(job.location or 'Remote')} · {escape(job.posted or 'date unknown')}</div>
<div class="ok">{escape('; '.join(match.reasons))}</div><div class="warn">{escape('; '.join(match.warnings))}</div>
<div>Skills: {escape(', '.join(match.skills) or 'none found')}</div>{letter}</td><td>{badge}{escape(row['status'])}<br><code>{row['id']}</code></td></tr>""")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Job matches</title><style>body{{font:15px/1.5 system-ui;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1d2733}}
table{{width:100%;border-collapse:collapse}}td{{padding:.8rem;border-top:1px solid #dde3ea;vertical-align:top}}
a{{font-weight:600;color:#1552a8}}.score{{font-size:1.4rem;font-weight:700}}.ok{{color:#226b3a}}.warn{{color:#93520a}}</style>
<h1>Job matches ({len(rows)})</h1><table>{''.join(cards)}</table></html>""", encoding="utf-8")
