@echo off
cd /d "%~dp0"
call venv\Scripts\activate.bat
flask db upgrade
waitress-serve --host=0.0.0.0 --port=5000 --threads=8 wsgi:app
