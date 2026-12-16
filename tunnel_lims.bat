@echo off
REM ============================================
REM  LabMS Cloudflare Tunnel — access from ANYWHERE
REM  (mobile data, other Wi-Fi, other cities)
REM
REM  PREREQUISITE: lims_https.bat must already be
REM  running (the Flask server on port 5000).
REM
REM  The public https://....trycloudflare.com URL is
REM  printed in this window — it CHANGES every restart.
REM ============================================

title LabMS Tunnel (Remote Access)
cd /d "%~dp0"

echo.
echo  Make sure lims_https.bat is running first!
echo  Look for the line containing "trycloudflare.com" below.
echo.

certs\cloudflared.exe tunnel --url https://localhost:5000 --no-autoupdate

pause
