# Job Agent

A Python command-line agent that finds new job postings, ranks them against my profile and prepares
application drafts. It never submits an application: a person reviews and sends each one.

## How it works

1. **Find**: reads public job-board APIs (Greenhouse, Lever, Ashby, Teamtailor, Arbeitnow) in parallel. One failing
   source does not stop the others.
2. **Filter**: removes unrelated, senior, old, non-EU and non-English postings, and jobs that
   need a language not listed in the profile.
3. **Rank**: scores the rest from 0 to 100 on role, skills, experience level, location and age. Every
   score comes with its reasons and warnings. Jobs in the preferred country are always listed first.
4. **Prepare**: writes a cover letter for every match, chosen by the kind of role and using only facts and
   motivations listed in the profile, plus a checklist.
5. **Fill**: opens the application form in a visible browser, fills in routine fields and lists the rest.
   It contains no submit step.
6. **Track**: stores jobs and application status in SQLite, merging duplicates and hiding closed jobs.

Matching uses explicit rules rather than an LLM, so results are free, repeatable and easy to test.

## Setup

```
pip install -r requirements.txt
copy profile.example.yaml profile.yaml
```

On Windows you can then double-click `Apply for a job.bat` to pick a job and fill in its form.

Edit `profile.yaml` with your details and `companies.yaml` with the job boards to check.

## Use

```
python -m job_agent search                 # check all boards
python -m job_agent list                   # show matches (also in output/jobs.html)
python -m job_agent draft JOB_ID           # prepare an application
python -m job_agent apply JOB_ID --preview  # show what would be filled, entering nothing
python -m job_agent apply JOB_ID           # fill in the form, then review and submit it yourself
python -m job_agent status JOB_ID applied  # record progress
python -m job_agent add --company X --title Y --location Helsinki --url URL --description job.txt
```

`add` scores a job found elsewhere, such as on LinkedIn. The agent does not log in to or scrape LinkedIn.

### Search every day (Windows)

```
powershell -ExecutionPolicy Bypass -File schedule_daily.ps1 -At 09:00
```

This adds a Windows scheduled task called "Job Agent Daily Search". It opens the job list when there are new
matches and writes `data/daily.log`. If the computer is asleep or offline, it tries again every hour until
midnight; a day that has already finished is not searched again. Run the script with `-Remove` to delete the task.

### Job market report

The daily search also writes [a summary of the tech job market](reports/README.md) with totals only. Set
`publish_reports: true` in `profile.yaml` to commit and push it automatically. Publishing is limited to the
`reports` folder and stops if any other commit is waiting to be pushed.

### What the form filler leaves to you

Work permission, salary, dates, consent boxes, demographic questions, dropdown lists and CAPTCHAs are never
answered automatically. The cover letter is shown before the form opens, and is never attached when
the page has rules about AI use or writing in your own words.

## Tests

```
python -m pytest
```

## Privacy

`profile.yaml`, the database, drafts and PDF files are ignored by Git.

## Limits

- Only the boards in `companies.yaml` are covered, plus recent Arbeitnow postings.
- Greenhouse, Lever, Ashby and Teamtailor forms open directly. On other sites, go to the form first, then type `fill`.
- Filling a form can share data with the site before you submit, for example when a resume is attached.
- Matching is keyword based, so read the ad before applying.
- Work permission is not checked, because it depends on the country and permit type.
