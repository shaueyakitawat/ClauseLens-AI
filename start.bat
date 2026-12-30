@echo off
setlocal EnableExtensions
title ClauseLens AI Launcher

set "ROOT=%~dp0"
set "PYTHON=%ROOT%backend\.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [ERROR] Python virtual environment not found at: %PYTHON%
    echo Create it first: python -m venv backend\.venv
    pause
    exit /b 1
)

echo ==================================================
echo  ClauseLens AI - Local Development Startup
echo ==================================================

REM Check backend port 8000 before starting to avoid duplicate servers
netstat -ano | findstr ":8000 " | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL%==0 (
    echo [OK] FastAPI backend already running on http://127.0.0.1:8000
) else (
    echo [START] Launching FastAPI backend on http://127.0.0.1:8000 ...
    start "ClauseLens Backend (8000)" cmd /k "cd /d "%ROOT%" && "%PYTHON%" -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000"
)

REM Check frontend port 5173 before starting to avoid duplicate servers
netstat -ano | findstr ":5173 " | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL%==0 (
    echo [OK] Vite frontend already running on http://127.0.0.1:5173
) else (
    echo [START] Launching Vite frontend on http://127.0.0.1:5173 ...
    start "ClauseLens Frontend (5173)" cmd /k "cd /d "%ROOT%" && npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173"
)

echo.
echo  Frontend URL:   http://127.0.0.1:5173
echo  Backend URL:    http://127.0.0.1:8000
echo  API Docs URL:   http://127.0.0.1:8000/docs
echo.
echo Close the spawned Backend/Frontend windows to stop those servers.
endlocal
