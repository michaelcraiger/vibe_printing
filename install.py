#!/usr/bin/env python3
"""Install what vibe_printing needs: Python packages (in .venv, next to this file) and two apps."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
APPS = {  # name -> how to install it on each system, and where to download it by hand
    "OrcaSlicer": {
        "darwin": ["brew", "install", "--cask", "orcaslicer"],
        "win32": ["winget", "install", "-e", "--id", "SoftFever.OrcaSlicer"],
        "page": "https://www.orcaslicer.com/download/",
    },
    "OpenSCAD": {
        "darwin": ["brew", "install", "--cask", "openscad@snapshot"],
        "page": "https://openscad.org/downloads.html#snapshots",
    },
}
# Bambu's, Flashforge's, and the filaments that Flashforge's build on.
PRESETS = ["BBL", "Flashforge", "OrcaFilamentLibrary"]


def fetch_presets(slicer):
    """Download the printer presets that match this OrcaSlicer, which packs its own into one unreadable file."""
    about = subprocess.run([slicer, "--help"], capture_output=True, text=True, check=False).stdout
    version = re.search(r"OrcaSlicer-(\d+\.\d+\.\d+)", about)
    if not version or not shutil.which("git"):
        return
    print(f"Downloading the printer presets for OrcaSlicer {version[1]}...")
    with tempfile.TemporaryDirectory() as folder:
        clone = ["git", "clone", "--quiet", "--depth=1", "--filter=blob:none", "--sparse", "-c", "advice.detachedHead=false"]
        source = ["--branch", f"v{version[1]}", "https://github.com/OrcaSlicer/OrcaSlicer", folder]
        wanted = [f"resources/profiles/{name}" for name in PRESETS]
        pick = ["git", "-C", folder, "sparse-checkout", "set", *wanted]
        if any(subprocess.run(command, check=False).returncode for command in (clone + source, pick)):
            return
        profiles = Path(folder) / "resources/profiles"
        for name in PRESETS:
            shutil.copytree(profiles / name, HERE / ".orca" / name, dirs_exist_ok=True)
            shutil.copy(profiles / f"{name}.json", HERE / f".orca/{name}.json")


def main():
    if sys.version_info < (3, 10):
        sys.exit("This needs Python 3.10 or newer: https://www.python.org/downloads/")

    print("1/2 Installing Python packages...")
    venv.create(HERE / ".venv", with_pip=True)
    python = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [python, "-m", "pip", "install", "--quiet", "-r", HERE / "requirements.txt"], check=True
    )

    print("2/2 Looking for OrcaSlicer and OpenSCAD...")
    from vibe_printing import YeetError, find_ai, find_openscad, find_profiles, find_slicer

    def problem(check):
        try:
            check()
        except YeetError as e:
            return str(e)

    def ready_slicer():
        slicer = find_slicer()
        if any(problem(lambda: find_profiles(slicer, printer)) for printer in ("A1", "AD5X")):
            fetch_presets(slicer)
        for printer in ("A1", "AD5X"):
            find_profiles(slicer, printer)

    checks = {"OrcaSlicer": ready_slicer, "OpenSCAD": find_openscad}
    finders = {"OrcaSlicer": find_slicer, "OpenSCAD": find_openscad}
    for name, check in checks.items():
        command = APPS[name].get(sys.platform)
        if problem(finders[name]) and command and shutil.which(command[0]):
            print("Not found, installing it with:", " ".join(command))
            subprocess.run(command, check=False)
        if left := problem(check):
            print(f"\nStill to do: {left}\nDownload: {APPS[name]['page']}\n")
        else:
            print(f"{name} is ready.")
    if left := problem(find_ai):
        print(f"\nStill to do: {left}")
    else:
        print(f"{Path(find_ai()[0]).stem} will do the designing.")
    run = f'"{python}" "{HERE / "vibe_printing.py"}"' if os.name == "nt" else "./vibe"
    print(f"\nNext, connect your printer:\n  {run} --setup")
    print(f'Then make something:\n  {run} "a hook for my headphones"')


if __name__ == "__main__":
    main()
