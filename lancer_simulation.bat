@echo off
rem Pilotage Z21 : lancement avec une Z21 simulee (aucun materiel necessaire)
cd /d "%~dp0"
python app.py --sim
pause
