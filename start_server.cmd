@echo off
chcp 65001 >nul
set "PYTHONPATH=%~dp0src"
set "CFG=%~dp0apps.yaml"
if not exist "%CFG%" set "CFG=%~dp0apps.example.yaml"
python -m earthdive.server --mode http --config "%CFG%"
