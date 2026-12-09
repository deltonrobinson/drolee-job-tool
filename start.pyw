#!/usr/bin/env python3
"""
start.pyw - double-click this to open the drolee's job match tool window.
Works on Windows and Linux. All you need is Python 3.10 or newer.

    Windows: double-click start.pyw  (or run:  python start.pyw)
    Linux:   python3 start.pyw       (or mark it executable once with  chmod +x start.pyw,
                                      then double-click it in your file manager)

The first time, it sets things up for you (takes a minute or two):
    1. makes a private Python folder for this project (.venv)
    2. installs the packages listed in requirements.txt into it
After that it just opens the window. If requirements.txt changes, it installs again.

Why ".pyw"? On Windows that ending means "no black console window".
Linux ignores the ending and uses the #! line at the top instead.
"""
import subprocess
import sys
import threading
from pathlib import Path

projectFolder = Path(__file__).resolve().parent
venvFolder = projectFolder / ".venv"
requirementsFile = projectFolder / "requirements.txt"
installedMarker = venvFolder / "installed-requirements.txt"    # a copy of what we last installed

onWindows = sys.platform == "win32"
if onWindows:
    venvPython = venvFolder / "Scripts" / "python.exe"
    venvWindowPython = venvFolder / "Scripts" / "pythonw.exe"   # same Python, no console window
    hideConsole = subprocess.CREATE_NO_WINDOW                    # keep pip from flashing black windows
else:
    venvPython = venvWindowPython = venvFolder / "bin" / "python"
    hideConsole = 0


def needsSetup():
    """True the first time, or when requirements.txt changed since the last install."""
    if not venvPython.exists() or not installedMarker.exists():
        return True
    return installedMarker.read_text(encoding="utf-8") != requirementsFile.read_text(encoding="utf-8")


def runStep(command):
    """Run one setup command. Raises an error with pip's own message if it fails."""
    result = subprocess.run(command, cwd=projectFolder, capture_output=True, text=True, creationflags=hideConsole)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout).strip()[-1500:])   # the last part says what went wrong


def setUp():
    if not venvPython.exists():
        runStep([sys.executable, "-m", "venv", str(venvFolder)])
    runStep([str(venvPython), "-m", "pip", "install", "--upgrade", "pip"])
    runStep([str(venvPython), "-m", "pip", "install", "-r", str(requirementsFile)])
    installedMarker.write_text(requirementsFile.read_text(encoding="utf-8"), encoding="utf-8")


def openWindow():
    """Start main.py with the project's own Python, then this launcher is done."""
    subprocess.Popen([str(venvWindowPython), str(projectFolder / "main.py")], cwd=projectFolder)


def setUpWithProgressWindow(tk):
    """Show a small 'setting up' window while the install runs in the background."""
    root = tk.Tk()
    root.title("drolee's job match tool - first-time setup")
    message = tk.Label(root, padx=24, pady=20, justify="left",
                       text="Setting up for the first time...\n\nInstalling the packages this program needs.\n"
                            "This takes a minute or two. The main window opens when it's done.")
    message.pack()
    problem = []                                     # the setup thread puts an error here if one happens

    def work():
        try:
            setUp()
        except Exception as error:
            problem.append(str(error))

    worker = threading.Thread(target=work, daemon=True)
    worker.start()

    def checkIfDone():                               # runs every half second
        if worker.is_alive():
            root.after(500, checkIfDone)
        elif problem:
            message.config(text="Setup failed:\n\n" + problem[0][-600:] +
                                "\n\nCheck your internet connection and try again.", fg="#b4232a")
        else:
            openWindow()
            root.destroy()

    root.after(500, checkIfDone)
    root.mainloop()


def main():
    if sys.version_info < (3, 10):
        sys.exit("drolee's job match tool needs Python 3.10 or newer.")
    try:
        import tkinter as tk                         # the window toolkit that comes with Python
    except ImportError:
        sys.exit("Python's window toolkit (tkinter) is missing.\n"
                 "On Ubuntu/Debian install it with:  sudo apt install python3-tk python3-venv")

    if needsSetup():
        setUpWithProgressWindow(tk)
    else:
        openWindow()


if __name__ == "__main__":
    main()
