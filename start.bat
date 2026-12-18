@echo off
cd /d "%~dp0"
py factuur_tool.py
if errorlevel 1 pause
