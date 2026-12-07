#!/bin/sh
# Pilotage Z21 : lancement avec une Z21 simulee
cd "$(dirname "$0")" && exec python3 app.py --sim "$@"
