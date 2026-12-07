@echo off
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --noconsole --uac-admin --name PowerControl powercontrol.py
echo Fatto: trovi PowerControl.exe nella cartella dist
pause
