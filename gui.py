"""
gui.py - the window. Open it with:   python main.py

edits config.json:
    - pick your resume file (and check what the AI will read from it)
    - get job titles suggested from your resume
    - edit your name, titles, city, state, notes for the AI and the filters
    - find jobs (with or without AI scoring), then open the report
    - pick a "workspace": the search folder (and its jobs.json) to score or look at
    - File menu: open the output folder, the workspace folder or the report

Built with tkinter, which comes with Python - nothing extra to install.

How it stays responsive: finding and scoring jobs takes minutes, so that work runs
in a background thread. Anything it prints goes into a queue, and the window
checks the queue 10 times a second and shows the text in the log box.
"""
import json
import os
import queue
import subprocess
import sys
import threading
import webbrowser
import tkinter as tk
from contextlib import redirect_stdout
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import ai
import main

resumeFileTypes = [
    ("Resumes", "*.tex *.html *.htm *.docx *.pdf *.md *.txt"),
    ("LaTeX (best)", "*.tex"),
    ("HTML (best)", "*.html *.htm"),
    ("Word", "*.docx"),
    ("PDF", "*.pdf"),
    ("All files", "*.*"),
]

# The AIs you can pick ("provider" in config.json) and how the window names them.
aiNames = {"gemini": "Gemini", "claude": "Claude", "mock": "mock"}

# The keys the API keys window edits: (name in .env, label, what it's for).
# The first two are all most people need; the rest are other options.
apiKeys = [
    ("OPENWEBNINJA_API_KEY", "JSearch API key",
     "Finds the jobs. Get it from OpenWeb Ninja (recommended, starts with ak_) or RapidAPI"),
    ("GEMINI_API_KEY", "Gemini API key (AI)",
     "Scores the jobs. Free at aistudio.google.com/app/apikey"),
    ("ANTHROPIC_API_KEY", "Claude API key (AI)",
     "Scores the jobs instead of Gemini. Paid, from console.anthropic.com"),
    ("ADZUNA_APP_ID", "Adzuna app ID", "Extra job source"),
    ("ADZUNA_APP_KEY", "Adzuna app key", "Extra job source"),
]
recommendedKeyCount = 2

# Where to get each key, for Help > Get started: (what, why, link).
keyLinks = [
    ("Recommended", None, None),
    ("JSearch API key - OpenWeb Ninja", "finds the jobs. Free plan: 200 searches a month.",
     "https://www.openwebninja.com/api/jsearch"),
    ("Gemini API key - Google AI Studio", "the AI that scores the jobs. Free.",
     "https://aistudio.google.com/app/apikey"),
    ("Other options", None, None),
    ("Claude API key - Anthropic (paid)", "the AI that scores the jobs instead of Gemini.",
     "https://console.anthropic.com/settings/keys"),
    ("JSearch API key - RapidAPI", "the same JSearch API, sold through RapidAPI instead of OpenWeb Ninja.",
     "https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch"),
    ("Adzuna app ID + key", "an extra job source (turn it on in config.json).",
     "https://developer.adzuna.com/"),
]


def readKeys(envFile):
    """The keys saved in .env, as {name: value}. Missing ones are blank."""
    from dotenv import dotenv_values
    saved = dotenv_values(envFile) if envFile.exists() else {}
    keys = {name: saved.get(name) or "" for name, label, description in apiKeys}
    # The one JSearch box shows whichever JSearch key you have: OpenWeb Ninja or RapidAPI.
    keys["OPENWEBNINJA_API_KEY"] = keys["OPENWEBNINJA_API_KEY"] or saved.get("RAPIDAPI_KEY") or ""
    return keys


def sortJSearchKey(keys):
    """The JSearch box takes a key from either seller; this files it under the right name.
    OpenWeb Ninja keys start with ak_ -> OPENWEBNINJA_API_KEY. Anything else is a RapidAPI
    key -> RAPIDAPI_KEY. The other name is emptied, so the program never uses an old key."""
    keys = dict(keys)
    jsearchKey = keys.pop("OPENWEBNINJA_API_KEY", "")
    if jsearchKey.startswith("ak_") or not jsearchKey:
        keys["OPENWEBNINJA_API_KEY"], keys["RAPIDAPI_KEY"] = jsearchKey, ""
    else:
        keys["OPENWEBNINJA_API_KEY"], keys["RAPIDAPI_KEY"] = "", jsearchKey
    return keys


def saveKeys(newKeys, envFile):
    """Write keys into .env. Lines already there are updated in place, so comments
    and anything else in the file stay. Keys not in the file yet are added at the end."""
    if envFile.exists():
        lines = envFile.read_text(encoding="utf-8").splitlines()
    else:
        lines = []
    notWrittenYet = dict(newKeys)
    for number, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and name in notWrittenYet:
            lines[number] = f"{name}={notWrittenYet.pop(name)}"
    lines += [f"{name}={value}" for name, value in notWrittenYet.items()]
    envFile.write_text("\n".join(lines) + "\n", encoding="utf-8")


def openWithSystem(path):
    """Open a file or folder the way double-clicking it would."""
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def readSettings(configFile):
    """config.json as a plain dictionary. With no config.json yet, start from the built-in defaults."""
    if configFile.exists():
        return main.upgradeSettings(json.loads(configFile.read_text(encoding="utf-8")))
    return json.loads(json.dumps(main.defaultConfig))         # a fresh copy of the defaults


class QueueWriter:
    """Stands in for the screen while background work runs: print() text goes into the queue."""

    def __init__(self, messages):
        self.messages = messages

    def write(self, text):
        self.messages.put(("log", text, None))   # every message is (kind, payload, result)

    def flush(self):
        pass


class JobMatchWindow:
    def __init__(self, root, configFile=None):
        self.root = root
        self.configFile = Path(configFile) if configFile else main.projectFolder / "config.json"
        self.settings = readSettings(self.configFile)      # everything in config.json, edited or not
        self.envFile = main.projectFolder / ".env"            # your API keys
        self.messages = queue.Queue()                        # background thread -> window
        self.busy = False

        root.title("drolee's job match tool")
        root.minsize(900, 640)
        self.buildMenu()
        self.buildForm()
        self.fillForm()
        self.savedValues = self.formValues()                 # to notice unsaved changes on close
        root.protocol("WM_DELETE_WINDOW", self.closeWindow)
        self.timer = root.after(100, self.checkMessages)   # kept so closing can stop it

    # ------------------------------------------------------------- layout ---

    def buildMenu(self):
        menuBar = tk.Menu(self.root)
        fileMenu = tk.Menu(menuBar, tearoff=False)
        onMac = sys.platform == "darwin"
        fileMenu.add_command(label="Save settings", accelerator="Cmd+S" if onMac else "Ctrl+S",
                             command=self.saveSettings)
        fileMenu.add_separator()
        fileMenu.add_command(label="Open report", command=self.openReport)
        fileMenu.add_command(label="Open workspace folder", command=self.openWorkspaceFolder)
        fileMenu.add_command(label="Open output folder", command=self.openOutputFolder)
        fileMenu.add_command(label="Open settings file (config.json)", command=lambda: self.openFile(self.configFile))
        fileMenu.add_separator()
        fileMenu.add_command(label="Exit", command=self.closeWindow)
        menuBar.add_cascade(label="File", menu=fileMenu)
        optionsMenu = tk.Menu(menuBar, tearoff=False)
        optionsMenu.add_command(label="Options...", command=self.openOptionsWindow)
        optionsMenu.add_command(label="API keys...", command=self.openKeysWindow)
        menuBar.add_cascade(label="Options", menu=optionsMenu)
        helpMenu = tk.Menu(menuBar, tearoff=False)
        helpMenu.add_command(label="How this works", command=self.showHelp)
        helpMenu.add_command(label="Get started", command=self.showGetStarted)
        menuBar.add_cascade(label="Help", menu=helpMenu)
        self.root.config(menu=menuBar)
        self.root.bind("<Control-s>", lambda event: self.saveSettings())     # Windows / Linux
        self.root.bind("<Command-s>", lambda event: self.saveSettings())     # Mac (⌘S); ignored elsewhere

    def showHelp(self):
        """Help > How this works: what the program does, in two paragraphs."""
        messagebox.showinfo("How this works",
            "drolee's job match tool searches JSearch (a job search service that gathers postings from "
            "Google for Jobs, which includes LinkedIn, Indeed and company sites) for each job title "
            "you list, near the city and state you set. Each title is one JSearch search, and the "
            "jobs it finds are saved in a workspace folder under outputs/.\n\n"
            "It then shows each job, together with your resume and notes, to the AI you picked "
            "(Gemini or Claude) and asks for its opinion: how well you match, what's missing, and "
            "whether to apply. Everything goes into report.html in the workspace folder, a page you "
            "can open in any browser to see your best matches first and keep track of the jobs you've found.")

    def showGetStarted(self):
        """Help > Get started: the steps, and links to get each API key (click a link to open it)."""
        popup = tk.Toplevel(self.root)
        popup.title("Get started")
        popup.transient(self.root)
        frame = ttk.Frame(popup, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, wraplength=520, text=(
            "1. Get the two recommended keys below (both have free plans): a JSearch API key, which\n"
            "    finds the jobs, and a Gemini API key, the AI that scores them.\n"
            "2. Paste them in Options > API keys... and click Save keys.\n"
            "3. Pick your resume, enter job titles and your city/state, then click Find jobs (JSearch).\n"
            "4. Click Score workspace jobs, then Open report.")).pack(anchor="w")

        for what, why, link in keyLinks:
            if link is None:                                  # a heading
                ttk.Label(frame, text=what, font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(12, 0))
                continue
            ttk.Label(frame, text=f"{what}: {why}").pack(anchor="w", pady=(6, 0))
            linkLabel = ttk.Label(frame, text=link, foreground="#1a5fb4", cursor="hand2")
            linkLabel.pack(anchor="w")
            linkLabel.bind("<Button-1>", lambda event, url=link: webbrowser.open(url))

        ttk.Button(frame, text="Open API keys...", command=self.openKeysWindow).pack(anchor="w", pady=(14, 0))

    def countSearchCalls(self, event=None):
        """Show how many JSearch searches 'Find jobs' will use: one per title."""
        titles = [line for line in self.titlesText.get("1.0", "end").splitlines() if line.strip()]
        self.titleBox.config(text=f"Job titles to search (one per line) - # of JSearch calls: {len(titles)}")
        self.titlesText.edit_modified(False)                 # re-arm, so the next change fires again

    def buildForm(self):
        page = ttk.Frame(self.root, padding=10)
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=3)
        page.columnconfigure(1, weight=2)
        page.rowconfigure(4, weight=1)                       # the log box gets the extra height

        # ---- Resume (top, full width) ----
        resumeBox = ttk.LabelFrame(page, text="Your resume", padding=8)
        resumeBox.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        resumeBox.columnconfigure(0, weight=1)
        self.resumePath = tk.StringVar()
        ttk.Entry(resumeBox, textvariable=self.resumePath).grid(row=0, column=0, sticky="ew")
        ttk.Button(resumeBox, text="Browse...", command=self.pickResume).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(resumeBox, text="Check what the AI reads", command=self.showResumeText).grid(row=0, column=2, padx=(6, 0))
        ttk.Label(resumeBox, foreground="#666",
                  text=".tex or .html work best. .docx and .pdf work too, but layouts with columns can come out scrambled."
                  ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # ---- Left column: job titles ----
        left = ttk.Frame(page)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)                       # the titles box fills the column

        self.titleBox = ttk.LabelFrame(left, text="Job titles to search (one per line)", padding=8)
        titleBox = self.titleBox
        titleBox.grid(row=0, column=0, sticky="nsew")
        titleBox.columnconfigure(0, weight=1)
        titleBox.rowconfigure(0, weight=1)
        self.titlesText = tk.Text(titleBox, height=9, width=40, wrap="none", font="TkDefaultFont")
        self.titlesText.grid(row=0, column=0, sticky="nsew")
        # Keep the JSearch call count in the box's title up to date. <<Modified>> fires on
        # typing AND when the program fills the box (loading settings, suggested titles).
        self.titlesText.bind("<<Modified>>", self.countSearchCalls)
        ttk.Label(titleBox, foreground="#666",
                  text="Find jobs searches JSearch once per title. Free plan: 200 searches a month."
                  ).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.suggestButton = ttk.Button(titleBox, text="Suggest titles from my resume", command=self.suggestTitles)
        self.suggestButton.grid(row=2, column=0, sticky="w", pady=(6, 0))

        # Things you set once (AI, rubric, notes, your name) live in Options > Options...
        # Their values are kept here, so saving and the folder name still see them.
        self.provider = tk.StringVar()
        self.rubric = tk.StringVar()
        self.notes = tk.StringVar()
        self.yourName = tk.StringVar()

        # ---- Right column: location + pay filters ----
        right = ttk.LabelFrame(page, text="Location/Pay", padding=8)
        right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)

        self.city = tk.StringVar()
        self.state = tk.StringVar()
        self.remoteOnly = tk.BooleanVar()
        self.excludeWords = tk.StringVar()
        self.minimumPay = tk.StringVar()
        self.minimumMatch = tk.StringVar()

        stateEntry = ttk.Entry(right, textvariable=self.state, width=8)    # short box: just "TX"
        row = 0
        for labelText, widget, hint in [
            ("City", ttk.Entry(right, textvariable=self.city), ""),
            ("State (e.g. TX)", stateEntry, ""),
            ("", ttk.Checkbutton(right, text="Remote jobs only", variable=self.remoteOnly), ""),
            ("Skip jobs with these words in the title", ttk.Entry(right, textvariable=self.excludeWords),
             "Separate with commas, e.g. Senior, Lead, Manager"),
            ("Minimum pay ($ per hour)", ttk.Spinbox(right, from_=0, to=500, increment=1, textvariable=self.minimumPay, width=8),
             "0 = any pay. Yearly pay counts as pay ÷ 2,080 hours.\nJobs that don't list pay are kept."),
            ("Minimum resume match for other titles (%)",
             ttk.Spinbox(right, from_=0, to=50, increment=1, textvariable=self.minimumMatch, width=8),
             "Jobs whose title doesn't match yours are skipped below this.\n"
             "5 is a good start - real postings rarely pass 15."),
        ]:
            if labelText:
                ttk.Label(right, text=labelText).grid(row=row, column=0, sticky="w", pady=(6, 0))
                row += 1
            short = isinstance(widget, (ttk.Spinbox, ttk.Checkbutton)) or widget is stateEntry
            widget.grid(row=row, column=0, sticky="w" if short else "ew")
            row += 1
            if hint:
                ttk.Label(right, text=hint, foreground="#666").grid(row=row, column=0, sticky="w")
                row += 1

        # Shows where results will go, and updates as you type.
        self.folderPreview = ttk.Label(right, foreground="#137a43")
        self.folderPreview.grid(row=row, column=0, sticky="w", pady=(10, 0))
        for variable in (self.yourName, self.city, self.state, self.remoteOnly):
            variable.trace_add("write", lambda *ignored: self.showFolderName())
        self.titlesText.bind("<KeyRelease>", lambda event: self.showFolderName())

        # ---- Workspace: which search folder (and its jobs.json) to score and report on ----
        workspaceBox = ttk.LabelFrame(page, text="Workspace (the search folder to score and open)", padding=8)
        workspaceBox.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        workspaceBox.columnconfigure(0, weight=1)
        self.workspace = tk.StringVar()
        self.workspaceChoice = ttk.Combobox(workspaceBox, textvariable=self.workspace, state="readonly")
        self.workspaceChoice.grid(row=0, column=0, sticky="ew")
        self.workspaceChoice.bind("<<ComboboxSelected>>", lambda event: self.showWorkspaceInfo())
        ttk.Button(workspaceBox, text="Browse...", command=self.pickWorkspace).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(workspaceBox, text="Open folder", command=self.openWorkspaceFolder).grid(row=0, column=2, padx=(6, 0))
        self.loadSettingsButton = ttk.Button(workspaceBox, text="Load this search's settings",
                                             command=self.loadSearchSettings)
        self.loadSettingsButton.grid(row=0, column=3, padx=(6, 0))
        self.workspaceInfo = ttk.Label(workspaceBox, foreground="#666", wraplength=850)    # long title lists wrap
        self.workspaceInfo.grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))

        # ---- Buttons ----
        buttons = ttk.Frame(page)
        buttons.grid(row=3, column=0, columnspan=2, sticky="ew", pady=8)
        self.runButtons = []
        for text, command in [("Save settings", self.saveSettings),
                              ("Find jobs (JSearch)", self.findOnly),
                              # ("Find + score jobs", self.findAndScore),    # removed for now: find, then score
                              ("Score workspace jobs", self.scoreSaved),
                              ("Open report", self.openReport)]:
            button = ttk.Button(buttons, text=text, command=command)
            button.pack(side="left", padx=(0, 6))
            self.runButtons.append(button)
        # The Score button names the AI it will use, and changes when you pick another one.
        self.scoreButton = self.runButtons[2]
        self.provider.trace_add("write", lambda *ignored: self.scoreButton.config(
            text=f"Score workspace jobs (AI: {aiNames.get(self.provider.get(), 'AI')})"))
        self.status = ttk.Label(buttons, foreground="#666")
        self.status.pack(side="left", padx=8)

        # ---- Log (what the program prints) ----
        logBox = ttk.LabelFrame(page, text="Log", padding=4)
        logBox.grid(row=4, column=0, columnspan=2, sticky="nsew")
        logBox.columnconfigure(0, weight=1)
        logBox.rowconfigure(0, weight=1)
        self.log = tk.Text(logBox, height=10, wrap="word", state="disabled", background="#f6f7f9")
        self.log.grid(row=0, column=0, sticky="nsew")
        scrollBar = ttk.Scrollbar(logBox, command=self.log.yview)
        scrollBar.grid(row=0, column=1, sticky="ns")
        self.log["yscrollcommand"] = scrollBar.set

    # --------------------------------------------- settings <-> the form ---

    def fillForm(self):
        """Put the values from config.json into the boxes."""
        s = self.settings
        self.resumePath.set(s.get("resume_path", ""))
        self.titlesText.delete("1.0", "end")                 # empty the box first (matters when
        self.titlesText.insert("1.0", "\n".join(s.get("job_titles", [])))    # loading a search's settings)
        self.notes.set(s.get("candidate_notes", ""))
        self.yourName.set(s.get("your_name", ""))
        self.city.set(s.get("city", ""))
        self.state.set(s.get("state", ""))
        self.rubric.set(s.get("rubric", "general"))
        self.provider.set(s.get("provider", "gemini"))
        self.remoteOnly.set(bool(s.get("remote_only", False)))
        self.excludeWords.set(", ".join(s.get("exclude_title_words", [])))
        self.minimumPay.set(str(s.get("min_hourly_pay", 0)))
        self.minimumMatch.set(str(round(s.get("min_keyword_overlap", 0.05) * 100)))    # 0.05 -> 5
        self.showFolderName()
        # Start on the folder for your current settings if it exists, otherwise the newest one.
        self.refreshWorkspaces(select=main.scanFolderName(self.formValues()))

    def formValues(self):
        """What's in the boxes right now, as plain text (numbers are checked when saving)."""
        return {
            "resume_path": self.resumePath.get().strip(),
            "job_titles": [line.strip() for line in self.titlesText.get("1.0", "end").splitlines() if line.strip()],
            "candidate_notes": self.notes.get().strip(),
            "your_name": self.yourName.get().strip(),
            "city": self.city.get().strip(),
            "state": self.state.get().strip(),
            "rubric": self.rubric.get(),
            "provider": self.provider.get(),
            "remote_only": self.remoteOnly.get(),
            "exclude_title_words": [word.strip() for word in self.excludeWords.get().split(",") if word.strip()],
            "min_hourly_pay": self.minimumPay.get().strip(),
            "min_keyword_overlap": self.minimumMatch.get().strip(),
        }

    def saveSettings(self):
        """Check the boxes, then write config.json. Returns False if something needs fixing."""
        values = self.formValues()
        try:
            pay = float(values["min_hourly_pay"] or 0)
            match = float(values["min_keyword_overlap"] or 0)
        except ValueError:
            messagebox.showerror("Check your numbers", "Minimum pay and minimum match must be numbers.")
            return False
        if pay < 0 or not 0 <= match <= 100:
            messagebox.showerror("Check your numbers", "Minimum pay can't be negative, and match must be 0-100%.")
            return False

        self.settings.update(values)
        self.settings["min_hourly_pay"] = int(pay) if pay == int(pay) else pay     # 25.0 -> 25
        self.settings["min_keyword_overlap"] = round(match / 100, 3)              # 5 -> 0.05
        self.configFile.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        self.savedValues = self.formValues()
        self.status.config(text=f"Saved {self.configFile.name}")
        return True

    # ------------------------------------------------------------ resume ---

    def pickResume(self):
        chosen = filedialog.askopenfilename(title="Pick your resume", filetypes=resumeFileTypes)
        if not chosen:
            return
        self.resumePath.set(Path(chosen).as_posix())                 # forward slashes, like config.json uses
        if Path(chosen).suffix.lower() in (".pdf", ".docx"):
            messagebox.showinfo("Tip", "PDF and Word resumes work, but columns and text boxes can come out "
                                       "jumbled.\n\nClick 'Check what the AI reads' to make sure it looks right. "
                                       "A .tex or .html copy of your resume is the safest choice.")

    def readResumeText(self):
        """Your resume as the AI sees it. Shows a message and returns None if it can't be read."""
        if not self.resumePath.get().strip():
            messagebox.showwarning("No resume", "Pick your resume file first (Browse...).")
            return None
        try:
            return main.readResume(main.findResume({"resume_path": self.resumePath.get().strip()}))
        except SystemExit as problem:                               # readResume stops with a message
            messagebox.showerror("Can't read resume", str(problem))
            return None

    def showResumeText(self):
        text = self.readResumeText()
        if text is None:
            return
        popup = tk.Toplevel(self.root)
        popup.title("What the AI reads from your resume")
        box = tk.Text(popup, wrap="word", width=90, height=35)
        box.pack(fill="both", expand=True)
        box.insert("1.0", text)
        box.config(state="disabled")

    # ------------------------------------------------- title suggestions ---

    def suggestTitles(self):
        if self.readResumeText() is None or not self.saveSettings():
            return
        self.writeLog("Asking the AI for job titles that fit your resume (1 AI call)...\n")

        def work():
            config = main.loadConfig(self.configFile, needTitles=False)
            resumeText = main.readResume(main.findResume(config))
            return ai.suggestTitles(resumeText, config)

        self.runInBackground(work, whenDone=self.showSuggestions)

    def showSuggestions(self, suggestions):
        """A small window with a checkbox per suggested title. Ticked ones get added to your list."""
        current = {title.lower() for title in self.formValues()["job_titles"]}
        popup = tk.Toplevel(self.root)
        popup.title("Suggested job titles")
        ttk.Label(popup, padding=8, text="Tick the titles you want to search for, then click Add.").pack(anchor="w")

        ticks = []
        for suggestion in suggestions:
            alreadyHave = suggestion["title"].lower() in current
            ticked = tk.BooleanVar(value=False)
            row = ttk.Frame(popup, padding=(8, 2))
            row.pack(fill="x")
            box = ttk.Checkbutton(row, text=suggestion["title"] + ("   (already in your list)" if alreadyHave else ""),
                                  variable=ticked)
            box.pack(anchor="w")
            if alreadyHave:
                box.state(["disabled"])
            ttk.Label(row, text=suggestion["why"], foreground="#666", wraplength=520).pack(anchor="w", padx=(22, 0))
            ticks.append((suggestion["title"], ticked))

        def addTicked():
            chosen = [title for title, ticked in ticks if ticked.get()]
            existing = self.titlesText.get("1.0", "end").strip()
            self.titlesText.delete("1.0", "end")
            self.titlesText.insert("1.0", "\n".join(filter(None, [existing, *chosen])))
            popup.destroy()
            if chosen:
                self.status.config(text=f"Added {len(chosen)} titles - click Save settings to keep them")

        buttons = ttk.Frame(popup, padding=8)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Add ticked titles", command=addTicked).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=popup.destroy).pack(side="left", padx=6)

    # --------------------------------------------------------- Options ---

    def openOptionsWindow(self):
        """Options > Options...: the AI settings and your name, in two tabs.
        Changes only count when you click Save; Cancel leaves everything as it was."""
        popup = tk.Toplevel(self.root)
        popup.title("Options")
        popup.transient(self.root)                            # stays on top of the main window
        tabs = ttk.Notebook(popup)
        tabs.pack(fill="both", expand=True, padx=8, pady=8)

        # Working copies: the main window only changes if you click Save.
        provider = tk.StringVar(value=self.provider.get())
        rubric = tk.StringVar(value=self.rubric.get())
        yourName = tk.StringVar(value=self.yourName.get())

        # ---- AI tab ----
        aiTab = ttk.Frame(tabs, padding=10)
        tabs.add(aiTab, text="AI")
        aiTab.columnconfigure(3, weight=1)
        ttk.Label(aiTab, text="AI provider").grid(row=0, column=0, sticky="w")
        ttk.Combobox(aiTab, textvariable=provider, values=list(aiNames), state="readonly",
                     width=10).grid(row=0, column=1, sticky="w", padx=(6, 0))
        ttk.Button(aiTab, text="API keys...", command=self.openKeysWindow).grid(row=0, column=2, padx=(6, 0))
        ttk.Label(aiTab, foreground="#666", wraplength=460,
                  text="gemini: free key, a bit slower.  claude: paid key.  mock: no AI and no key - "
                       "fake scores, only for trying the program out."
                  ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(2, 10))

        # Rubric = the AI's scoring instructions (a .md file in the rubrics folder).
        rubrics = main.listRubrics()
        if rubric.get() not in rubrics:                      # your own file path from config.json
            rubrics.append(rubric.get())
        ttk.Label(aiTab, text="Scoring rules (rubric)").grid(row=2, column=0, sticky="w")
        ttk.Combobox(aiTab, textvariable=rubric, values=rubrics, state="readonly",
                     width=10).grid(row=2, column=1, sticky="w", padx=(6, 0))
        ttk.Button(aiTab, text="Open rubrics folder",
                   command=lambda: openWithSystem(main.projectFolder / "rubrics")).grid(row=2, column=2, padx=(6, 0))
        ttk.Label(aiTab, foreground="#666", wraplength=460,
                  text="The instructions the AI follows when it scores each job: what to compare, how strict "
                       "to be, and when to say Interview, Maybe or Reject. \"general\" works for any field. "
                       "To add your own, put a .md file in the rubrics folder and reopen this window. "
                       "Changing it re-scores every job on the next run."
                  ).grid(row=3, column=0, columnspan=4, sticky="w", pady=(2, 10))

        ttk.Label(aiTab, text="Notes for the AI about you").grid(row=4, column=0, columnspan=4, sticky="w")
        notesBox = tk.Text(aiTab, height=5, width=60, wrap="word", font="TkDefaultFont")
        notesBox.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(2, 0))
        notesBox.insert("1.0", self.notes.get())
        ttk.Label(aiTab, foreground="#666",
                  text="Things not on your resume: a cert in progress, pay you want, schedule, relocation.\n"
                       "Changing notes re-scores every job on the next run."
                  ).grid(row=6, column=0, columnspan=4, sticky="w", pady=(2, 0))

        # ---- You tab ----
        youTab = ttk.Frame(tabs, padding=10)
        tabs.add(youTab, text="You")
        youTab.columnconfigure(0, weight=1)
        ttk.Label(youTab, text="Your name (optional)").grid(row=0, column=0, sticky="w")
        ttk.Entry(youTab, textvariable=yourName, width=30).grid(row=1, column=0, sticky="w", pady=(2, 0))
        ttk.Label(youTab, foreground="#666",
                  text="Added to the end of your results folder's name, e.g. ...-SANANTONIO-TX-DELTON."
                  ).grid(row=2, column=0, sticky="w", pady=(2, 0))

        def saveAndClose():
            self.provider.set(provider.get())
            self.rubric.set(rubric.get())
            self.yourName.set(yourName.get())
            self.notes.set(notesBox.get("1.0", "end").strip())
            if self.saveSettings():                           # writes config.json
                popup.destroy()

        buttons = ttk.Frame(popup, padding=(8, 0, 8, 8))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Save", command=saveAndClose).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=popup.destroy).pack(side="left", padx=6)

    # -------------------------------------------------------- API keys ---

    def openKeysWindow(self):
        """A small window to view and change the keys in .env. Keys are hidden unless you tick Show."""
        popup = tk.Toplevel(self.root)
        popup.title("API keys")
        popup.columnconfigure(1, weight=1)
        ttk.Label(popup, padding=(8, 8, 8, 4), wraplength=520,
                  text="Paste each key in its box. They're saved in the .env file in this folder. You only need the AI you use plus JSearch."
                  ).grid(row=0, column=0, columnspan=2, sticky="w")

        keyBoxes = {}                                         # name -> its text variable
        entries = []
        row = 1
        for number, ((name, label, description), value) in enumerate(zip(apiKeys, readKeys(self.envFile).values())):
            if number in (0, recommendedKeyCount):            # headings: what most people need, then the rest
                heading = "Recommended" if number == 0 else "Other options (optional)"
                ttk.Label(popup, text=heading, font=("TkDefaultFont", 10, "bold")
                          ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=(10, 0))
                row += 1
            ttk.Label(popup, text=label).grid(row=row, column=0, sticky="w", padx=8, pady=(6, 0))
            keyBoxes[name] = tk.StringVar(value=value)
            entry = ttk.Entry(popup, textvariable=keyBoxes[name], show="•", width=55)
            entry.grid(row=row, column=1, sticky="ew", padx=8, pady=(6, 0))
            entries.append(entry)
            savedAs = "OPENWEBNINJA_API_KEY or RAPIDAPI_KEY" if name == "OPENWEBNINJA_API_KEY" else name
            ttk.Label(popup, text=f"{description}\nSaved in .env as {savedAs}", foreground="#666"
                      ).grid(row=row + 1, column=1, sticky="w", padx=8)
            row += 2

        showKeys = tk.BooleanVar(value=False)
        ttk.Checkbutton(popup, text="Show keys", variable=showKeys,
                        command=lambda: [entry.config(show="" if showKeys.get() else "•") for entry in entries]
                        ).grid(row=row, column=1, sticky="w", padx=8, pady=(8, 0))

        def saveAndClose():
            newKeys = sortJSearchKey({name: box.get().strip() for name, box in keyBoxes.items()})
            saveKeys(newKeys, self.envFile)
            for name, value in newKeys.items():               # use the new keys right away,
                if value:                                     # without restarting the program
                    os.environ[name] = value
                else:
                    os.environ.pop(name, None)
            ai.geminiClient = None                            # make Gemini start over with the new key
            popup.destroy()
            self.status.config(text="API keys saved to .env")

        buttons = ttk.Frame(popup, padding=8)
        buttons.grid(row=row + 1, column=0, columnspan=2, sticky="w")
        ttk.Button(buttons, text="Save keys", command=saveAndClose).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=popup.destroy).pack(side="left", padx=6)

    # -------------------------------------------------------- running ---

    def findOnly(self):
        """Search for jobs and save them, but don't ask the AI to score them (no AI calls)."""
        self.findJobs(alsoScore=False)

    def findAndScore(self):
        self.findJobs(alsoScore=True)

    def findJobs(self, alsoScore):
        """Search every title. New jobs go into the folder for your current settings
        (the green 'New searches go to' line), which then becomes the workspace."""
        if not self.saveSettings():
            return
        titles = self.settings["job_titles"]
        if not titles:
            messagebox.showwarning("No job titles", "Add at least one job title (or click 'Suggest titles').")
            return
        if self.settings.get("sources", {}).get("jsearch", {}).get("enabled") and not messagebox.askyesno(
                "Use search requests?",
                f"This searches each of your {len(titles)} titles, which uses {len(titles)} JSearch requests "
                f"(the free plan has 200 a month).\n\nContinue?"):
            return

        def work():
            config = main.loadConfig(self.configFile)
            saved = main.loadSaved(config)
            print(f"Finding jobs for outputs/{config['scanName']} ...")
            main.gather(config, saved)
            if alsoScore:
                main.evaluate(config, saved)
            else:
                print("Not scored yet. Click 'Score workspace jobs' when you're ready.")
            main.writeReport(config, saved)
            return config["scanName"]

        def whenDone(folderName):
            self.refreshWorkspaces(select=folderName)       # the folder just searched becomes the workspace
            self.reportIsReady()

        self.runInBackground(work, whenDone=whenDone)

    def scoreSaved(self):
        """Score the jobs in the workspace folder's jobs.json (no search requests).
        Also applies changed filters (like minimum pay) to jobs already scored."""
        workspace = self.workspacePath()
        if workspace is None:
            messagebox.showwarning("No workspace", "Pick a workspace folder first, or click 'Find jobs'.")
            return
        if not self.saveSettings():
            return

        def work():
            config = main.loadConfig(self.configFile, needTitles=False)
            config["workspace"] = workspace
            saved = main.loadSaved(config)
            print(f"Scoring jobs in {workspace.name} ...")
            main.evaluate(config, saved)
            main.writeReport(config, saved)

        self.runInBackground(work, whenDone=lambda result: (self.showWorkspaceInfo(), self.reportIsReady()))

    def reportIsReady(self):
        if messagebox.askyesno("Done", "The report is ready. Open it now?"):
            self.openReport()

    def runInBackground(self, work, whenDone=None):
        """Run work() in a background thread so the window doesn't freeze.
        Its print() output goes to the log box. whenDone(result) runs after, if it worked."""
        if self.busy:
            messagebox.showinfo("Busy", "Still working on the last thing - wait for it to finish.")
            return
        self.setBusy(True)

        def thread():
            with redirect_stdout(QueueWriter(self.messages)):
                try:
                    result = work()
                    self.messages.put(("finished", whenDone, result))
                except SystemExit as stop:                   # main.py stops with a message on problems
                    self.messages.put(("failed", str(stop), None))
                except Exception as error:
                    self.messages.put(("failed", f"{type(error).__name__}: {error}", None))

        threading.Thread(target=thread, daemon=True).start()

    def checkMessages(self):
        """Runs 10 times a second: move anything from the background thread onto the screen."""
        while not self.messages.empty():
            kind, payload, result = self.messages.get()
            if kind == "log":
                self.writeLog(payload)
            elif kind == "finished":
                self.setBusy(False)
                if payload:
                    payload(result)
            elif kind == "failed":
                self.setBusy(False)
                self.writeLog(f"Stopped: {payload}\n")
                messagebox.showerror("Something went wrong", payload)
        self.timer = self.root.after(100, self.checkMessages)

    def setBusy(self, busy):
        self.busy = busy
        for button in [*self.runButtons, self.suggestButton]:
            button.state(["disabled"] if busy else ["!disabled"])
        self.status.config(text="Working... (details in the log)" if busy else "")
        self.root.config(cursor="watch" if busy else "")

    def writeLog(self, text):
        self.log.config(state="normal")
        self.log.insert("end", text)
        self.log.see("end")                                  # scroll to the newest line
        self.log.config(state="disabled")

    # ---------------------------------------------------- files + closing ---

    def outputFolder(self):
        return main.projectFolder / self.settings.get("output_dir", "outputs")

    def showFolderName(self):
        """Update the green 'New searches go to' line under the settings."""
        name = main.scanFolderName(self.formValues())
        self.folderPreview.config(text=f"New searches go to: outputs/{name}")

    # A workspace is a folder with a jobs.json in it. Folders inside outputs are shown by
    # name; one picked from somewhere else with Browse is shown by its full path.

    def workspacePath(self):
        text = self.workspace.get().strip()
        if not text:
            return None
        return Path(text) if Path(text).is_absolute() else self.outputFolder() / text

    def refreshWorkspaces(self, select=None):
        """Fill the workspace list with the search folders in outputs, newest first."""
        folders = [folder for folder in self.outputFolder().glob("*") if (folder / "jobs.json").exists()]
        folders.sort(key=lambda folder: (folder / "jobs.json").stat().st_mtime, reverse=True)
        names = [folder.name for folder in folders]
        self.workspaceChoice["values"] = names
        if select in names:
            self.workspace.set(select)
        elif self.workspace.get() not in names and not Path(self.workspace.get()).is_absolute():
            self.workspace.set(names[0] if names else "")      # newest, or nothing yet
        self.showWorkspaceInfo()

    def showWorkspaceInfo(self):
        """The grey line under the workspace: how many jobs it has and how many are scored."""
        workspace = self.workspacePath()
        if workspace is None:
            self.workspaceInfo.config(text="No workspace yet - 'Find jobs' makes one.")
            return
        try:
            saved = json.loads((workspace / "jobs.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.workspaceInfo.config(text="Can't read this folder's jobs.json.")
            return
        scored = {key.split("|")[1] for key, result in saved["results"].items() if result["status"] == "done"}
        info = f"{len(saved['postings'])} jobs found · {len(scored)} scored by the AI"
        searchSettings = self.readSearchSettings()
        if searchSettings:
            info += f" · searched {searchSettings.get('searched_on', '')} for: {', '.join(searchSettings['job_titles'])}"
        else:
            info += " · no saved settings (this search ran before settings were saved)"
        self.workspaceInfo.config(text=info)
        self.loadSettingsButton.state(["!disabled"] if searchSettings else ["disabled"])

    def readSearchSettings(self):
        """The workspace's settings.json (the settings its search used), or None."""
        workspace = self.workspacePath()
        try:
            return json.loads((workspace / "settings.json").read_text(encoding="utf-8"))
        except (TypeError, OSError, json.JSONDecodeError):
            return None

    def loadSearchSettings(self):
        """Put the workspace's saved search settings into the boxes. Nothing is saved
        until you click Save settings, so you can look first."""
        searchSettings = self.readSearchSettings()
        if not searchSettings:
            return
        workspaceName = self.workspace.get()
        for key in main.searchSettingKeys:
            if key in searchSettings:
                self.settings[key] = searchSettings[key]
        self.fillForm()
        self.workspace.set(workspaceName)                    # stay on the workspace you loaded from
        self.showWorkspaceInfo()
        self.status.config(text="Loaded that search's settings - click Save settings to keep them")

    def pickWorkspace(self):
        chosen = filedialog.askdirectory(title="Pick a search folder (one with a jobs.json in it)",
                                         initialdir=self.outputFolder())
        if not chosen:
            return
        chosen = Path(chosen)
        if not (chosen / "jobs.json").exists():
            messagebox.showwarning("No jobs.json", f"{chosen.name} has no jobs.json, so it isn't a search folder.")
            return
        inOutputs = chosen.parent.resolve() == self.outputFolder().resolve()
        self.workspace.set(chosen.name if inOutputs else str(chosen))
        self.showWorkspaceInfo()

    def openWorkspaceFolder(self):
        workspace = self.workspacePath()
        if workspace and workspace.exists():
            openWithSystem(workspace)
        else:
            messagebox.showinfo("No workspace", "No workspace folder yet. Click 'Find jobs' first.")

    def openOutputFolder(self):
        self.outputFolder().mkdir(parents=True, exist_ok=True)
        openWithSystem(self.outputFolder())

    def openReport(self):
        """Open the workspace folder's report.html."""
        workspace = self.workspacePath()
        if workspace and (workspace / "report.html").exists():
            openWithSystem(workspace / "report.html")
        else:
            messagebox.showinfo("Not found", "No report in this workspace yet. Click 'Find jobs' first.")

    def openFile(self, path, missing=None):
        if path.exists():
            openWithSystem(path)
        else:
            messagebox.showinfo("Not found", missing or f"{path.name} doesn't exist yet. Save your settings first.")

    def closeWindow(self):
        if self.formValues() != self.savedValues:
            answer = messagebox.askyesnocancel("Unsaved changes", "Save your settings before closing?")
            if answer is None:                               # Cancel: stay open
                return
            if answer and not self.saveSettings():
                return
        self.root.after_cancel(self.timer)                   # stop the 10-times-a-second check
        self.root.destroy()


def start(configFile=None):
    root = tk.Tk()
    JobMatchWindow(root, configFile)
    root.mainloop()


if __name__ == "__main__":
    start()
