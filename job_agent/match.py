"""Filter and score jobs with explainable rules."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .sources import Job

COUNTRIES = {
    "Finland": "finland helsinki espoo tampere turku oulu jyväskylä vantaa",
    "Germany": "germany deutschland berlin munich münchen hamburg cologne köln frankfurt stuttgart "
               "düsseldorf karlsruhe leipzig dresden heidelberg hannover nuremberg bonn",
    "Netherlands": "netherlands nederland amsterdam rotterdam utrecht eindhoven schiphol",
    "Sweden": "sweden stockholm gothenburg malmö", "Denmark": "denmark copenhagen aarhus",
    "Ireland": "ireland dublin cork galway", "France": "france paris lyon toulouse nantes lille",
    "Spain": "spain madrid barcelona valencia málaga", "Portugal": "portugal lisbon lisboa porto",
    "Italy": "italy milan milano rome turin", "Austria": "austria vienna wien graz",
    "Belgium": "belgium brussels antwerp ghent", "Estonia": "estonia tallinn tartu",
    "Latvia": "latvia riga", "Lithuania": "lithuania vilnius kaunas",
    "Poland": "poland warsaw krakow kraków wroclaw wrocław gdansk gdańsk poznan",
    "Czechia": "czechia czech prague brno", "Romania": "romania bucharest cluj",
    "Hungary": "hungary budapest", "Greece": "greece athens thessaloniki",
    "Bulgaria": "bulgaria sofia", "Croatia": "croatia zagreb", "Slovakia": "slovakia bratislava",
    "Slovenia": "slovenia ljubljana", "Luxembourg": "luxembourg", "Cyprus": "cyprus limassol nicosia",
    "Malta": "malta",
}
ENTRY = r"junior|jr|graduate|grad|intern|internship|trainee|entry[- ]level|working student|werkstudent\w*|" \
        r"associate|thesis|early careers?|new grad|praktikum|praktikant\w*"
SENIOR = r"senior|sr|staff|principal|lead|leader|head|manager|director|vp|chief|expert|distinguished|ii|iii|iv|[2-5]|intermediate|experienced"
LANGUAGES = "German|French|Dutch|Finnish|Swedish|Spanish|Italian|Portuguese|Polish|Danish|Czech"
TECH = ["AWS", "Azure", "GCP", "Kubernetes", "Terraform", "React", "TypeScript", "Node.js", "Go", "Golang", "Rust",
        "C++", "C#", "Kotlin", "Scala", "Spring", "PyTorch", "TensorFlow", "Spark", "Kafka", "Airflow",
        "dbt", "Snowflake", "LangChain", "RAG", "PostgreSQL", "MongoDB", "Redis", "CI/CD", "Pega",
        "Docker", "Python", "Java", "SQL", "Linux", "FastAPI", "Django", "JavaScript"]
FOREIGN_WORDS = r"\b(und|der|die|mit|für|wir|nous|vous|avec|pour|les|des|het|een|voor|och|att|para|nosotros|van|en|je|wij|jij|bij|ist|das|zu|du)\b"


@dataclass
class Match:
    score: int
    skills: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def has(term: str, text: str) -> bool:
    """Whole-term match, so Java does not match JavaScript. 'Go' stays case-sensitive."""
    flags = 0 if term == "Go" else re.I
    suffix = "s?" if term[-1].isalpha() and term != "Go" else ""
    return re.search(rf"(?<!\w){re.escape(term)}{suffix}(?![\w+#])", text, flags) is not None


def eu_places(location: str) -> list[str]:
    words = set(re.findall(r"\w+", location.lower()))
    return [country for country, names in COUNTRIES.items() if words & set(names.split())]


def required_years(text: str) -> int | None:
    """Highest minimum number of years of experience the ad asks for."""
    unit = r"\s*(?:years?|yrs)\b"
    text = re.sub(rf"(\d{{1,2}})\s*(?:-|–|to)\s*\d{{1,2}}\s*\+?(?={unit})", r"\1+", text, flags=re.I)  # 2-5 -> 2+
    patterns = (
        rf"(\d{{1,2}})\s*\+{unit}",                                         # 3+ years
        rf"(?:at least|minimum(?: of)?)\s*(\d{{1,2}}){unit}",                 # at least 3 years
        rf"(\d{{1,2}}){unit}(?=[^.\n]{{0,60}}experience)",                     # 3 years of experience
    )
    years = [int(n) for pattern in patterns for n in re.findall(pattern, text, re.I)]
    years = [n for n in years if n <= 15]
    return max(years) if years else None


def evaluate(job: Job, profile: dict, today: date | None = None) -> Match | str:
    """Return a Match, or a short reason why the job was filtered out."""
    today = today or date.today()
    title, text = job.title, job.description
    entry = re.search(rf"\b({ENTRY})\b", title, re.I)
    accepted = dict(profile["roles"])
    if entry:  # broader words are only safe when the title is clearly entry level
        accepted.update(profile.get("entry_roles") or {})
    roles = [(points, name) for name, points in accepted.items() if has(name, title)]
    if not roles:
        return "different role"
    pega = has("Pega", title)
    if re.search(rf"\b({SENIOR})\b", title, re.I) or (not pega and has("architect", title)):
        return "too senior"

    age = None
    if job.posted:
        age = max(0, (today - date.fromisoformat(job.posted)).days)
        if age > profile["max_age_days"]:
            return "too old"

    places = eu_places(job.location)
    remote = job.remote or re.search(r"remote|home[- ]based", job.location, re.I) is not None
    region = re.search(r"\b(europe|european|eu|emea|worldwide|anywhere|global)\b", job.location, re.I)
    unspecified = remote and not re.sub(r"(?i)remote|\W", "", job.location)
    if not places and not (remote and (region or unspecified)):
        return "outside EU"
    if len(re.findall(FOREIGN_WORDS, text, re.I)) > len(text.split()) * 0.06:
        return "ad not in English"

    years = required_years(text)
    if years is not None and years > profile["years_experience"] + 1 and not entry:
        return "too much experience required"

    result = Match(0)
    points, role = max(roles)
    result.score += points
    result.reasons.append(f"role: {role}")

    result.skills = [s for s in profile["skills"] if has(s, f"{title}\n{text}")]
    result.gaps = [t for t in TECH if has(t, text) and not any(t.lower() == s.lower() for s in profile["skills"])]
    result.score += min(30, 4 * len(result.skills))
    for tech in result.gaps:
        if has(tech, title):
            result.score -= 15
            result.warnings.append(f"{tech} is central to the job but not on your resume")

    if entry:
        result.score += 25
        result.reasons.append("entry-level title")
    elif years is not None:
        result.score += 18
        result.reasons.append(f"asks for {years}+ years")
    else:
        result.score += 5
        result.warnings.append("experience level not stated")

    if profile["home_country"] in places:
        result.score += 10
        result.reasons.append(f"in {profile['home_country']}")
    elif remote:
        result.score += 8
        result.reasons.append("remote")
        if places:
            result.warnings.append("remote may be limited to " + ", ".join(places))
        elif unspecified:
            result.warnings.append("remote region not stated")
    else:
        result.score += 4
        result.warnings.append("may need relocation and local work permission")

    if age is not None and age <= 14:
        result.score += 5 if age <= 7 else 3
        result.reasons.append(f"posted {age} days ago")

    spoken = {name.lower() for name in profile["languages"]}
    level = r"fluent|fluency|native|proficien\w+|business[- ]level|B2|C1|C2"
    needed = {
        (a or b).capitalize()
        for a, b in re.findall(
            rf"(?:{level})[^.\n]{{0,40}}\b({LANGUAGES})\b|\b({LANGUAGES})\b[^.\n]{{0,25}}(?:{level})", text, re.I)
    }
    needed |= {name.capitalize() for name in re.findall(rf"\b({LANGUAGES})\b", title, re.I)}
    for language in sorted(needed):
        if language.lower() not in spoken:
            result.score -= 15
            result.warnings.append(f"may require {language}")
    if re.search(r"currently enrolled|enrolled (?:student|at|in)", text, re.I):
        result.reasons.append("open to enrolled students")
    if re.search(r"\bph\.?d\b", title, re.I):
        result.score -= 20
        result.warnings.append("aimed at PhD candidates")
    result.score = max(0, min(100, result.score))
    return result
