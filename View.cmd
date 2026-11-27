@echo off
cd /d "%~dp0"
python view.py
if errorlevel 1 pause
