@echo off
cd /d "%~dp0"
python -m sincro.painel
if errorlevel 1 pause
