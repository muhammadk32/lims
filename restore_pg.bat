@echo off
cd /d "%~dp0"
call venv\Scripts\activate.bat
set PYTHONUTF8=1

REM Make sure PostgreSQL client tools (psql) are on PATH
where psql >nul 2>nul
if errorlevel 1 (
    if exist "C:\Program Files\PostgreSQL\16\bin" set "PATH=C:\Program Files\PostgreSQL\16\bin;%PATH%"
    if exist "C:\Program Files\PostgreSQL\17\bin" set "PATH=C:\Program Files\PostgreSQL\17\bin;%PATH%"
    if exist "E:\pgsql17\pgsql\bin" set "PATH=E:\pgsql17\pgsql\bin;%PATH%"
)

if "%~1"=="" (
    echo Usage: restore_pg.bat ^<backup-file^> [--yes]
    exit /b 1
)
python -m scripts.restore %*
