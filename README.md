# drolee's job match tool

Give it your resume and the job titles you want. It finds current postings,
has an AI score each one against your resume, and gives you one ranked page
showing what you match, what's missing, anything to check before applying,
and an "applied" checkbox.

Works for any field. Pick your own titles.

## The files

| File | What it does |
|---|---|
| `main.py` | **The one you run.** `python main.py` opens the window; commands, settings, reading your resume, saving results, and the steps in order. |
| `gui.py` | The window: pick your resume, get suggested titles, edit settings, run, open the report. |
| `start.pyw` | **Double-click this** (Windows or Linux). Sets up on first launch, then opens the window. |
| `sources.py` | Finds job postings (JSearch, Adzuna, company boards). |
| `ai.py` | Scores a posting with Gemini, Claude or the free `mock`, and checks the answer. |
| `report.py` | Writes `report.html` and `results.csv` into each search's folder in `outputs/`. |
| `config.json` | Your titles, name, city, state, resume path and settings. The window creates it when you click Save. |
| `.env` | Your API keys. Never share or upload it. |
| `rubrics/*.md` | The scoring rules the AI follows. `general.md` works for any field. Add your own `.md` here and it appears in the window. |
| `outputs/2026-12-NOCANALYST-SANANTONIO-TX-DELTON/` | One folder per search (a "workspace"): `jobs.json` (every job found and every score, plain JSON), `settings.json` (the settings that search used), `report.html`, `results.csv`. See *Output folders* below. |

How a run goes: `main.py` → `sources.py` finds jobs → saved to `jobs.json` →
jobs that obviously don't fit are skipped (free, no AI) → `ai.py` scores the
rest → `report.py` writes the page.

## Setup: double-click start.pyw

`start.pyw` does the setup for you. The first time, it makes a `.venv` folder
and installs `requirements.txt` (a minute or two, with a small progress
window). After that it opens the window straight away.

### Windows

1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/).
   Tick **Add python.exe to PATH** in the installer.
2. Double-click `start.pyw`.

### Linux

1. **Install Python's window and venv packages (once).** Most Linux systems
   already have Python 3, but the window toolkit (tkinter) and venv often come
   separately:

   | System | Command |
   |---|---|
   | Ubuntu, Debian, Mint, Pop!_OS | `sudo apt install python3 python3-tk python3-venv` |
   | Fedora | `sudo dnf install python3 python3-tkinter` |
   | Arch, Manjaro | `sudo pacman -S python tk` |

2. **Make sure `start.pyw` can run.** If you cloned from GitHub it already can.
   If you downloaded a ZIP, run this once in the project folder:
   `chmod +x start.pyw`
3. **Open it from your file manager:**
   - **Ubuntu / GNOME Files:** right-click `start.pyw` → **Run as a Program**.
     (A plain double-click opens it in a text editor, which is GNOME's choice
     for safety.)
   - **KDE Dolphin:** double-click it and choose **Execute**.
   - **Others:** double-click it, and pick *Run* if asked.

   Or from a terminal in the project folder: `./start.pyw`

### Your keys

Open **Help > Get started** in the window. It links to the two keys you need
(a JSearch API key and a Gemini API key, both free). Paste them in
**Options > API keys...** and they're saved to `.env`, which is git-ignored, so
your keys never get uploaded. `config.json` and `outputs/` don't need setting
up: Save settings creates `config.json`, and the first search creates
`outputs/`.

### Setup from a terminal instead

If you'd rather set it up by hand, this does the same thing `start.pyw` does.

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

**Linux (bash):**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

`python main.py` opens the window. For keys without the window, copy
`.env.example` to `.env` (`copy .env.example .env` on Windows,
`cp .env.example .env` on Linux) and fill it in (steps 3 and 4 below).

## The window

- **Your resume**: click Browse. `.tex` and `.html` work best because they
  keep your text in order; `.docx` and `.pdf` work too, but columns and text
  boxes can come out jumbled. **Check what the AI reads** shows the exact text.
- **Suggest titles from my resume**: one AI call returns 8-12 job titles that
  fit your resume, each with a reason. Tick the ones you want and click Add.
  Only have a resume? This is how you get started.
- **Location/Pay**: **city**, **state**, **remote only**, **skip words**,
  **minimum pay** and **minimum resume match**: the same settings as in
  `config.json`, with plain names. Save settings (Ctrl+S) writes `config.json`.
- **Find jobs (JSearch)** searches every title and saves what it finds, without
  scoring (asks first, since it uses 1 JSearch request per title).
  **Score workspace jobs (AI: Gemini)** has the AI score them; the button names
  the AI set by `provider` in `config.json`. It uses no searches, and it also
  applies changed filters to jobs you already have.
- **Options menu > Options...**: things you set once. The **AI** tab picks the AI
  (**gemini**, **claude** or **mock**), the scoring rules (rubric) and your
  **notes for the AI about you**; the **You** tab has **your name**. Save writes
  `config.json`; Cancel changes nothing.
- **Options menu > API keys...** shows the keys in `.env`, hidden unless you tick
  *Show keys*, and saves your changes back to `.env`.
- **File menu**: open the report, the workspace or output folder, or `config.json`.
- **Help menu > How this works**: a two-paragraph summary of what the program does.
- **Help menu > Get started**: the first steps, with clickable links to get each
  API key. OpenWeb Ninja (JSearch) and Gemini come first; Claude, RapidAPI and
  Adzuna are listed as other options.
- The **job titles** box shows how many JSearch calls a search will use (one per title).

Prefer editing by hand? Everything below still works.

1. **Your resume.** Set `resume_path` in `config.json` to your resume file
   (`.tex`, `.html`, `.md`, `.txt`, `.docx` or `.pdf`). Use forward slashes, e.g.
   `"C:/Users/me/Resume/resume.tex"`. Or leave it empty and put a file named
   `resume.tex` (or `resume.html` / `.md` / `.txt` / `.docx` / `.pdf`) in this folder.
   If there are several, `.tex` wins, then `.html`, then `.md`.
2. **Your titles, `city` and `state`** in `config.json`.
3. **A JSearch key** (free, 200 requests/month) in `.env`:
   - Recommended: openwebninja.com/api/jsearch, **Basic** plan. The key starts with `ak_` → `OPENWEBNINJA_API_KEY`
   - Other option: rapidapi.com, search "JSearch", **BASIC** plan → `RAPIDAPI_KEY`

   In the window's **API keys...**, both go in the one **JSearch API key** box: a key
   starting with `ak_` is saved as `OPENWEBNINJA_API_KEY`, any other as `RAPIDAPI_KEY`.
4. **One AI key** in `.env`:
   - Recommended: Gemini (free, aistudio.google.com/app/apikey) → `GEMINI_API_KEY`
   - Other option: Claude (paid, console.anthropic.com) → `ANTHROPIC_API_KEY`,
     plus `"provider": "claude"` in `config.json`
5. Run:

```powershell
python main.py check-sources
```

```powershell
python main.py run
```

Then open `report.html` in the newest folder inside `outputs`.

No AI key yet? `python main.py --provider mock run` does everything with
fake keyword-based scores, so you can see how it works.

## Commands

| Command | What it does | JSearch requests |
|---|---|---|
| `python main.py` | Open the window | only when you click Find jobs |
| `python main.py run` | Find new jobs, score them, write the report | 1 per title |
| `python main.py gather` | Only find new jobs (no AI); the report lists them as not scored yet | 1 per title |
| `python main.py evaluate` | Only score saved jobs (`--limit 5` = just 5) | 0 |
| `python main.py report` | Rebuild the report | 0 |
| `python main.py add job.txt --title "..." --company "..." --url "..."` | Score a posting you copied into a text file | 0 |
| `python main.py check-sources` | 1 test request per source, with your first title | 1 |
| `python main.py reset` | Forget all scores so everything gets re-scored | 0 |

Put `--provider gemini|claude|mock` **before** the command to switch AI for one run.

Editing your resume, `candidate_notes` or the rubric makes the next run
re-score everything automatically.

## Where jobs come from

| Source | Cost | Full description? | Notes |
|---|---|---|---|
| `jsearch` | Free 200 requests/month | Yes | Google for Jobs: LinkedIn, Indeed, Glassdoor, ZipRecruiter listings. 1 request = 1 title = up to 10 jobs. |
| `adzuna` | Free | Snippet only | The AI is told it's a snippet and lowers its confidence. |
| `greenhouse` / `lever` / `ashby` | Free, no key | Yes | Public company job boards. List company names, e.g. `"greenhouse": ["cloudflare", "datadog"]` (the name is in the company's careers URL). Only openings matching your titles are kept. |
| `add` command | Free | Yes | Anything you find yourself. |

## Settings (`config.json`)

| Setting | Meaning |
|---|---|
| `job_titles` | What to search for. |
| `your_name` | Optional. Added to the end of output folder names (`...-DELTON`). |
| `city`, `state` | Where to search, e.g. `"San Antonio"` and `"TX"`. Both empty = nationwide. Older configs with one `location` are split automatically. |
| `remote_only` | Search remote jobs only (ignores city and state). |
| `resume_path` | Your resume file. Empty = look for `resume.tex` / `.html` / `.md` / `.txt` / `.docx` / `.pdf` here. |
| `candidate_notes` | Things the AI should know that aren't on your resume (availability, relocation, a cert in progress). |
| `provider` | `gemini`, `claude` or `mock`. Pick it in Options > Options... (AI tab). |
| `models`, `claude_effort` | Which model; Claude effort `low` / `medium` / `high` (higher = better and more expensive). |
| `rubric` | The AI's scoring instructions: a file name from `rubrics/` without `.md` (`general`), or a path to your own `.md`. Pick it in Options > Options... (AI tab). |
| `exclude_title_words` | Skip titles containing these whole words (e.g. `Senior`). |
| `min_keyword_overlap` | A job whose title doesn't match your titles is skipped if fewer than this share of its words appear in your resume (0.05 = 5%; real postings are long, so good matches only reach about 8-13%). |
| `min_hourly_pay` | Skip jobs whose listed pay tops out below this many dollars an hour (yearly pay is divided by 2,080 hours). Jobs that don't list pay are kept and tagged "pay not listed". 0 = off. |
| `max_evaluations_per_run` | Spending cap. Best-looking jobs are scored first; the rest wait for the next run. |
| `sources.jsearch` | `date_posted` (`today` / `3days` / `week` / `month`), `employment_types` (`FULLTIME`, `PARTTIME`, `CONTRACTOR`, `INTERN`), `job_requirements` (`no_experience`, `under_3_years_experience`, `no_degree`, ...). |

## Output folders

Each search gets its own folder inside `outputs`, named
`YEAR-MONTH-FIRSTTITLE-CITY-STATE-NAME`, all in capitals with spaces and
punctuation removed:

- `outputs/2026-12-NOCANALYST-SANANTONIO-TX` (no name given)
- `outputs/2026-12-NOCANALYST-SANANTONIO-TX-DELTON`
- `outputs/2026-12-NOCANALYST-REMOTE-DELTON` (remote only)

FIRSTTITLE is the first line of your job titles. Searching again in the same
month with the same first title, city, state and name updates that folder
(jobs it already has aren't scored twice). The window shows the folder name
under the settings as you type ("New searches go to").

Each folder is self-contained: its own `jobs.json`, `settings.json`,
`report.html` and `results.csv`. Delete a folder and that search is gone.

`settings.json` is a copy of the settings the search used (titles, name, city,
state, resume, notes and filters), saved every time that folder is searched.
**Load this search's settings** in the window puts them back into the boxes so
you can re-run or re-score it the same way. Nothing changes in `config.json`
until you click Save settings. `config.json` is always your current settings.

In the window, **Workspace** picks which folder **Score workspace jobs** and
**Open report** use. **Find jobs (JSearch)** searches and saves jobs without
scoring them; the report lists them under "not scored yet" until you score them.
From the command line, put `--workspace FOLDER` before the command, e.g.
`python main.py --workspace outputs/2026-11-SOCANALYST-AUSTIN-TX evaluate`.

## Known limitations

- The `.tex` reader handles normal resume templates (sections, `\resumeItem`,
  `\resumeSubheading`, `\textbf`, links). Unusual custom commands might leave
  stray words. Look at what the AI sees with
  `python -c "import main, pathlib; print(main.texToText(pathlib.Path('your.tex').read_text()))"`.
- JSearch's newer OpenWeb Ninja version (`search-v2`) worked in a live test,
  but its pay fields haven't been confirmed. If every job says "no pay
  listed", the field names need checking.
- The match % is a screening estimate, not a hiring probability.
