@echo off
set "PORTBUSY=0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /R /C:":5000 .*LISTENING"') do set PORTBUSY=1
if "%PORTBUSY%"=="1" (
    echo [!] Port 5000 already in use - stopping the old LabMS server...
    for /f "tokens=5" %%p in ('netstat -ano ^| findstr /R /C:":5000 .*LISTENING"') do taskkill /PID %%p /F >nul 2>&1
    timeout /t 2 >nul
    echo     Done - port is free.
)
echo AFTER
