@echo off
rem Essayer le reseau de demonstration, en simulation, dans un dossier separe "demo"
rem (vos propres donnees ne sont pas touchees). Interface : http://localhost:8081
cd /d "%~dp0"
if not exist demo mkdir demo
copy /y *.py demo\ >nul
xcopy /y /q /e /i web demo\web >nul
if not exist demo\reseau.json copy /y exemple\*.json demo\ >nul
cd demo
python app.py --sim --web-port 8081
pause
