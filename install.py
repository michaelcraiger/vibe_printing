#!/usr/bin/env python3
"""Install what bust2bambu needs: Python packages (in .venv, next to this file) and OrcaSlicer."""

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORCA_INSTALLERS = {
    "darwin": ["brew", "install", "--cask", "orcaslicer"],
    "win32": ["winget", "install", "-e", "--id", "SoftFever.OrcaSlicer"],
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

    print("2/2 Looking for OrcaSlicer...")
    from bust2bambu import YeetError, find_profiles, find_slicer

    def ready():
        try:
            find_profiles(find_slicer())
        except YeetError as e:
            return str(e)

    command = ORCA_INSTALLERS.get(sys.platform)
    if ready() and command and shutil.which(command[0]):
        print("Not found, installing it with:", " ".join(command))
        subprocess.run(command, check=False)
    if problem := ready():
        print(f"\nOne thing left to do. {problem}")
        print("Download: https://www.orcaslicer.com/download/")
    else:
        print("OrcaSlicer is ready.")
    print(f'\nNext, connect your printer:\n  "{python}" "{HERE / "bust2bambu.py"}" --setup')


if __name__ == "__main__":
    main()
