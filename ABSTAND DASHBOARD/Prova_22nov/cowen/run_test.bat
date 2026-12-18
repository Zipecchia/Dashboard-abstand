@echo off
cd /d "%~dp0"
echo Esecuzione Test e Benchmark WebSocket...
echo.
.venv\Scripts\python.exe test_client.py
echo.
pause
