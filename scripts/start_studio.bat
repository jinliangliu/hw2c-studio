@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..") do set "ROOT=%%~fI"

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"
if /I "%ACTION%"=="start" goto :do_start
if /I "%ACTION%"=="stop" goto :do_stop
if /I "%ACTION%"=="backend" goto :run_backend
if /I "%ACTION%"=="frontend" goto :run_frontend

echo Usage: %~nx0 [start^|stop^|backend^|frontend] [port] [frontend_port]
echo   start    Stop old instances and launch backend + frontend (default port 6001)
echo   stop     Stop backend and frontend listeners
exit /b 1

REM ---------------------------------------------------------------------------
REM start: validate env, stop old listeners, spawn two console windows, open UI
REM ---------------------------------------------------------------------------
:do_start
set "PORT=%~2"
if "%PORT%"=="" set "PORT=6001"
set "FE_PORT=5173"

if not exist "%ROOT%\hw2c\parser\pipeline.py" (
    echo [studio] ERROR: bundled hw2c engine not found at "%ROOT%\hw2c".
    echo [studio] Run: python scripts\sync_hw2c.py  (from the repo root^)
    pause
    exit /b 1
)

set "VENV=%ROOT%\backend\.venv"
set "VENV_PY=%VENV%\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [studio] Creating backend virtualenv...
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -m venv "%VENV%"
    ) else (
        python -m venv "%VENV%"
    )
)
if not exist "%VENV_PY%" (
    echo [studio] ERROR: failed to create backend virtualenv. Install Python 3.10+ first.
    pause
    exit /b 1
)

"%VENV_PY%" -c "import fastapi, uvicorn, yaml, pydantic" >nul 2>nul
if errorlevel 1 (
    echo [studio] Installing backend dependencies...
    "%VENV_PY%" -m pip install --disable-pip-version-check -q -r "%ROOT%\backend\requirements.txt"
    if errorlevel 1 (
        echo [studio] ERROR: pip install failed.
        pause
        exit /b 1
    )
)

where npm >nul 2>nul
if errorlevel 1 (
    echo [studio] ERROR: npm not found. Install Node.js 18+ first.
    pause
    exit /b 1
)
if not exist "%ROOT%\frontend\node_modules" (
    echo [studio] Installing frontend dependencies ^(npm install^)...
    pushd "%ROOT%\frontend"
    call npm install --no-audit --no-fund
    set "NPM_RC=!errorlevel!"
    popd
    if not "!NPM_RC!"=="0" (
        echo [studio] ERROR: npm install failed.
        pause
        exit /b 1
    )
)

call :kill_port %PORT%
call :kill_port %FE_PORT%

echo [studio] Starting backend on port %PORT% ...
start "HW2C Backend :%PORT%" cmd /k ""%~f0" backend %PORT%"
echo [studio] Starting frontend on port %FE_PORT% ...
start "HW2C Frontend :%FE_PORT%" cmd /k ""%~f0" frontend %PORT% %FE_PORT%"

echo [studio] Waiting for backend health check...
set "WAITED=0"
:wait_health
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://127.0.0.1:%PORT%/api/health'; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; exit 1" >nul 2>nul
if not errorlevel 1 goto :backend_up
set /a WAITED+=1
if !WAITED! GEQ 45 goto :health_timeout
ping -n 2 127.0.0.1 >nul
goto :wait_health

:health_timeout
echo [studio] WARNING: backend did not become healthy within timeout. Check the "HW2C Backend" window.
pause
exit /b 1

:backend_up
echo [studio] Backend is ready.
ping -n 3 127.0.0.1 >nul
start "" "http://localhost:%FE_PORT%/hw2c-studio/studio.html"
echo.
echo   Landing  : http://localhost:%FE_PORT%/hw2c-studio/
echo   Studio   : http://localhost:%FE_PORT%/hw2c-studio/studio.html
echo   API      : http://127.0.0.1:%PORT%
echo   Logs     : see the "HW2C Backend" / "HW2C Frontend" console windows
echo   Stop     : run scripts\stop_studio.bat or close the two windows
echo.
endlocal
exit /b 0

REM ---------------------------------------------------------------------------
REM backend: run uvicorn in the current console (spawned by start)
REM ---------------------------------------------------------------------------
:run_backend
set "PORT=%~2"
if "%PORT%"=="" set "PORT=6001"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONSTARTUP="
set "HW2C_ROOT="
REM Opt-in safety gate for flash + online-debug tools (default off).
set "HW2C_ENABLE_FLASH=1"
title HW2C Backend :%PORT%
cd /d "%ROOT%\backend"
"%ROOT%\backend\.venv\Scripts\python.exe" -m uvicorn app:app --host 0.0.0.0 --port %PORT% --workers 1 --log-level info --timeout-graceful-shutdown 10
echo.
echo [studio] Backend stopped.
exit /b 0

REM ---------------------------------------------------------------------------
REM frontend: run Vite dev server in the current console (spawned by start)
REM ---------------------------------------------------------------------------
:run_frontend
set "API_PORT=%~2"
if "%API_PORT%"=="" set "API_PORT=6001"
set "FE_PORT=%~3"
if "%FE_PORT%"=="" set "FE_PORT=5173"
title HW2C Frontend :%FE_PORT%
set "VITE_API_PROXY_TARGET=http://127.0.0.1:%API_PORT%"
cd /d "%ROOT%\frontend"
call npx vite --host 127.0.0.1 --port %FE_PORT%
echo.
echo [studio] Frontend stopped.
exit /b 0

REM ---------------------------------------------------------------------------
REM stop: kill listeners on backend and frontend ports
REM ---------------------------------------------------------------------------
:do_stop
set "PORT=%~2"
if "%PORT%"=="" set "PORT=6001"
call :kill_port %PORT%
call :kill_port 5173
echo [studio] Stopped services on ports %PORT% and 5173.
endlocal
exit /b 0

REM ---------------------------------------------------------------------------
REM helper: kill listening process(es) on a TCP port
REM ---------------------------------------------------------------------------
:kill_port
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /C:":%~1 " ^| findstr /C:"LISTENING"') do (
    echo [studio] Stopping old process on port %~1 ^(PID %%P^)
    taskkill /PID %%P /F >nul 2>nul
)
exit /b 0
