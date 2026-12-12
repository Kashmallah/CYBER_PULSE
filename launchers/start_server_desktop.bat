@echo off
title CYBER PULSE Central SOC Master Desktop Application
setlocal EnableDelayedExpansion
cd /d "%~dp0.."

echo ======================================================================
echo           CYBER PULSE CENTRAL SOC MASTER DESKTOP PLATFORM
echo ======================================================================
echo  SOC Server Host IP:   10.97.25.2
echo  REST & WebSocket API: http://10.97.25.2:8000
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
start "CYBER PULSE SOC Backend" /min python backend\server_api.py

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
echo [3/3] Launching Central SOC Master Desktop App...
set "ELECTRON_RUN_AS_NODE="
start "" "%~dp0..\desktop\node_modules\electron\dist\electron.exe" "%~dp0..\desktop"

exit /b 0
