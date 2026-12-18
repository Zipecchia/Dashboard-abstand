@echo off
cd /d "%~dp0"
echo Avvio del Server Scientific Emotion Recognition...
echo Ascolto su ws://127.0.0.1:8765 per TouchDesigner
echo Premi Ctrl+C per fermare il server.
echo.
.venv\Scripts\python.exe scientific_emotion_server.py
pause
