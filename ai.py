"""
ai.py - scores a job posting against your resume.

How it works:
    1. The system prompt = the rubric (scoring rules) + your resume + your notes.
    2. The user prompt   = one job posting.
    3. The AI must answer in the exact JSON format below (answerFormat).
    4. checkAnswer() makes sure it did. If not, we ask again (up to 3 times).

Providers (set "provider" in config.json):
    gemini  Google Gemini - free key at aistudio.google.com
    claude  Anthropic Claude - key at console.anthropic.com
    mock    No AI at all. Fake scores from keyword overlap. For testing.
"""
import json
import os
import re
import time

# ------------------------------------------------------------ answer format ---
# The JSON the AI has to fill in. Both Gemini and Claude are forced to follow it.

textList = {"type": "array", "items": {"type": "string"}}
verdicts = ["INTERVIEW", "MAYBE INTERVIEW", "REJECT"]
levels = ["High", "Medium", "Low"]

answerFormat = {
    "type": "object",
    "properties": {
        "position": {"type": "string"},
        "company": {"type": "string"},
        "match_percentage": {"type": "integer"},                    # 0-100
        "confidence": {"type": "string", "enum": levels},
        "verdict": {"type": "string", "enum": verdicts},
        "priority": {"type": "string", "enum": levels},
        "core_requirements": {"type": "array", "items": {           # one row per requirement
            "type": "object",
            "properties": {
                "requirement": {"type": "string"},
                "importance": {"type": "string", "enum": ["Required", "Preferred"]},
                "match": {"type": "string", "enum": ["Strong Match", "Partial Match", "Not Demonstrated"]},
                "resume_evidence": {"type": "string"},
            },
            "required": ["requirement", "importance", "match", "resume_evidence"],
            "additionalProperties": False,
        }},
        "dealbreakers": textList,                 # things to check before applying
        "transferable_strengths": textList,
        "gaps": textList,
        "ats_keywords": {"type": "object", "properties": {"matched": textList, "missing": textList},
                         "required": ["matched", "missing"], "additionalProperties": False},
        "resume_tweaks": textList,                # honest edits that would help for this job
        "interview_talking_points": textList,
        "summary": {"type": "string"},
    },
    "additionalProperties": False,
}
answerFormat["required"] = list(answerFormat["properties"])     # every field above is required


class BadAnswer(Exception):
    """The AI's answer wasn't valid. Worth asking again."""


class AiError(Exception):
    """The AI call failed in a way asking again won't fix (bad key, etc.)."""


def checkAnswer(answer):
    """Make sure the AI's answer has every field with sensible values.
    Returns (answer, warnings). Raises BadAnswer if it's unusable."""
    if not isinstance(answer, dict):
        raise BadAnswer("answer is not a JSON object")
    missing = [field for field in answerFormat["required"] if field not in answer]
    if missing:
        raise BadAnswer(f"answer is missing: {', '.join(missing)}")
    if answer["verdict"] not in verdicts:
        raise BadAnswer(f"unknown verdict {answer['verdict']!r}")

    warnings = []
    percent = int(answer["match_percentage"])
    answer["match_percentage"] = max(0, min(100, percent))         # keep it between 0 and 100

    # Flag answers where the score and the verdict disagree (shown in the report).
    if answer["verdict"] == "INTERVIEW" and percent < 60:
        warnings.append(f"inconsistent: INTERVIEW with only {percent}% match")
    if answer["verdict"] == "REJECT" and percent >= 80 and not answer["dealbreakers"]:
        warnings.append(f"inconsistent: REJECT at {percent}% with no dealbreaker listed")
    return answer, warnings


# ------------------------------------------------------------------ prompts ---

def buildSystemPrompt(rubric, resumeText, notes):
    """Same for every posting in a run (so Claude can cache it and charge less)."""
    prompt = f"{rubric.strip()}\n\n=== APPLICANT RESUME ===\n{resumeText.strip()}\n=== END RESUME ===\n"
    if notes.strip():
        prompt += f"\n=== APPLICANT'S OWN NOTES ===\n{notes.strip()}\n=== END NOTES ===\n"
    return prompt


def buildJobPrompt(posting):
    """One job posting, with the useful details on top."""
    lines = [f"Job title: {posting['title']}", f"Company: {posting['company'] or 'Unknown'}"]
    if posting["location"]:
        lines.append(f"Location: {posting['location']}")
    if posting["salary"]:
        lines.append(f"Listed pay: {posting['salary']}")
    if not posting["fullDescription"]:
        lines.append("NOTE: only a SHORT SNIPPET of this posting is available. Lower confidence accordingly.")
    header = "\n".join(lines)
    return f"Evaluate the applicant against this job posting.\n\n=== JOB POSTING ===\n{header}\n\n{posting['description']}\n=== END POSTING ==="


# ---------------------------------------------------------------- providers ---

geminiClient = None          # created on first use, then reused
lastGeminiCall = 0.0         # time of the last call, to stay under the free tier's limit


def askGemini(systemPrompt, jobPrompt, config, schema=answerFormat):
    global geminiClient, lastGeminiCall
    from google import genai
    from google.genai import errors, types

    if geminiClient is None:
        if not os.environ.get("GEMINI_API_KEY"):
            raise AiError("GEMINI_API_KEY is not set in .env (free key: aistudio.google.com/app/apikey)")
        geminiClient = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    settings = types.GenerateContentConfig(
        system_instruction=systemPrompt,
        response_mime_type="application/json",        # answer in JSON...
        response_json_schema=schema,                  # ...in exactly this format
    )
    # Main model first. When Google says it's overloaded (error 503), switch to the backup model.
    mainModel = config["models"]["gemini"]
    backupModel = config["models"].get("gemini_backup", "gemini-3.5-flash")
    model = mainModel
    for attempt in range(6):
        waitTime = 4.5 - (time.time() - lastGeminiCall)    # free tier allows ~15 calls a minute
        if waitTime > 0:
            time.sleep(waitTime)
        lastGeminiCall = time.time()
        try:
            reply = geminiClient.models.generate_content(model=model, contents=jobPrompt, config=settings)
            return reply.text or ""
        except errors.APIError as error:
            if error.code in (500, 503):                     # Google's servers are busy, not your fault
                otherModel = backupModel if model == mainModel else mainModel
                print(f"    {model} is overloaded right now - trying {otherModel}")
                model = otherModel
                time.sleep(attempt * 2)                      # 0s, 2s, 4s... short pauses
            elif error.code == 429:                          # you hit the free tier's limit
                hint = re.search(r"retry in ([\d.]+)s", str(error))    # Google says how long to wait
                seconds = int(float(hint.group(1))) + 1 if hint else 30
                print(f"    Gemini free-tier limit reached - waiting {seconds}s")
                time.sleep(seconds)
            else:
                raise AiError(f"Gemini error {error.code}: {error}")
    raise AiError("Gemini is still overloaded after 6 tries - try again later")


def askClaude(systemPrompt, jobPrompt, config, schema=answerFormat):
    import anthropic
    client = anthropic.Anthropic(max_retries=4)       # retries busy/rate-limit errors by itself
    try:
        reply = client.beta.messages.create(
            model=config["models"]["claude"],
            max_tokens=16000,
            # cache_control: rubric + resume are the same every time, so later postings cost less.
            system=[{"type": "text", "text": systemPrompt, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": jobPrompt}],
            output_config={"effort": config.get("claude_effort", "medium"),          # low / medium / high
                           "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",          # if one model declines, another one answers instead
        )
    except anthropic.AuthenticationError:
        raise AiError("Claude: bad or missing ANTHROPIC_API_KEY in .env")
    except anthropic.APIError as error:
        raise AiError(f"Claude error: {error}")

    if reply.stop_reason == "refusal":
        raise AiError("Claude declined to score this posting")
    if reply.stop_reason == "max_tokens":
        raise BadAnswer("Claude's answer was cut off")
    return next((block.text for block in reply.content if block.type == "text"), "")


def askMock(systemPrompt, jobPrompt, config, schema=answerFormat):
    """Fake AI for testing: score = how many of the posting's words are in your resume."""
    resumeText = systemPrompt.split("=== APPLICANT RESUME ===")[-1]
    postingText = jobPrompt.split("=== JOB POSTING ===")[-1]
    overlap = keywordOverlap(resumeText, postingText)
    percent = min(95, int(20 + overlap * 140))
    verdict = "INTERVIEW" if percent >= 75 else "MAYBE INTERVIEW" if percent >= 55 else "REJECT"
    found, notFound = sharedWords(resumeText, postingText)
    return json.dumps({
        "position": re.search(r"Job title: (.*)", postingText).group(1),
        "company": re.search(r"Company: (.*)", postingText).group(1),
        "match_percentage": percent, "confidence": "Low", "verdict": verdict, "priority": "Medium",
        "core_requirements": [{"requirement": word, "importance": "Required", "match": "Strong Match",
                               "resume_evidence": "Word appears in resume."} for word in found[:3]],
        "dealbreakers": [], "transferable_strengths": found[:3], "gaps": notFound[:3],
        "ats_keywords": {"matched": found[:10], "missing": notFound[:10]},
        "resume_tweaks": [], "interview_talking_points": [],
        "summary": f"MOCK score ({overlap:.0%} word overlap). Use gemini or claude for a real one.",
    })


providers = {"gemini": askGemini, "claude": askClaude, "mock": askMock}


def scorePosting(systemPrompt, posting, config):
    """Ask the AI to score one posting. Returns (answer, warnings)."""
    ask = providers[config["provider"]]
    for attempt in range(3):                     # bad answers get 2 more chances
        reply = ask(systemPrompt, buildJobPrompt(posting), config)
        try:
            reply = re.sub(r"^```(json)?|```$", "", reply.strip())     # strip ``` fences if any
            return checkAnswer(json.loads(reply))
        except (json.JSONDecodeError, BadAnswer, ValueError, TypeError) as problem:
            lastProblem = problem
    raise BadAnswer(f"no valid answer after 3 tries: {lastProblem}")


# ------------------------------------------------- job title suggestions ---
# For someone who has a resume but doesn't know what titles to search for.
# One AI call. The answer is a list of {"title", "why"}.

titleFormat = {
    "type": "object",
    "properties": {"titles": {"type": "array", "items": {
        "type": "object",
        "properties": {"title": {"type": "string"}, "why": {"type": "string"}},
        "required": ["title", "why"],
        "additionalProperties": False,
    }}},
    "required": ["titles"],
    "additionalProperties": False,
}

titleInstructions = """You are a career advisor. Read the resume and suggest 8 to 12 job titles
this person should search for on job boards RIGHT NOW.

Rules:
- Use plain, common titles that employers actually post (e.g. "IT Support Specialist"),
  not creative or company-specific ones.
- Mostly roles they qualify for today, plus a few that are one realistic step up.
- Don't add level words like Senior, Lead or Manager unless the resume clearly shows that level.
- One short sentence for "why", pointing at something real on the resume.
- Best fits first."""


def suggestTitles(resumeText, config):
    """Ask the AI for job titles that fit this resume. Returns [{"title": ..., "why": ...}]."""
    if config["provider"] == "mock":                     # offline testing: no AI call
        return [{"title": "Example Title", "why": "MOCK suggestion - use gemini or claude for real ones."}]
    systemPrompt = f"{titleInstructions}\n\n=== RESUME ===\n{resumeText.strip()}\n=== END RESUME ==="
    ask = providers[config["provider"]]
    for attempt in range(3):                             # bad answers get 2 more chances
        reply = ask(systemPrompt, "Suggest job titles for this resume.", config, titleFormat)
        try:
            reply = re.sub(r"^```(json)?|```$", "", reply.strip())
            titles = json.loads(reply)["titles"]
            return [t for t in titles if t.get("title", "").strip()]
        except (json.JSONDecodeError, KeyError, TypeError) as problem:
            lastProblem = problem
    raise BadAnswer(f"no valid title list after 3 tries: {lastProblem}")


# ------------------------------------------------ free keyword-overlap check ---
# Used before calling the AI, to skip search results that have nothing to do
# with you (a forklift job in a "Network Technician" search). No AI, no cost.

commonWords = set("""a an and are as at be by for from has have in is it of on or our that the
this to we will with you your job role work team must able ability experience years year""".split())


def importantWords(text):
    """The distinct words in a text, minus filler words and very short words."""
    words = re.findall(r"[a-z][a-z0-9+#/.-]*[a-z0-9+#]", text.lower())
    return {word for word in words if word not in commonWords and len(word) > 2}


def sharedWords(resumeText, postingText):
    """(posting words found in the resume, posting words not in the resume)"""
    resumeWords, postingWords = importantWords(resumeText), importantWords(postingText)
    return sorted(postingWords & resumeWords), sorted(postingWords - resumeWords)


def keywordOverlap(resumeText, postingText):
    """Share of the posting's important words that also appear in your resume (0 to 1)."""
    found, notFound = sharedWords(resumeText, postingText)
    total = len(found) + len(notFound)
    return len(found) / total if total else 0.0
