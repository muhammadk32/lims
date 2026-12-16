@echo off
REM ============================================
REM  LabMS One-Click Launcher — ALL CHANNELS
REM  --------------------------------------------
REM  Channel 1 (this PC / Chrome):
REM      https://localhost:5000
REM  Channel 2 (phones on same Wi-Fi):
REM      https://192.168.1.74:5000
REM  Channel 3 (mobile data / anywhere):
REM      https://<random>.trycloudflare.com
REM      (printed in the "LabMS Tunnel" window —
REM       changes every restart)
REM
REM  One HTTPS server covers channels 1+2 because
REM  the mkcert cert includes localhost + LAN IP.
REM ============================================

title LabMS - All Channels (Desktop + WiFi + Internet)
cd /d "%~dp0"

set LABMS_SSL_CERT=%~dp0certs\cert.pem
set LABMS_SSL_KEY=%~dp0certs\key.pem

if not exist "%LABMS_SSL_CERT%" (
    echo [X] Missing certs\cert.pem — run the mkcert setup first.
    pause
    exit /b 1
)

REM --- Activate virtual environment ---
if exist "venv\Scripts\activate.bat" (
    echo [1/4] Activating virtual environment...
    call venv\Scripts\activate.bat
) else (
    echo [!] No venv found. Using system Python.
)

REM --- Install dependencies (first run only) ---
if not exist "venv\.installed" (
    echo [2/4] Installing dependencies...
    pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [X] Failed to install dependencies.
        pause
        exit /b 1
    )
    echo done > venv\.installed
) else (
    echo [2/4] Dependencies already installed. Skipping.
)

REM --- Free port 5000 if an old LabMS instance is still running ---
set "PORTBUSY=0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /R /C:":5000 .*LISTENING"') do set PORTBUSY=1
if "%PORTBUSY%"=="1" (
    echo [!] Port 5000 already in use - stopping the old LabMS server...
    for /f "tokens=5" %%p in ('netstat -ano ^| findstr /R /C:":5000 .*LISTENING"') do taskkill /PID %%p /F >nul 2>&1
    timeout /t 2 >nul
    echo     Done - port is free.
)

REM --- Cloudflare tunnel (channel 3: mobile data) ---
if exist "certs\cloudflared.exe" (
    echo [3/4] Starting Cloudflare tunnel in a separate window...
    start "LabMS Tunnel - Remote Access" cmd /k "cd /d %~dp0 && certs\cloudflared.exe tunnel --url https://localhost:5000 --no-autoupdate"
    echo       Look for the https://....trycloudflare.com URL
    echo       printed in the tunnel window.
) else (
    echo [3/4] cloudflared.exe not found - skipping remote tunnel.
)

REM --- Start Flask server in THIS window (blocks) ---
echo [4/4] Starting server...
echo.
echo   Channels:
echo     This PC (Chrome):  https://localhost:5000
echo     Same Wi-Fi phone:  https://192.168.1.74:5000
echo     Mobile data:       see tunnel window URL
echo.
echo   Chrome will open automatically once the server
echo   is fully ready (migrations can take ~30s).
echo.

REM Watcher: poll port 5000, open Chrome the moment it answers.
start "LabMS - Opening Browser" powershell -NoProfile -WindowStyle Hidden -Command "$ok=$false; for($i=0;$i -lt 90;$i++){ try { $c=New-Object Net.Sockets.TcpClient; $c.Connect('localhost',5000); $c.Close(); $ok=$true; break } catch { Start-Sleep -Seconds 2 } }; if($ok){ Start-Process 'chrome.exe' 'https://localhost:5000' }"

python app.py

echo.
echo ============================================
echo   LabMS has stopped.
echo ============================================
pause
