@echo off
REM ============================================
REM  LabMS One-Click Launcher — ALL CHANNELS
REM  --------------------------------------------
REM  Channel 1 (this PC / Chrome):
REM      https://localhost:5000
REM  Channel 2 (phones on same Wi-Fi):
REM      https://192.168.1.199:5000
REM  Channel 3 (mobile data / anywhere):
REM      https://admin-adl.tail284bdb.ts.net
REM      PERMANENT Tailscale Funnel URL — same link
REM      every time (shown in popup + tunnel_url.txt)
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

REM --- Tailscale Funnel (channel 3: permanent internet URL) ---
REM Gives a fixed https://<pc>.<tailnet>.ts.net address that never
REM changes — required for PWA / Android app install.
set "TSCALE=C:\Program Files\Tailscale\tailscale.exe"
if not exist "%TSCALE%" goto no_tunnel
echo [3/4] Starting Tailscale Funnel (permanent URL)...
"%TSCALE%" up >nul 2>&1
"%TSCALE%" funnel --bg https+insecure://localhost:5000 >nul 2>&1
echo       Permanent URL will pop up on screen and be saved
echo       to tunnel_url.txt.
goto tunnel_done
:no_tunnel
echo [3/4] Tailscale not found - skipping remote tunnel.
:tunnel_done

REM --- Start Flask server in THIS window (blocks) ---
echo [4/4] Starting server...
echo.
echo   Channels:
echo     This PC (Chrome):  https://localhost:5000
echo     Same Wi-Fi phone:  https://192.168.1.199:5000
echo     Mobile data:       https://admin-adl.tail284bdb.ts.net
echo                          (permanent - also in tunnel_url.txt)
echo.
echo   Chrome will open automatically once the server
echo   is fully ready (migrations can take ~30s).
echo.

REM Watcher (hidden): opens Chrome once port 5000 answers, then
REM reads the permanent Tailscale Funnel URL, saves it to
REM tunnel_url.txt and pops a notification with it.
start "LabMS - Watcher" powershell -NoProfile -WindowStyle Hidden -Command "$ok=$false; for($i=0;$i -lt 90;$i++){ try { $c=New-Object Net.Sockets.TcpClient; $c.Connect('localhost',5000); $c.Close(); $ok=$true; break } catch { Start-Sleep -Seconds 2 } }; if($ok){ Start-Process 'chrome.exe' 'https://localhost:5000' }; $ts='C:\Program Files\Tailscale\tailscale.exe'; $url=''; if(Test-Path $ts){ for($i=0;$i -lt 15 -and -not $url;$i++){ try { $j=& $ts status --json | ConvertFrom-Json; $dn=$j.Self.DNSName; if($dn){ $url='https://'+$dn.TrimEnd('.') } } catch {}; if(-not $url){ Start-Sleep -Seconds 2 } } }; if($url){ $url | Out-File '%~dp0tunnel_url.txt' -Encoding ascii; Start-Process msg -ArgumentList '*','/TIME:120',('LabMS permanent URL (any phone, anywhere): '+$url) -ErrorAction SilentlyContinue }"

python app.py

echo.
echo ============================================
echo   LabMS has stopped.
echo ============================================
pause
