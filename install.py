#!/usr/bin/env python3
"""Install what vibe_printing needs: Python packages (in .venv, next to this file) and two apps."""

import os
import shutil
import subprocess
import sys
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

    checks = {"OrcaSlicer": lambda: find_profiles(find_slicer()), "OpenSCAD": find_openscad}
    for name, check in checks.items():
        command = APPS[name].get(sys.platform)
        if problem(check) and command and shutil.which(command[0]):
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
