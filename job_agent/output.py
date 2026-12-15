"""Write application drafts and the HTML job list."""
from __future__ import annotations

import re
from datetime import date
from html import escape
from pathlib import Path

from .match import Match
from .sources import Job


def pick_evidence(match: Match, profile: dict, limit: int = 2) -> list[dict]:
    wanted = set(match.skills)
    ranked = sorted(profile["evidence"], key=lambda e: len(wanted & set(e["skills"])), reverse=True)
    return ranked[:limit]


def cover_letter(job: Job, match: Match, profile: dict) -> str:
    evidence = " ".join(e["text"].strip() for e in pick_evidence(match, profile))
    skills = match.skills[:5]
    overlap = ""
    if len(skills) > 1:
        overlap = f"\n\nYour posting mentions {', '.join(skills[:-1])} and {skills[-1]}, all of which I have worked with."
    links = "\n".join(f"{name}: {url}" for name, url in profile["links"].items())
    return f"""Dear {job.company.title() if job.company.islower() else job.company} hiring team,

I am applying for the {job.title} position. My background: {profile['headline']}, based in {profile['location']}.

{evidence}{overlap}

[ADD: one or two sentences on why you want to work at this company]

I would welcome the chance to discuss the role.

Kind regards,
{profile['name']}
{links}
"""


def write_draft(job: Job, match: Match, profile: dict, root: Path) -> Path:
    # Short folder names stay below the Windows 260-character path limit.
    slug = re.sub(r"[^a-z0-9]+", "-", job.company.lower())[:20].strip("-") or "job"
    folder = root / f"{slug}-{job.id}"
    folder.mkdir(parents=True, exist_ok=True)
    letter = folder / "cover-letter.txt"
    if not letter.exists():  # never overwrite the user's edits
        letter.write_text(cover_letter(job, match, profile), encoding="utf-8")
    bullets = lambda items: "\n".join(f"- {i}" for i in items) or "- none"
    (folder / "application.md").write_text(f"""# {job.title} - {job.company}

- Apply: {job.url}
- Location: {job.location or 'Remote'}
- Match: {match.score}/100

## Check before applying
{bullets(match.warnings)}

## Put these first on the resume
{bullets(e['label'] for e in pick_evidence(match, profile, 3))}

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
        badge = "<b>NEW TODAY</b><br>" if row.get("first_seen") == date.today().isoformat() else ""
        cards.append(f"""<tr><td class="score">{match.score}</td><td><a href="{link}" target="_blank" rel="noopener">{escape(job.title)}</a>
<div>{escape(job.company)} · {escape(job.location or 'Remote')} · {escape(job.posted or 'date unknown')}</div>
<div class="ok">{escape('; '.join(match.reasons))}</div><div class="warn">{escape('; '.join(match.warnings))}</div>
<div>Skills: {escape(', '.join(match.skills) or 'none found')}</div></td><td>{badge}{escape(row['status'])}<br><code>{row['id']}</code></td></tr>""")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Job matches</title><style>body{{font:15px/1.5 system-ui;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1d2733}}
table{{width:100%;border-collapse:collapse}}td{{padding:.8rem;border-top:1px solid #dde3ea;vertical-align:top}}
a{{font-weight:600;color:#1552a8}}.score{{font-size:1.4rem;font-weight:700}}.ok{{color:#226b3a}}.warn{{color:#93520a}}</style>
<h1>Job matches ({len(rows)})</h1><table>{''.join(cards)}</table></html>""", encoding="utf-8")
