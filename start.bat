@echo off
setlocal
title India Trader
cd /d "%~dp0"
echo ============================================
echo   India Trader - starting up
echo ============================================
echo.

REM ---- 1. Find Python (tries the "py" launcher first, then "python")
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python --version >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo [PROBLEM] Python is not installed, or Windows cannot find it.
  echo.
  echo  1. Go to https://www.python.org/downloads/ and download Python 3.12
  echo  2. Run the installer and TICK the box "Add python.exe to PATH"
  echo  3. Restart your laptop, then double-click start.bat again
  echo.
  echo  Tip: if typing "python" opens the Microsoft Store, turn that off in
  echo  Settings - Apps - Advanced app settings - App execution aliases.
  goto :end
)
echo [OK] Found Python:
%PY% --version
echo.

REM ---- 2. Create the private environment (only the first time)
if not exist ".venv\Scripts\python.exe" (
  echo Creating environment - first run only...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [PROBLEM] Could not create the environment. Copy the message above and send it to me.
    goto :end
  )
)

REM ---- 3. Install the libraries (only if missing)
if not exist ".venv\Scripts\streamlit.exe" (
  echo Installing libraries - takes 1-3 minutes the first time...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo [PROBLEM] Installing libraries failed. Common causes: no internet, or a
    echo company network/proxy blocking downloads. Copy the message above and send it to me.
    goto :end
  )
)

REM ---- 4. Launch
echo.
echo [OK] Opening the app in your browser at http://localhost:8501
echo      Keep this window open while you use the app. Close it to stop.
echo.
".venv\Scripts\python.exe" -m streamlit run app.py
echo.
echo The app stopped. If you saw an error above, copy it and send it to me.

:end
echo.
pause
