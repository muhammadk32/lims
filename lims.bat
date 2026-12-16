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
REM      (shown in a popup + saved to tunnel_url.txt —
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
REM Runs MINIMIZED, output logged to certs\tunnel.log so the
REM watcher below can extract the public URL and show it to you.
if not exist "certs\cloudflared.exe" goto no_tunnel
echo [3/4] Starting Cloudflare tunnel (minimized)...
if exist "certs\tunnel.log" del "certs\tunnel.log" >nul 2>&1
start "LabMS Tunnel" /min cmd /c "cd /d %~dp0 && certs\cloudflared.exe tunnel --url https://localhost:5000 --no-autoupdate > certs\tunnel.log 2>&1"
echo       The public URL will pop up on screen automatically
echo       and be saved to tunnel_url.txt when ready.
goto tunnel_done
:no_tunnel
echo [3/4] cloudflared.exe not found - skipping remote tunnel.
:tunnel_done

REM --- Start Flask server in THIS window (blocks) ---
echo [4/4] Starting server...
echo.
echo   Channels:
echo     This PC (Chrome):  https://localhost:5000
echo     Same Wi-Fi phone:  https://192.168.1.74:5000
echo     Mobile data:       popup / tunnel_url.txt
echo.
echo   Chrome will open automatically once the server
echo   is fully ready (migrations can take ~30s).
echo.

REM Watcher (hidden): opens Chrome once port 5000 answers, then
REM scans certs\tunnel.log for the public trycloudflare URL,
REM saves it to tunnel_url.txt and pops a notification with it.
start "LabMS - Watcher" powershell -NoProfile -WindowStyle Hidden -Command "$ok=$false; for($i=0;$i -lt 90;$i++){ try { $c=New-Object Net.Sockets.TcpClient; $c.Connect('localhost',5000); $c.Close(); $ok=$true; break } catch { Start-Sleep -Seconds 2 } }; if($ok){ Start-Process 'chrome.exe' 'https://localhost:5000' }; $log='%~dp0certs\tunnel.log'; $url=''; for($i=0;$i -lt 60 -and -not $url;$i++){ if(Test-Path $log){ $m=Select-String -Path $log -Pattern 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' | Select-Object -First 1; if($m){ $url=$m.Matches[0].Value } }; if(-not $url){ Start-Sleep -Seconds 2 } }; if($url){ $url | Out-File '%~dp0tunnel_url.txt' -Encoding ascii; Start-Process msg -ArgumentList '*','/TIME:120',('LabMS remote access URL (mobile data): '+$url) -ErrorAction SilentlyContinue }"

python app.py

echo.
echo ============================================
echo   LabMS has stopped.
echo ============================================
pause
