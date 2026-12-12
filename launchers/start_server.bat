@echo off
title CYBER PULSE SOC Master Server Backend
cd /d "%~dp0.."

set "PATH=%~dp0..\node_portable\node-v20.11.1-win-x64;%PATH%"

echo ======================================================================
echo           CYBER PULSE CENTRAL SOC MASTER SERVER v2.0
echo ======================================================================
echo.
echo [1/3] Initializing SQLite Security Database and GRC Threat Catalog...
python backend\db_init.py

echo.
echo [2/3] Checking Central SOC Server Backend (Port 8000)...
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo       SOC Server Backend is already running on port 8000.
    goto :server_ready
)

echo       Starting SOC Master FastAPI Server Backend in background...
start "CYBER PULSE SOC Server Backend" /min python backend\server_api.py

echo       Waiting for SOC Server to bind port 8000...
set /a attempts=0
:wait_server
ping 127.0.0.1 -n 2 >nul
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL% EQU 0 goto :server_ready
set /a attempts+=1
if %attempts% LEQ 15 goto :wait_server
echo       [WARNING] Server taking longer than expected. Continuing...

:server_ready
echo       SOC Server Backend is ACTIVE on port 8000.

echo.
echo ======================================================================
echo  SOC SERVER ACCESS LINKS:
echo  - SOC Master Dashboard UI:    http://localhost:8000/server
echo  - Remote LAN Dashboard:       http://10.97.25.2:8000/server
echo  - FastAPI Interactive Docs:   http://localhost:8000/docs
echo  - Central REST API Base:      http://localhost:8000/api
echo  - Central SOC WebSocket:      ws://localhost:8000/ws/soc
echo ======================================================================
echo.

echo.
echo [3/3] Launching CYBER PULSE SOC Master Desktop Application Window...
set "ELECTRON_RUN_AS_NODE="

if exist "%~dp0..\desktop\node_modules\electron\dist\electron.exe" (
    start "" "%~dp0..\desktop\node_modules\electron\dist\electron.exe" "%~dp0..\desktop"
    goto :done
)

where msedge >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start msedge --app=http://localhost:8000/server --window-size=1440,900
    goto :done
)

where chrome >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start chrome --app=http://localhost:8000/server --window-size=1440,900
    goto :done
)

start http://localhost:8000/server

:done
echo SOC Master Desktop Window Launched.
pause
