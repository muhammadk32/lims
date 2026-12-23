@echo off
cd /d "%~dp0"
call venv\Scripts\activate.bat
set PYTHONUTF8=1

REM Make sure PostgreSQL client tools (pg_dump) are on PATH
where pg_dump >nul 2>nul
if errorlevel 1 (
    if exist "C:\Program Files\PostgreSQL\16\bin" set "PATH=C:\Program Files\PostgreSQL\16\bin;%PATH%"
    if exist "C:\Program Files\PostgreSQL\17\bin" set "PATH=C:\Program Files\PostgreSQL\17\bin;%PATH%"
    if exist "E:\pgsql17\pgsql\bin" set "PATH=E:\pgsql17\pgsql\bin;%PATH%"
)

if "%~1"=="" (
    python -m scripts.backup
) else (
    python -m scripts.backup --name %~1
)
