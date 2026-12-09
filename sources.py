"""
sources.py - finds job postings.

Every source returns a list of postings. A posting is a plain dictionary:
    {"id", "source", "title", "company", "url", "googleLink", "description", "location",
     "posted", "salary", "remote", "searchTitle", "fullDescription", "publisher"}

Sources:
    jsearch     Google for Jobs (LinkedIn, Indeed, Glassdoor... listings). Needs a key.
    adzuna      Adzuna job API. Free key. Only gives short snippets.
    greenhouse  Company job boards that are public on purpose. No key.
    lever       (same idea)
    ashby       (same idea)
"""
import os
import re
import time

import requests
from bs4 import BeautifulSoup


class SourceError(Exception):
    """Raised when a search fails (network trouble, server busy...). Other titles may still work."""


class SourceSetupError(SourceError):
    """Raised when a source isn't set up (missing key, not subscribed).
    Every title would fail the same way, so the program stops using that source."""


# Invisible characters (zero-width spaces etc.) some sites hide in titles. They mess up the terminal.
invisibleCharacters = re.compile("[​-‏⁠﻿]")


def makePosting(source, sourceId, title, company, url, description, **more):
    """Build a posting dictionary. Anything not given gets a sensible blank."""
    posting = {
        "id": f"{source}:{sourceId}",       # e.g. "jsearch:abc123" - unique per source
        "source": source,
        "title": invisibleCharacters.sub("", title or "").strip(),
        "company": invisibleCharacters.sub("", company or "").strip(),
        "url": url or "",
        "googleLink": "",                   # the job on Google Jobs: lists every place to apply
        "description": description or "",
        "location": "",
        "posted": "",                       # date posted, e.g. "2026-12-01"
        "salary": "",                       # pay as the source lists it
        "remote": None,                     # True / False / None (unknown)
        "searchTitle": "",                  # which of YOUR titles found it
        "fullDescription": True,            # False when the source only gave a snippet
        "publisher": source,                # where it was originally posted
    }
    posting.update(more)                    # fill in whatever extras the source gave us
    return posting


# ----------------------------------------------------------------- helpers ---

def fetchJson(url, params=None, headers=None):
    """GET a URL and return its JSON.
    If the server is busy, or doesn't answer in time, wait and try again (3 tries in all)."""
    problem = "server busy"
    for attempt in range(3):
        if attempt > 0:
            time.sleep(5 * attempt)                                       # wait 5s, then 10s
        try:
            response = requests.get(url, params=params, headers=headers, timeout=45)
        except (requests.Timeout, requests.ConnectionError) as error:    # slow or dropped connection:
            problem = f"network error: {error}"                          # usually fine on the next try
            continue
        except requests.RequestException as error:
            raise SourceError(f"network error: {error}")

        if response.status_code == 429 or response.status_code >= 500:   # busy / rate limited
            problem = f"server busy (HTTP {response.status_code})"
            continue
        if response.status_code in (401, 403):
            raise SourceSetupError(f"HTTP {response.status_code}: key missing/invalid or not subscribed - {response.text[:200]}")
        if response.status_code >= 400:
            raise SourceError(f"HTTP {response.status_code}: {response.text[:200]}")
        return response.json()
    raise SourceError(f"gave up after 3 tries - {problem}")


def htmlToText(html):
    """Turn an HTML job description into plain text."""
    if not html:
        return ""
    text = BeautifulSoup(html, "html.parser").get_text("\n")
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()        # squash runs of blank lines


def formatPay(low, high, period=""):
    """formatPay(18, 22, "HOUR") -> "$18-$22/hr" """
    if not low and not high:
        return ""
    amounts = [f"${float(x):,.0f}" for x in (low, high) if x]
    if len(amounts) == 2 and amounts[0] == amounts[1]:
        amounts = amounts[:1]                                     # "$50,000-$50,000" -> "$50,000"
    suffix = {"HOUR": "/hr", "YEAR": "/yr", "MONTH": "/mo", "WEEK": "/wk"}.get(str(period).upper(), "")
    return "-".join(amounts) + suffix


def payToHourly(payText):
    """The TOP of a pay range in dollars per hour, or None if there's no pay or it's unclear.
        "$25-$32/hr"              -> 32
        "$64,000-$82,000 a year"  -> 39.42   (82,000 / 2,080 work hours in a year)
        "$95k - $105k"            -> 50.48"""
    amounts = []
    for number, thousands in re.findall(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k?)", payText or "", re.I):
        amount = float(number.replace(",", ""))
        if thousands:
            amount = amount * 1000                    # "$95k" -> 95000
        amounts.append(amount)
    if not amounts:
        return None
    top = max(amounts)
    if top < 200:
        return top                                    # small number = already per hour
    if top >= 20000:
        return round(top / 2080, 2)                   # big number = per year
    return None                                       # in between (weekly? monthly?) - can't tell


# Words that don't help decide whether a job title matches ("Analyst I" = "Analyst").
fillerWords = {"i", "ii", "iii", "iv", "jr", "junior", "the", "and", "of", "a", "an", "level", "tier"}


def titleMatches(jobTitle, wantedTitles):
    """Return which of your titles this job title matches, or None.
    A match means every meaningful word of your title appears in it, in any order:
    "SOC Analyst" matches "SOC Analyst II" and "Analyst, SOC" but not "Financial Analyst".
    A word only has to START a word in the job title, so "Engineer" also matches "Engineering"."""
    jobWords = re.findall(r"[a-z0-9+]+", (jobTitle or "").lower())
    for wanted in wantedTitles:
        wantedWords = set(re.findall(r"[a-z0-9+]+", wanted.lower())) - fillerWords
        if wantedWords and all(any(jobWord.startswith(w) for jobWord in jobWords) for w in wantedWords):
            return wanted
    return None


# ----------------------------------------------------------------- JSearch ---

def jsearch(title, config):
    """Search Google for Jobs (via JSearch) for one title. 1 call = up to 10 jobs."""
    # JSearch is sold two ways. OpenWeb Ninja directly (key starts with ak_) or RapidAPI.
    if os.environ.get("OPENWEBNINJA_API_KEY"):
        url = "https://api.openwebninja.com/jsearch/search-v2"
        headers = {"X-API-Key": os.environ["OPENWEBNINJA_API_KEY"]}
    elif os.environ.get("RAPIDAPI_KEY"):
        url = "https://jsearch.p.rapidapi.com/search"
        headers = {"X-RapidAPI-Key": os.environ["RAPIDAPI_KEY"], "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}
    else:
        raise SourceSetupError("no JSearch key in .env - set OPENWEBNINJA_API_KEY or RAPIDAPI_KEY")

    settings = config["sources"]["jsearch"]
    location = config.get("location", "")
    query = f"{title} in {location}" if location and not config.get("remote_only") else title
    params = {
        "query": query,
        "num_pages": settings.get("pages_per_title", 1),    # each page costs 1 request
        "country": settings.get("country", "us"),
        "date_posted": settings.get("date_posted", "week"), # today / 3days / week / month
    }
    if config.get("remote_only"):
        params["work_from_home"] = "true"
    for option in ("employment_types", "job_requirements", "exclude_job_publishers"):
        if settings.get(option):
            params[option] = ",".join(settings[option])      # lists are sent comma-separated

    body = fetchJson(url, params, headers)
    jobs = body.get("data")
    if isinstance(jobs, dict):                              # newer layout: {"data": {"jobs": [...]}}
        jobs = next((value for value in jobs.values() if isinstance(value, list)), None)
    if jobs is None:
        raise SourceError(f"JSearch answered in an unexpected layout. Keys: {sorted(body)}")

    postings = []
    for job in jobs:
        if not job.get("job_id"):
            continue                                        # can't track a job without an id
        place = ", ".join(x for x in (job.get("job_city"), job.get("job_state"), job.get("job_country")) if x)
        postings.append(makePosting(
            "jsearch", job.get("job_id"), job.get("job_title"), job.get("employer_name"),
            job.get("job_apply_link") or job.get("job_google_link"), job.get("job_description"),
            location=place or job.get("job_location") or "",
            posted=(job.get("job_posted_at_datetime_utc") or "")[:10],      # keep just the date
            # JSearch often leaves its pay fields empty (null) even when the description lists pay.
            # main.py then fills the pay in from the description text instead.
            salary=formatPay(job.get("job_min_salary"), job.get("job_max_salary"), job.get("job_salary_period") or "")
                   or job.get("job_salary_string") or "",
            remote=job.get("job_is_remote"),
            googleLink=job.get("job_google_link") or "",
            searchTitle=title,
            publisher=job.get("job_publisher") or "jsearch",
        ))
    return postings


# ------------------------------------------------------------------ Adzuna ---

def adzuna(title, config):
    """Search Adzuna for one title. Descriptions are short snippets."""
    appId, appKey = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (appId and appKey):
        raise SourceSetupError("ADZUNA_APP_ID / ADZUNA_APP_KEY are not set in .env")

    settings = config["sources"]["adzuna"]
    params = {"app_id": appId, "app_key": appKey, "what": title,
              "results_per_page": settings.get("results_per_title", 20)}
    if config.get("remote_only"):
        params["what"] = title + " remote"
    elif config.get("location"):
        params["where"] = config["location"]

    body = fetchJson(f"https://api.adzuna.com/v1/api/jobs/{settings.get('country', 'us')}/search/1", params)
    postings = []
    for job in body.get("results", []):
        pay = formatPay(job.get("salary_min"), job.get("salary_max"))
        if pay and str(job.get("salary_is_predicted")) == "1":
            pay += " (Adzuna estimate)"                         # Adzuna guessed it, the posting didn't say
        postings.append(makePosting(
            "adzuna", job.get("id"), job.get("title"), (job.get("company") or {}).get("display_name"),
            job.get("redirect_url"), htmlToText(job.get("description")),
            location=(job.get("location") or {}).get("display_name", ""),
            posted=(job.get("created") or "")[:10], salary=pay, searchTitle=title,
            fullDescription=False,                              # snippet only - the AI is told this
        ))
    return postings


# ---------------------------------------------- company job boards (no key) ---
# You list company names in config.json, e.g. "greenhouse": ["cloudflare"].
# Each board returns ALL the company's openings; we keep the ones matching your titles.

def greenhouse(company, config):
    body = fetchJson(f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs", {"content": "true"})
    postings = []
    for job in body.get("jobs", []):
        matched = titleMatches(job.get("title"), config["job_titles"])
        if matched:
            postings.append(makePosting(
                "greenhouse", f"{company}-{job['id']}", job.get("title"), job.get("company_name") or company,
                job.get("absolute_url"), htmlToText(job.get("content")),
                location=(job.get("location") or {}).get("name", ""),
                posted=(job.get("first_published") or "")[:10], searchTitle=matched))
    return postings


def lever(company, config):
    body = fetchJson(f"https://api.lever.co/v0/postings/{company}", {"mode": "json"})
    postings = []
    for job in body:
        matched = titleMatches(job.get("text"), config["job_titles"])
        if matched:
            # Lever splits the description into a main part plus extra lists.
            parts = [job.get("descriptionPlain") or ""]
            parts += [section.get("text", "") + "\n" + htmlToText(section.get("content")) for section in job.get("lists") or []]
            parts.append(job.get("additionalPlain") or "")
            postings.append(makePosting(
                "lever", f"{company}-{job['id']}", job.get("text"), company, job.get("hostedUrl"),
                "\n\n".join(p for p in parts if p.strip()),
                location=(job.get("categories") or {}).get("location", ""),
                remote=job.get("workplaceType") == "remote", searchTitle=matched))
    return postings


def ashby(company, config):
    body = fetchJson(f"https://api.ashbyhq.com/posting-api/job-board/{company}", {"includeCompensation": "true"})
    postings = []
    for job in body.get("jobs", []):
        matched = titleMatches(job.get("title"), config["job_titles"])
        if matched and job.get("isListed") is not False:
            postings.append(makePosting(
                "ashby", f"{company}-{job['id']}", job.get("title"), company, job.get("jobUrl"),
                job.get("descriptionPlain") or htmlToText(job.get("descriptionHtml")),
                location=job.get("location", ""), posted=(job.get("publishedAt") or "")[:10],
                salary=(job.get("compensation") or {}).get("compensationTierSummary") or "",
                remote=job.get("isRemote"), searchTitle=matched))
    return postings


titleSources = {"jsearch": jsearch, "adzuna": adzuna}                        # searched once per title
boardSources = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby}    # read once per company


# ------------------------------------------------- cleanup + quick facts ---

# Legal paragraphs that say nothing about the job but cost AI tokens.
boilerplateWords = re.compile(r"equal (employment )?opportunity|affirmative action|reasonable accommodation|"
                              r"without regard to|e-verify|pay transparency|privacy (notice|policy)|veterans?\b", re.I)


def cleanDescription(text):
    """Remove legal boilerplate paragraphs and extra blank lines."""
    paragraphs = re.split(r"\n\s*\n", text.replace("\r", ""))
    kept = [p.strip() for p in paragraphs if p.strip() and not boilerplateWords.search(p)]
    return "\n\n".join(kept) or text.strip()


def getFacts(text):
    """Pull out a few facts for the report's tags. Only what the posting says plainly."""
    facts = {}
    lower = text.lower()

    # Pay like "$25 - $32 an hour" or "$60,000-$75,000".
    # money = "$" then digits with optional ",000" groups and cents, so a comma or
    # period right after the number ("$105,000, plus benefits") isn't included.
    money = r"\$\d+(?:,\d{3})*(?:\.\d\d)?k?"
    pay = re.search(rf"{money}\s*(?:-|–|to)\s*(?:USD\s*)?{money}(?:\s*(?:/|per|an|a)\s*(?:hour|hr|year|yr))?", text, re.I)
    if pay:
        facts["pay"] = pay.group(0)

    # Work mode. Plain "remote" isn't enough: NOC jobs say "remote access" and
    # "remote troubleshooting" all the time. Look for phrases about WHERE you work.
    if "hybrid" in lower:
        facts["workMode"] = "Hybrid"
    elif re.search(r"fully remote|100% remote|remote (position|role|job|opportunity)|work(ing)? from home", lower):
        facts["workMode"] = "Remote"
    elif re.search(r"\bon-?site\b|in office|in person", lower):
        facts["workMode"] = "On-site"

    # Shifts (common in NOC / SOC jobs)
    shifts = {"nights": r"night shift|overnight|third shift", "weekends": r"weekends?",
              "24/7": r"24/7|24x7", "rotating": r"rotating (shift|schedule)"}
    facts["shifts"] = [name for name, pattern in shifts.items() if re.search(pattern, lower)]

    # Clearance (common in government contract jobs)
    clearanceNames = {"ts/sci": "TS/SCI", "top secret": "Top Secret",
                      "secret clearance": "Secret", "public trust": "Public Trust"}
    for found, name in clearanceNames.items():        # first one found wins (highest level first)
        if found in lower:
            facts["clearance"] = name
            break
    return facts
