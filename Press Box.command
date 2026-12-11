#!/bin/bash
# Double-click to open the Press Box menu: pick any OOTP save, set your favorite team, build or auto-update.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up Python packages (one time) ..."
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || { echo "Setup failed."; read -r; exit 1; }
fi
.venv/bin/python -m pressbox
echo
read -r -p "Press Enter to close this window."
