@echo off
cd /d "%~dp0"
call backup_pg.bat
powershell -NoProfile -Command "Get-ChildItem 'backups\labms_*.sql' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -Skip 30 | Remove-Item -Force"
powershell -NoProfile -Command "$f = Get-ChildItem 'backups\labms_*.sql' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1; if ($f) { Copy-Item $f.FullName 'G:\My Drive\LabMS_Backups\' -Force; Write-Host ('Uploaded to Drive: ' + $f.Name) }"
