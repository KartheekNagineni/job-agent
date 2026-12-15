# Job Agent

A Python command-line agent that finds new job postings, ranks them against my profile and prepares
application drafts. It never submits an application: a person reviews and sends each one.

## How it works

1. **Find**: reads public job-board APIs (Greenhouse, Lever, Ashby, Arbeitnow) in parallel. One failing
   source does not stop the others.
2. **Filter**: removes unrelated, senior, old, non-EU and non-English postings.
3. **Rank**: scores the rest from 0 to 100 on role, skills, experience level, location and age. Every
   score comes with its reasons and warnings.
4. **Prepare**: writes a cover letter draft and a checklist, using only facts listed in the profile.
5. **Track**: stores jobs and application status in SQLite, merging duplicates and hiding closed jobs.

Matching uses explicit rules rather than an LLM, so results are free, repeatable and easy to test.

## Setup

```
pip install -r requirements.txt
copy profile.example.yaml profile.yaml
```

Edit `profile.yaml` with your details and `companies.yaml` with the job boards to check.

## Use

```
python -m job_agent search                 # check all boards
python -m job_agent list                   # show matches (also in output/jobs.html)
python -m job_agent draft JOB_ID           # prepare an application
python -m job_agent status JOB_ID applied  # record progress
python -m job_agent add --company X --title Y --location Helsinki --url URL --description job.txt
```

`add` scores a job found elsewhere, such as on LinkedIn. The agent does not log in to or scrape LinkedIn.

## Tests

```
python -m pytest
```

## Privacy

`profile.yaml`, the database, drafts and PDF files are ignored by Git.

## Limits

- Only the boards in `companies.yaml` are covered, plus recent Arbeitnow postings.
- Matching is keyword based, so read the ad before applying.
- Work permission is not checked, because it depends on the country and permit type.
