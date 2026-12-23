@echo off
REM ============================================
REM  LabMS HTTPS Launcher — for mobile/PWA access
REM  Serves https://<PC-IP>:5000 using certs\
REM  First phone visit shows a cert warning —
REM  tap Advanced -> Proceed once.
REM ============================================

title LabMS HTTPS (Mobile)
cd /d "%~dp0"

set LABMS_SSL_CERT=%~dp0certs\cert.pem
set LABMS_SSL_KEY=%~dp0certs\key.pem

if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
)

echo.
echo  Mobile URL: https://192.168.1.199:5000
echo  (If your PC IP changed, check with: ipconfig)
echo.
python app.py

pause
