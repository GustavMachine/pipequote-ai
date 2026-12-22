@echo off
rem Abre PipeQuote AI con los datos propios (config\propio.toml).
cd /d "%~dp0"
if not defined PIPEQUOTE_CONFIG set PIPEQUOTE_CONFIG=config\propio.toml
set CLAVE=
if exist .env set CLAVE=--env-file .env
uv run %CLAVE% streamlit run src/pipequote/ui/app.py %*
pause
