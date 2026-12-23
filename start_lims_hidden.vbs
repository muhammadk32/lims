REM LabMS hidden launcher — runs the server batch file with no window.
Set sh = CreateObject("Wscript.Shell")
sh.Run """E:\Lims\lab_management_system\run_server_hidden.bat""", 0, False
