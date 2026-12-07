#!/bin/sh
# Pilotage Z21 : lancement sur le vrai reseau
cd "$(dirname "$0")" && exec python3 app.py "$@"
