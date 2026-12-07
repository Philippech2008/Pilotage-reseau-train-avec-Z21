#!/bin/sh
# Essayer le reseau de demonstration (simulation) dans un dossier separe "demo" ; interface : http://localhost:8081
cd "$(dirname "$0")" || exit 1
mkdir -p demo && cp ./*.py demo/ && rm -rf demo/web && cp -r web demo/
[ -f demo/reseau.json ] || cp exemple/*.json demo/
cd demo && exec python3 app.py --sim --web-port 8081 "$@"
