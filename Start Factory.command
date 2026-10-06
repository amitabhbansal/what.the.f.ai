#!/usr/bin/env bash
# Double-click in Finder to start (or resume) the factory and open the dashboard.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "The factory isn't installed yet — double-click \"Install.command\" first."
  read -r -p "Press Enter to close… " _; exit 1
fi
.venv/bin/python scripts/factory.py resume
sleep 2; open "http://127.0.0.1:8765"
echo "✓ Running. You can close this window — the factory keeps working in the background."
sleep 3
