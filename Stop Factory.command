#!/usr/bin/env bash
# Double-click in Finder to pause the factory (the reel in progress continues later from where it stopped).
cd "$(dirname "$0")" || exit 1
.venv/bin/python scripts/factory.py stop
echo "⏸ Paused. Double-click \"Start Factory.command\" to continue."
sleep 3
