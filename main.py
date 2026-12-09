"""
main.py - the program you run.

    python main.py                  open the window (pick your resume, edit settings, run - no typing needed)
    python main.py run              find new jobs, score them, write the report (the usual one)
    python main.py gather           only find new jobs
    python main.py evaluate         only score jobs already found   (--limit 5 to score just 5)
    python main.py report           rebuild the report from what's saved
    python main.py add FILE --title "..." --company "..." --url "..."    score a job you found yourself
    python main.py check-sources    test each job source with 1 request
    python main.py reset            forget all scores so everything gets re-scored

Add --provider mock (or gemini / claude) before the command to switch AI for one run:
    python main.py --provider mock run

Files it uses (all in this folder):
    config.json        your job titles, city, state, resume path and settings
    .env               your API keys (never share this file)
    rubrics/*.md       the scoring rules the AI follows
    outputs/2026-12-NOCANALYST-SANANTONIO-TX-DELTON/    one "workspace" folder per search:
        jobs.json      every job that search found and every score (plain JSON - open it and look)
        settings.json  the settings that search used (titles, city, filters, notes...)
        report.html    the results page
        results.csv    the same list for Excel / Google Sheets

Add --workspace FOLDER before the command to work on a different search folder:
    python main.py --workspace outputs/2026-11-SOCANALYST-AUSTIN-TX evaluate
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import ai
import report
import sources

projectFolder = Path(__file__).parent


# ===================================================================== config ===

defaultConfig = {
    "job_titles": [],
    "your_name": "",                   # optional - added to the end of output folder names
    "city": "",
    "state": "",                       # e.g. "TX". Kept separate so out-of-state searches are clear
    "remote_only": False,
    "resume_path": "",                 # empty = look for resume.tex / .md / .txt / .docx / .pdf here
    "candidate_notes": "",
    "provider": "gemini",
    "models": {"gemini": "gemini-3.5-flash-lite", "gemini_backup": "gemini-3.5-flash", "claude": "claude-opus-5-5"},
    "claude_effort": "medium",
    "rubric": "general",
    "exclude_title_words": [],
    "min_keyword_overlap": 0.05,
    "min_hourly_pay": 0,               # 0 = no pay filter. Jobs that don't list pay are always kept.
    "max_evaluations_per_run": 60,
    "sources": {"jsearch": {"enabled": True}, "adzuna": {"enabled": False},
                "greenhouse": [], "lever": [], "ashby": []},
    "output_dir": "outputs",
}


def loadConfig(configFile=None, needTitles=True):
    """Read config.json plus your .env keys. Settings missing from config.json use defaultConfig.
    needTitles=False lets the window load settings before you've picked any titles."""
    from dotenv import load_dotenv
    load_dotenv(projectFolder / ".env")                    # puts your keys into os.environ

    configFile = Path(configFile or projectFolder / "config.json")
    yourSettings = {}                                      # no config.json yet = all defaults
    if configFile.exists():
        try:
            yourSettings = upgradeSettings(json.loads(configFile.read_text(encoding="utf-8")))
        except json.JSONDecodeError as error:
            sys.exit(f"{configFile.name} has a typo (line {error.lineno}): {error.msg}")

    config = json.loads(json.dumps(defaultConfig))         # a fresh copy of the defaults
    for key, value in yourSettings.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict):
            config[key].update(value)                      # merge nested settings like "sources"
        else:
            config[key] = value

    if needTitles and not config["job_titles"]:
        sys.exit("Put at least one job title in job_titles in config.json.")
    config["output_dir"] = projectFolder / config["output_dir"]       # relative paths start from this folder
    # The job sites want one location text like "San Antonio, TX", so build it from city + state.
    config["location"] = ", ".join(part for part in (config["city"].strip(), config["state"].strip()) if part)
    config["scanName"] = scanFolderName(config)            # this search's folder name
    config["workspace"] = config["output_dir"] / config["scanName"]   # where its jobs.json + report live
    return config


def upgradeSettings(settings):
    """Older config.json files had one "location": "San Antonio, TX".
    Split it into "city" and "state" (the part after the last comma)."""
    if "location" in settings and "city" not in settings:
        city, comma, state = settings.pop("location").rpartition(",")
        if not comma:                                      # no comma: it's all city
            city, state = state, ""
        settings["city"], settings["state"] = city.strip(), state.strip()
    settings.pop("location", None)
    return settings


def scanFolderName(config, today=None):
    """The folder for this search inside outputs, like 2026-12-NOCANALYST-SANANTONIO-TX-DELTON.
    Year-Month, then your FIRST job title, city, state, and your name if you gave one.
    Each part is capitals with spaces and punctuation removed.
    Same month + same first title + same place + same name = same folder (it gets updated)."""
    def tidy(text):
        return re.sub(r"[^A-Za-z0-9]", "", text or "").upper()     # "San Antonio" -> "SANANTONIO"

    today = today or datetime.now()
    titles = config.get("job_titles") or [""]
    if config.get("remote_only"):
        place = ["REMOTE"]
    else:
        place = [tidy(config.get("city")), tidy(config.get("state"))]
        if not any(place):
            place = ["ANYWHERE"]
    parts = [f"{today:%Y-%m}", tidy(titles[0]) or "JOBS", *place, tidy(config.get("your_name"))]
    return "-".join(part for part in parts if part)            # empty parts (no name) are left out


# A rubric is the AI's scoring instructions: how to judge a job against your resume
# and when to say Interview / Maybe / Reject. Each one is a .md text file in the
# rubrics folder. Add your own .md file there and it shows up in the window.

def listRubrics():
    """The rubric names in the rubrics folder, e.g. ["general"]."""
    return sorted(rubricFile.stem for rubricFile in (projectFolder / "rubrics").glob("*.md"))


def loadRubric(name):
    """A rubric name from the rubrics folder (like "general"), or a path to your own .md file."""
    builtIn = projectFolder / "rubrics" / f"{name}.md"
    rubricFile = builtIn if builtIn.exists() else Path(name)
    if not rubricFile.exists():
        sys.exit(f"Rubric {name!r} not found. Use one of: {', '.join(listRubrics())}, or a path to a .md file.")
    return rubricFile.read_text(encoding="utf-8")


# ===================================================================== resume ===

# When resume_path is empty, the first of these found in the project folder is used.
# .tex and .html come first: they keep your text in order. PDFs and Word files with
# columns or text boxes can come out scrambled, so they're the last choice.
resumePreference = [".tex", ".html", ".htm", ".md", ".txt", ".docx", ".pdf"]


def findResume(config):
    if config["resume_path"]:
        return projectFolder / config["resume_path"]          # a full path like C:/... also works
    for extension in resumePreference:
        candidate = projectFolder / f"resume{extension}"
        if candidate.exists():
            return candidate
    sys.exit("No resume found. Pick your resume file in the window, set resume_path in config.json, "
             "or put resume.tex / resume.html in this folder.")


def texToText(latex):
    """Turn a LaTeX resume into plain text the AI can read.
    Simple step-by-step clean-up - built for normal resume templates, not every LaTeX trick."""
    # 1. Keep only the part between \begin{document} and \end{document}
    body = latex.split("\\begin{document}")[-1].split("\\end{document}")[0]
    # 2. Remove comments: a % (not \%) and everything after it on that line
    body = re.sub(r"(?<!\\)%.*", "", body)
    # 3. Resume template commands -> readable lines
    body = re.sub(r"\\resumeSubheading\s*\{(.*?)\}\s*\{(.*?)\}\s*\{(.*?)\}\s*\{(.*?)\}",
                  r"\n\1 | \2 | \3 | \4", body)                       # Company | Dates | Title | City
    body = re.sub(r"\\section\*?\{(.*?)\}", r"\n\n\1\n", body)           # section headings
    body = re.sub(r"\\href\{.*?\}\{(.*?)\}", r"\1", body)                # links -> just the text
    body = re.sub(r"\\(resumeItem|item)\b", "\n- ", body)                # bullet points
    body = re.sub(r"\\resumeProjectHeading", "\n", body)
    # 4. Special characters
    for latexCode, plain in [("\\\\", "\n"), ("\\&", "&"), ("\\%", "%"), ("\\$", "$"), ("\\_", "_"), ("\\#", "#"),
                             ("$|$", "|"), ("$\\cdot$", "·"), ("\\,", " "), ("---", "—"), ("--", "–"), ("~", " ")]:
        body = body.replace(latexCode, plain)
    # 5. Drop layout commands along with their settings: \vspace{2pt}, \begin{itemize}[...]
    body = re.sub(r"\\(vspace|hspace|begin|end|color|titlerule)\*?\{[^}]*\}(\[[^\]]*\])?", "", body)
    # 6. Drop every other command name but keep its text: \textbf{Skills} -> Skills
    body = re.sub(r"\\[a-zA-Z]+\*?", "", body)
    body = body.replace("{", "").replace("}", "").replace("$", "")
    # 7. Tidy up spaces and blank lines
    lines = [" ".join(line.split()) for line in body.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def readResume(resumePath):
    """Return your resume as plain text. Supports .tex, .html, .md, .txt, .docx and .pdf."""
    if not resumePath.exists():
        sys.exit(f"Resume not found: {resumePath}")
    extension = resumePath.suffix.lower()
    if extension == ".tex":
        text = texToText(resumePath.read_text(encoding="utf-8"))
    elif extension in (".html", ".htm"):
        text = sources.htmlToText(resumePath.read_text(encoding="utf-8"))    # strips the tags
    elif extension in (".md", ".txt"):
        text = resumePath.read_text(encoding="utf-8")
    elif extension == ".docx":
        from docx import Document
        document = Document(str(resumePath))
        lines = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:                       # some templates put skills in tables
            for row in table.rows:
                lines.append(" | ".join(cell.text for cell in row.cells))
        text = "\n".join(lines)
    elif extension == ".pdf":
        from pypdf import PdfReader
        text = "\n".join(page.extract_text() or "" for page in PdfReader(str(resumePath)).pages)
    else:
        sys.exit(f"Can't read {extension} resumes. Use .tex, .html, .md, .txt, .docx or .pdf")
    if len(text.strip()) < 200:
        sys.exit(f"Only {len(text.strip())} characters came out of {resumePath.name} - is it a scanned image?")
    return text.strip()


def loadProfile(config):
    """Everything the AI scores against: resume, notes and rubric.
    profileId is a short fingerprint of all three - change any of them and jobs get re-scored."""
    resumeText = readResume(findResume(config))
    rubric = loadRubric(config["rubric"])
    fingerprint = resumeText + config["candidate_notes"] + rubric
    profileId = hashlib.sha256(fingerprint.encode()).hexdigest()[:10]
    return resumeText, rubric, profileId


# ================================================================ saved data ===
# Each search folder ("workspace") has its own jobs.json:
#   {"postings": {jobId: posting},
#    "results":  {"profileId|jobId": {"status": "done"/"skipped"/"error", "answer": ..., "reason": ...}}}
# config["workspace"] says which folder. By default it's the folder for your current
# settings (e.g. outputs/2026-12-NOCANALYST-SANANTONIO-TX); the window can pick another.

def loadSaved(config):
    savedFile = config["workspace"] / "jobs.json"
    if savedFile.exists():
        return json.loads(savedFile.read_text(encoding="utf-8"))
    return {"postings": {}, "results": {}}


def save(config, saved):
    config["workspace"].mkdir(parents=True, exist_ok=True)
    (config["workspace"] / "jobs.json").write_text(json.dumps(saved, indent=1), encoding="utf-8")


# The settings copied into a search folder as settings.json, so you can always see -
# and load back - what produced its results. These are the ones the window shows.
searchSettingKeys = ["job_titles", "your_name", "city", "state", "remote_only", "resume_path",
                     "candidate_notes", "rubric", "exclude_title_words", "min_keyword_overlap", "min_hourly_pay"]


def saveSearchSettings(config):
    """Write the settings this search used into its folder as settings.json."""
    searchSettings = {key: config[key] for key in searchSettingKeys}
    searchSettings["searched_on"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    config["workspace"].mkdir(parents=True, exist_ok=True)
    (config["workspace"] / "settings.json").write_text(json.dumps(searchSettings, indent=2), encoding="utf-8")


def sameJobKey(posting):
    """Same company + same title = same job, even if it came from two different sites."""
    return re.sub(r"[^a-z0-9]", "", (posting["company"] + posting["title"]).lower())


def addPostings(saved, postings):
    """Save new postings, skipping ones we already have. Returns how many were new."""
    knownJobs = {sameJobKey(p) for p in saved["postings"].values()}
    newCount = 0
    for posting in postings:
        if posting["id"] in saved["postings"] or sameJobKey(posting) in knownJobs or not posting["description"].strip():
            continue                                            # already have it, or it's empty
        posting["description"] = sources.cleanDescription(posting["description"])
        posting["facts"] = sources.getFacts(posting["description"])
        if not posting["salary"]:                                   # source gave no pay? use the
            posting["salary"] = posting["facts"].get("pay", "")     # pay written in the description
        if posting["remote"] is True:                               # the source itself says remote
            posting["facts"]["workMode"] = "Remote"
        saved["postings"][posting["id"]] = posting
        knownJobs.add(sameJobKey(posting))
        newCount += 1
    return newCount


# ================================================================== the work ===

def gather(config, saved):
    """Step 1: search every enabled source and save new postings."""
    for name, search in sources.titleSources.items():          # jsearch, adzuna: once per title
        if not config["sources"].get(name, {}).get("enabled"):
            continue
        for title in config["job_titles"]:
            try:
                found = search(title, config)
            except sources.SourceSetupError as error:          # missing key etc: every title would
                print(f"  {name}: {error}")                     # fail the same way, so stop here
                break
            except sources.SourceError as error:                # one search failed (timeout...):
                print(f"  {name}: {title!r}: skipped - {error}")    # keep going with the next title
                continue
            print(f"  {name}: {title!r}: {len(found)} found, {addPostings(saved, found)} new")

    for name, readBoard in sources.boardSources.items():       # greenhouse, lever, ashby: once per company
        for company in config["sources"].get(name, []):
            try:
                found = readBoard(company, config)
                print(f"  {name}/{company}: {len(found)} match your titles, {addPostings(saved, found)} new")
            except sources.SourceError as error:
                print(f"  {name}/{company}: {error}")

    save(config, saved)
    saveSearchSettings(config)                                 # remember what this search used


def skipReason(posting, resumeText, config):
    """Step 2 (free, no AI): return why a posting isn't worth scoring, or None if it is."""
    for word in config["exclude_title_words"]:
        if re.search(rf"\b{re.escape(word.lower())}\b", posting["title"].lower()):
            return f"title contains '{word}'"
    minimumPay = config.get("min_hourly_pay", 0)
    topPay = sources.payToHourly(posting["salary"])               # None when pay isn't listed
    if minimumPay and topPay is not None and topPay < minimumPay:
        return f"pays at most ${topPay:.2f}/hr - under your ${minimumPay}/hr minimum"
    overlap = ai.keywordOverlap(resumeText, posting["description"])
    titleIsRight = sources.titleMatches(posting["title"], config["job_titles"])
    if not titleIsRight and overlap < config["min_keyword_overlap"]:
        return f"off-target title and little in common with your resume ({overlap:.0%})"
    return None


def evaluate(config, saved, limit=None):
    """Step 3: score every posting that hasn't been scored for this resume + rubric yet."""
    resumeText, rubric, profileId = loadProfile(config)
    results = saved["results"]

    toScore = []
    for jobId, posting in saved["postings"].items():
        key = f"{profileId}|{jobId}"
        oldResult = results.get(key, {})
        # The skip check is free, so it runs again every time - if you change a setting
        # in config.json (like min_hourly_pay), old jobs follow the new setting too.
        reason = skipReason(posting, resumeText, config)
        if reason:
            results[key] = {**oldResult, "status": "skipped", "reason": reason}   # keeps any old AI answer
        elif "answer" in oldResult:
            results[key] = {**oldResult, "status": "done", "reason": ""}          # already scored - no new AI call
        else:
            toScore.append(posting)                             # never scored, or the last try failed

    if not toScore:
        print("No new jobs to score.")
    # Best-looking first, so if we hit the per-run cap the good ones are already scored.
    toScore.sort(key=lambda p: ai.keywordOverlap(resumeText, p["description"]), reverse=True)
    cap = limit or config["max_evaluations_per_run"]
    if len(toScore) > cap:
        print(f"Scoring {cap} of {len(toScore)} now; the rest wait for the next run.")
        toScore = toScore[:cap]

    systemPrompt = ai.buildSystemPrompt(rubric, resumeText, config["candidate_notes"])
    for number, posting in enumerate(toScore, 1):
        key = f"{profileId}|{posting['id']}"
        label = f"[{number}/{len(toScore)}] {posting['title']} - {posting['company']}"
        try:
            answer, warnings = ai.scorePosting(systemPrompt, posting, config)
            results[key] = {"status": "done", "answer": answer, "warnings": warnings}
            print(f"  {label}: {answer['verdict']} {answer['match_percentage']}%")
        except ai.BadAnswer as error:
            results[key] = {"status": "error", "reason": str(error)}
            print(f"  {label}: ERROR {error}")
        except ai.AiError as error:                             # bad key etc. - stop, don't repeat it 60 times
            save(config, saved)
            sys.exit(f"AI error: {error}")
        save(config, saved)                                     # save after every job, so Ctrl+C loses nothing


def writeReport(config, saved):
    """Write report.html + results.csv into the workspace folder, next to its jobs.json.
    Jobs found but not scored yet (e.g. after "Find jobs") are listed at the bottom."""
    resumeText, rubric, profileId = loadProfile(config)
    results = []
    for jobId, posting in saved["postings"].items():
        result = saved["results"].get(f"{profileId}|{jobId}")
        if result is None:                                      # found, but no AI score yet
            result = {"status": "waiting", "reason": "not scored yet"}
        results.append({"posting": posting, "reason": "", **result})
    info = f"{len(config['job_titles'])} job titles · rubric: {config['rubric']} · resume: {findResume(config).name}"
    print(f"Report: {report.buildReport(results, config['workspace'], info)}")


# ================================================================== commands ===

def checkSources(config):
    """One request per source, using only your FIRST title, to show what comes back."""
    title = config["job_titles"][0]
    for name, search in sources.titleSources.items():
        if not config["sources"].get(name, {}).get("enabled"):
            print(f"{name}: disabled")
            continue
        try:
            found = search(title, {**config, "sources": {**config["sources"], name: {**config["sources"][name], "pages_per_title": 1}}})
            print(f"{name}: OK - {len(found)} postings for {title!r}")
            for p in found[:3]:
                print(f"   - {p['title']} | {p['company']} | {p['location']} | {p['salary'] or 'no pay listed'}")
        except sources.SourceError as error:
            print(f"{name}: FAILED - {error}")
    for name, readBoard in sources.boardSources.items():
        for company in config["sources"].get(name, []):
            try:
                print(f"{name}/{company}: OK - {len(readBoard(company, config))} postings match your titles")
            except sources.SourceError as error:
                print(f"{name}/{company}: FAILED - {error}")


def addByHand(config, saved, args):
    """Score a posting you copied into a text file yourself."""
    text = Path(args.file).read_text(encoding="utf-8")
    jobId = hashlib.sha256((args.url or text).encode()).hexdigest()[:10]
    posting = sources.makePosting("manual", jobId, args.title, args.company, args.url, text,
                                  location=args.location or "", searchTitle="(added by hand)")
    if addPostings(saved, [posting]):
        save(config, saved)
        print("Added. Run `python main.py evaluate` to score it.")
    else:
        print("Already saved (same id, or same company + title).")


def main():
    parser = argparse.ArgumentParser(description="Find jobs and score them against your resume.")
    parser.add_argument("--provider", choices=["gemini", "claude", "mock"], help="which AI to use this run")
    parser.add_argument("--config", help="use a different config file")
    parser.add_argument("--workspace", help="search folder to use (default: the one for your current settings)")
    commands = parser.add_subparsers(dest="command")             # no command = open the window
    for name in ("run", "evaluate"):
        commands.add_parser(name).add_argument("--limit", type=int, help="score at most this many")
    for name in ("gather", "report", "check-sources", "reset"):
        commands.add_parser(name)
    addCommand = commands.add_parser("add")
    addCommand.add_argument("file")
    addCommand.add_argument("--title", required=True)
    for option in ("--company", "--url", "--location"):
        addCommand.add_argument(option, default="")
    args = parser.parse_args()

    if args.command is None:
        import gui                                   # only loaded when you want the window
        gui.start(args.config)
        return

    config = loadConfig(args.config)
    if args.provider:
        config["provider"] = args.provider
    if args.workspace:
        config["workspace"] = Path(args.workspace).resolve()
    saved = loadSaved(config)

    try:
        if args.command == "run":
            print("Finding jobs...")
            gather(config, saved)
            evaluate(config, saved, args.limit)
            writeReport(config, saved)
        elif args.command == "gather":
            gather(config, saved)
            writeReport(config, saved)                      # lists what was found, not scored yet
        elif args.command == "evaluate":
            evaluate(config, saved, args.limit)
            writeReport(config, saved)
        elif args.command == "report":
            writeReport(config, saved)
        elif args.command == "check-sources":
            checkSources(config)
        elif args.command == "add":
            addByHand(config, saved, args)
        elif args.command == "reset":
            saved["results"] = {}
            save(config, saved)
            print("All scores forgotten. The next run re-scores everything.")
    except KeyboardInterrupt:
        save(config, saved)
        print("\nStopped. Everything so far is saved; run again to continue.")


if __name__ == "__main__":
    main()
