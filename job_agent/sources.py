"""Read postings from public job-board APIs. No login or scraping is involved."""
from __future__ import annotations

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests


@dataclass
class Job:
    company: str
    title: str
    location: str
    url: str
    description: str
    source: str
    posted: str = ""  # ISO date, empty when unknown
    remote: bool = False

    @property
    def id(self) -> str:
        """Same company and title means same job, so duplicates across boards merge."""
        key = "|".join(re.sub(r"\W+", " ", s.lower()).strip() for s in (self.company, self.title))
        return hashlib.sha256(key.encode()).hexdigest()[:8]


def clean(text: str | None) -> str:
    """Turn (possibly double-escaped) HTML into plain text."""
    text = html.unescape(html.unescape(text or ""))
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d|ul|ol)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def iso_date(value) -> str:
    """Accept ISO strings, epoch seconds and epoch milliseconds."""
    if not value:
        return ""
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, timezone.utc).date().isoformat()
    return str(value)[:10]


def get_json(url: str):
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response.json()


def greenhouse(board: str) -> list[Job]:
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
    return [
        Job(
            company=board, title=j["title"], location=(j.get("location") or {}).get("name") or "",
            url=j["absolute_url"], description=clean(j.get("content")), source=f"greenhouse:{board}",
            posted=iso_date(j.get("first_published") or j.get("updated_at")),
        )
        for j in data["jobs"]
    ]


def lever(board: str) -> list[Job]:
    jobs = []
    for j in get_json(f"https://api.lever.co/v0/postings/{board}?mode=json"):
        cats = j.get("categories") or {}
        places = cats.get("allLocations") or [cats.get("location") or ""]
        sections = [f"{s.get('text', '')}\n{clean(s.get('content'))}" for s in j.get("lists") or []]
        body = "\n".join([j.get("descriptionPlain") or "", *sections, j.get("additionalPlain") or ""])
        jobs.append(Job(
            company=board, title=j["text"], location="; ".join(places), url=j["hostedUrl"],
            description=body, source=f"lever:{board}", posted=iso_date(j.get("createdAt")),
            remote=j.get("workplaceType") == "remote",
        ))
    return jobs


def ashby(board: str) -> list[Job]:
    jobs = []
    for j in get_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")["jobs"]:
        if j.get("isListed") is False:
            continue
        places = [j.get("location") or ""]
        places += [s.get("location") or "" for s in j.get("secondaryLocations") or []]
        jobs.append(Job(
            company=board, title=j["title"], location="; ".join(filter(None, places)),
            url=j["jobUrl"], description=j.get("descriptionPlain") or clean(j.get("descriptionHtml")),
            source=f"ashby:{board}", posted=iso_date(j.get("publishedAt")),
            remote=bool(j.get("isRemote")),
        ))
    return jobs


def teamtailor(board: str) -> list[Job]:
    response = requests.get(f"https://{board}.teamtailor.com/jobs.rss", timeout=60)
    response.raise_for_status()
    jobs = []
    for item in ET.fromstring(response.content).iter("item"):
        places = []
        for place in item.iter("{https://teamtailor.com/locations}location"):
            parts = [place.findtext(f"{{https://teamtailor.com/locations}}{key}") for key in ("city", "country")]
            places.append(", ".join(filter(None, parts)))
        posted = item.findtext("pubDate")
        jobs.append(Job(
            company=board, title=(item.findtext("title") or "").strip(), location="; ".join(places),
            url=item.findtext("link") or "", description=clean(item.findtext("description")),
            source=f"teamtailor:{board}",
            posted=parsedate_to_datetime(posted).date().isoformat() if posted else "",
            remote=item.findtext("remoteStatus") == "fully",
        ))
    return jobs


def arbeitnow(page: int) -> list[Job]:
    data = get_json(f"https://www.arbeitnow.com/api/job-board-api?page={page}")
    return [
        Job(
            company=j["company_name"], title=j["title"], location=j.get("location") or "",
            url=j["url"], description=clean(j.get("description")), source="arbeitnow",
            posted=iso_date(j.get("created_at")), remote=bool(j.get("remote")),
        )
        for j in data["data"]
    ]


def fetch_all(config: dict) -> tuple[list[Job], set[str], list[str]]:
    """Return jobs, the sources that succeeded, and readable errors for those that did not."""
    tasks = [
        (f"{kind}:{board}", fetch, board)
        for kind, fetch in (("greenhouse", greenhouse), ("lever", lever), ("ashby", ashby),
                            ("teamtailor", teamtailor))
        for board in config.get(kind) or []
    ]
    tasks += [("arbeitnow", arbeitnow, p) for p in range(1, (config.get("arbeitnow_pages") or 0) + 1)]

    def attempt(task):
        name, fetch, arg = task
        try:
            return name, fetch(arg), None
        except (requests.RequestException, KeyError, TypeError, ValueError, ET.ParseError) as error:
            return name, [], f"{name}: {type(error).__name__}: {error}"

    jobs, succeeded, errors = [], set(), []
    with ThreadPoolExecutor(8) as pool:
        for name, found, error in pool.map(attempt, tasks):
            jobs += found
            errors.append(error) if error else succeeded.add(name)
    return jobs, succeeded, errors
