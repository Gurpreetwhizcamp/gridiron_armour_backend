@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
.venv\Scripts\python.exe setup_project.py
if errorlevel 1 goto failed
echo.
echo Setup complete. Now double-click run.bat
pause
exit /b 0
:failed
echo.
echo Setup failed. Copy the error shown above and send it.
pause
exit /b 1
