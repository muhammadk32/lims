@echo off
REM LabMS hidden server launcher — no console window (called by start_lims_hidden.vbs)
cd /d "%~dp0"

REM Skip if a LabMS server is already listening on port 5000
netstat -ano | findstr /R /C:":5000 .*LISTENING" >nul 2>&1
if not errorlevel 1 exit /b 0

set "LABMS_SSL_CERT=%~dp0certs\cert.pem"
set "LABMS_SSL_KEY=%~dp0certs\key.pem"
venv\Scripts\pythonw.exe app.py
