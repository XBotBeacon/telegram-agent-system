@echo off
cd /d "%~dp0"
rem One Google sign-in for personal Gmail (read-only) and Google Calendar.
".venv\Scripts\python.exe" -B local_gmail.py connect
pause
