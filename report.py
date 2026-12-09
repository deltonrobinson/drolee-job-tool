"""
report.py - writes the results you look at, into this search's folder
(e.g. outputs/2026-12-NOCANALYST-SANANTONIO-TX-DELTON):
    report.html   one page, best matches first. Click a job to open it.
    results.csv   the same list for Excel / Google Sheets.
"""
import csv
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote_plus             # makes text safe to put in a link

verdictOrder = {"INTERVIEW": 0, "MAYBE INTERVIEW": 1, "REJECT": 2}
verdictColor = {"INTERVIEW": "#137a43", "MAYBE INTERVIEW": "#b07000", "REJECT": "#b4232a"}


def sortKey(job):
    """INTERVIEW first, then MAYBE, then REJECT. Highest % first inside each group."""
    answer = job["answer"]
    return verdictOrder[answer["verdict"]], -answer["match_percentage"]


def bulletList(items):
    """['a', 'b'] -> <ul><li>a</li><li>b</li></ul>"""
    if not items:
        return "<p class='muted'>None</p>"
    return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"


def jobCard(job):
    """The HTML for one job: a summary line you click to open the details."""
    posting, answer = job["posting"], job["answer"]
    facts = posting.get("facts", {})

    # Small grey tags under the title: pay, remote, shifts, clearance, date, site
    tags = [posting["salary"] or facts.get("pay", "") or "pay not listed", facts.get("workMode", ""), facts.get("clearance", ""),
            *facts.get("shifts", []), posting["posted"], posting["publisher"]]
    if not posting["fullDescription"]:
        tags.append("snippet only")
    tags += job.get("warnings", [])
    tagHtml = "".join(f"<span class='tag'>{escape(tag)}</span>" for tag in tags if tag)

    # One table row per requirement: requirement | match | evidence from your resume
    rows = "".join(
        f"<tr><td>{escape(r['requirement'])} <span class='muted'>({r['importance']})</span></td>"
        f"<td>{escape(r['match'])}</td><td>{escape(r['resume_evidence'])}</td></tr>"
        for r in answer["core_requirements"])

    dealbreakers = ""
    if answer["dealbreakers"]:
        dealbreakers = f"<div class='warn'><b>Check first:</b>{bulletList(answer['dealbreakers'])}</div>"

    # "Open posting" often goes to a middleman site (JobLeads, Learn4Good...).
    # Google Jobs lists every place the job is posted, usually including the company's own site.
    # JSearch gives us that exact link; for other jobs we use a Google Jobs search instead.
    googleLink = posting.get("googleLink") or \
        "https://www.google.com/search?ibp=htl;jobs&q=" + quote_plus(f"{posting['title']} {posting['company']}")

    color = verdictColor[answer["verdict"]]
    searchText = escape(f"{posting['title']} {posting['company']} {posting['location']}".lower())
    return f"""
<details class="job" data-id="{escape(posting['id'])}" data-verdict="{answer['verdict']}" data-text="{searchText}">
  <summary>
    <span class="score" style="color:{color};border-color:{color}">{answer['match_percentage']}</span>
    <span class="head"><b>{escape(posting['title'])}</b><br>
      <span class="muted">{escape(posting['company'])} · {escape(posting['location'])}</span><br>{tagHtml}</span>
    <span class="verdict" style="color:{color}">{answer['verdict']}</span>
  </summary>
  <div class="body">
    <p>{escape(answer['summary'])}</p>
    {dealbreakers}
    <p><a href="{escape(posting['url'])}" target="_blank">Open posting</a> ·
       <a href="{escape(googleLink)}" target="_blank">All apply options (Google)</a>
       <label><input type="checkbox" class="applied"> Applied</label></p>
    <h4>Requirements</h4><table>{rows}</table>
    <h4>Strengths</h4>{bulletList(answer['transferable_strengths'])}
    <h4>Gaps</h4>{bulletList(answer['gaps'])}
    <h4>Resume tweaks for this job</h4>{bulletList(answer['resume_tweaks'])}
    <h4>Be ready to talk about</h4>{bulletList(answer['interview_talking_points'])}
    <h4>Keywords</h4><p>Have: {escape(', '.join(answer['ats_keywords']['matched']))}<br>
       Missing: {escape(', '.join(answer['ats_keywords']['missing']))}</p>
    <p class="muted">Found by searching "{escape(posting['searchTitle'])}"</p>
  </div>
</details>"""


pageTemplate = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>drolee's job match tool - job matches</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 950px; margin: auto; padding: 16px; background: #f6f7f9; color: #1c2330; }
  .bar { position: sticky; top: 0; background: #f6f7f9; padding: 8px 0; display: flex; gap: 8px; flex-wrap: wrap; }
  .bar input[type=search] { flex: 1; padding: 6px; }
  .job { background: white; border: 1px solid #ddd; border-radius: 10px; margin: 8px 0; }
  .job.done { opacity: .5; }
  summary { display: flex; gap: 12px; align-items: center; padding: 12px; cursor: pointer; list-style: none; }
  .score { width: 48px; height: 48px; border: 4px solid; border-radius: 50%; display: grid; place-items: center; font-weight: bold; flex-shrink: 0; }
  .head { flex: 1; } .verdict { font-weight: bold; font-size: 13px; }
  .body { padding: 0 16px 16px; border-top: 1px solid #eee; }
  .tag { display: inline-block; background: #eef1f6; border-radius: 10px; padding: 1px 8px; margin: 3px 3px 0 0; font-size: 12px; color: #555; }
  .muted { color: #666; font-size: 13px; }
  .warn { background: #fbe5e6; color: #b4232a; padding: 8px; border-radius: 8px; }
  table { border-collapse: collapse; width: 100%; font-size: 14px; } td { border-bottom: 1px solid #eee; padding: 5px; vertical-align: top; }
</style></head><body>
<h1>drolee's job match tool</h1>
<p class="muted">__INFO__</p>
<div class="bar">
  <input type="search" id="search" placeholder="Search title, company, location">
  <select id="verdict"><option value="good">Interview + Maybe</option><option value="all">All</option><option value="REJECT">Rejects only</option></select>
  <label><input type="checkbox" id="hideApplied"> Hide applied</label>
</div>
__JOBS__
__WAITING__
<details><summary class="muted">__SKIPPED_COUNT__ postings skipped or failed</summary><ul>__SKIPPED__</ul></details>
<script>
  // "Applied" checkboxes are remembered in this browser (localStorage).
  const applied = JSON.parse(localStorage.getItem("applied") || "{}");
  const jobs = document.querySelectorAll(".job");

  function showMatchingJobs() {
    const text = document.getElementById("search").value.toLowerCase();
    const verdict = document.getElementById("verdict").value;
    const hideApplied = document.getElementById("hideApplied").checked;
    jobs.forEach(job => {
      const verdictOk = verdict === "all" || (verdict === "good" ? job.dataset.verdict !== "REJECT" : job.dataset.verdict === verdict);
      const textOk = job.dataset.text.includes(text);
      const appliedOk = !(hideApplied && applied[job.dataset.id]);
      job.hidden = !(verdictOk && textOk && appliedOk);
    });
  }

  jobs.forEach(job => {
    const box = job.querySelector(".applied");
    box.checked = !!applied[job.dataset.id];
    job.classList.toggle("done", box.checked);
    box.addEventListener("change", () => {
      applied[job.dataset.id] = box.checked;
      localStorage.setItem("applied", JSON.stringify(applied));
      job.classList.toggle("done", box.checked);
    });
  });
  ["search", "verdict", "hideApplied"].forEach(id => document.getElementById(id).addEventListener("input", showMatchingJobs));
  showMatchingJobs();
</script></body></html>"""


def buildReport(results, outputFolder, info):
    """results = list of {"posting", "status", "answer", "warnings", "reason"}. Returns the HTML path."""
    outputFolder = Path(outputFolder)
    outputFolder.mkdir(parents=True, exist_ok=True)
    scored = sorted((r for r in results if r["status"] == "done"), key=sortKey)
    waiting = [r for r in results if r["status"] == "waiting"]          # found, not scored by the AI yet
    skipped = [r for r in results if r["status"] not in ("done", "waiting")]

    # ---- CSV ----
    with open(outputFolder / "results.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["verdict", "match_percentage", "title", "company", "location", "salary", "url", "summary"])
        for job in scored:
            p, a = job["posting"], job["answer"]
            writer.writerow([a["verdict"], a["match_percentage"], p["title"], p["company"],
                             p["location"], p["salary"] or p.get("facts", {}).get("pay", ""), p["url"], a["summary"]])

    # ---- HTML ----
    skippedHtml = "".join(f"<li>{escape(r['posting']['title'])} · {escape(r['posting']['company'])} "
                          f"<span class='muted'>({escape(r['reason'])})</span></li>" for r in skipped)
    waitingHtml = ""
    if waiting:                                                         # open by default so you see them
        links = "".join(f"<li><a href='{escape(r['posting']['url'])}' target='_blank'>{escape(r['posting']['title'])}</a>"
                        f" · {escape(r['posting']['company'])} · {escape(r['posting']['location'])}"
                        f" <span class='muted'>{escape(r['posting']['salary'])}</span></li>" for r in waiting)
        waitingHtml = (f"<details open><summary><b>{len(waiting)} jobs found, not scored yet</b> "
                       f"<span class='muted'>(click Score in the window to score them)</span></summary><ul>{links}</ul></details>")
    page = (pageTemplate
            .replace("__INFO__", escape(f"{datetime.now():%Y-%m-%d %H:%M} · {info}"))
            .replace("__JOBS__", "".join(jobCard(job) for job in scored) or "<p>No scored jobs yet.</p>")
            .replace("__WAITING__", waitingHtml)
            .replace("__SKIPPED_COUNT__", str(len(skipped)))
            .replace("__SKIPPED__", skippedHtml))
    htmlPath = outputFolder / "report.html"
    htmlPath.write_text(page, encoding="utf-8")
    return htmlPath
