# ======================================================================
# CYBER PULSE Client Enclave 1-Line Automated Network Installer
# Usage: irm http://10.97.25.2:8000/install.ps1 | iex
# ======================================================================
$ErrorActionPreference = "Stop"

if (-not $ServerIP) {
    if (Test-NetConnection -ComputerName "10.97.25.2" -Port 8000 -InformationLevel Quiet -WarningAction SilentlyContinue) {
        $ServerIP = "10.97.25.2"
    } elseif (Test-NetConnection -ComputerName "192.168.229.1" -Port 8000 -InformationLevel Quiet -WarningAction SilentlyContinue) {
        $ServerIP = "192.168.229.1"
    } else {
        $ServerIP = "10.97.25.2"
    }
}
$ServerHttp = "http://${ServerIP}:8000"
$ZipUrl = "${ServerHttp}/download/client_enclave.zip"
$TargetDir = Join-Path $env:LocalAppData "CyberPulse"

if (-not $ClientId) {
    $ClientId = "win-prod-01"
}

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "       CYBER PULSE AUTOMATED CLIENT NODE DEPLOYMENT" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host " Target SOC Master: $ServerHttp" -ForegroundColor White
Write-Host " Install Directory: $TargetDir" -ForegroundColor White
Write-Host " Host Identifier:   $ClientId (WIN10-FINANCE-01)" -ForegroundColor White
Write-Host ""

# 1. Prepare Target Directory
if (-not (Test-Path $TargetDir)) {
    New-Item -Path $TargetDir -ItemType Directory -Force | Out-Null
}

# 2. Download Enclave Core Archive
$ZipFile = Join-Path $TargetDir "client_enclave.zip"
Write-Host "[1/5] Downloading Client Enclave package (7 MB) from SOC Master..." -ForegroundColor Yellow
Invoke-WebRequest -Uri $ZipUrl -OutFile $ZipFile -UseBasicParsing

# 3. Extract Archive
Write-Host "[2/5] Extracting Neural Model Checkpoints & Telemetry Daemon..." -ForegroundColor Yellow
Expand-Archive -Path $ZipFile -DestinationPath $TargetDir -Force
Remove-Item $ZipFile -Force

# 4. Configure Python Runtime
Write-Host "[3/5] Verifying host Python runtime..." -ForegroundColor Yellow
$PythonCmd = Get-Command "python" -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    Write-Host "[!] Python not found. Installing Python 3.11 automatically via winget..." -ForegroundColor Yellow
    try {
        winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements --silent
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    } catch {
        Write-Host "[!] Could not run winget. Please ensure Python 3.10+ is installed on this system." -ForegroundColor Red
    }
}

$VenvDir = Join-Path $TargetDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$VenvPyw = Join-Path $VenvDir "Scripts\pythonw.exe"

if (-not (Test-Path $VenvPy)) {
    Write-Host "      Initializing dedicated virtual environment (.venv)..." -ForegroundColor Yellow
    python -m venv --system-site-packages $VenvDir
}

if (-not (Test-Path $VenvPyw)) {
    $VenvPyw = $VenvPy
}

$depsCheck = & $VenvPy -c "import torch, psutil, websockets; print('OK')" 2>$null
if ($depsCheck -ne "OK") {
    Write-Host "[4/5] Installing lightweight PyTorch inference runtime & telemetry modules..." -ForegroundColor Yellow
    & $VenvPy -m pip install --upgrade pip --quiet
    & $VenvPy -m pip install torch --index-url https://download.pytorch.org/whl/cpu --no-warn-script-location
    & $VenvPy -m pip install -r (Join-Path $TargetDir "requirements.txt") --quiet
} else {
    Write-Host "[4/5] Enclave PyTorch & machine learning dependencies verified active." -ForegroundColor Green
}

# 5. Create Configured Launcher & Desktop Shortcut
Write-Host "[5/5] Creating Desktop Shortcut 'CYBER PULSE Client Dashboard'..." -ForegroundColor Yellow

if (-not $ClientId) {
    $ClientId = "win-prod-01"
}

# Persist target server configuration
$CfgPath = Join-Path $TargetDir "client_config.json"
$CfgObj = @{
    server_url = "http://${ServerIP}:8000"
    client_id = $ClientId
    is_logged_in = $false
}
$CfgObj | ConvertTo-Json | Set-Content -Path $CfgPath -Encoding UTF8

$BatPath = Join-Path $TargetDir "start_client_configured.bat"
$BatContent = @"
@echo off
title CYBER PULSE Client Enclave
cd /d "$TargetDir"
set "CLIENT_ID=$ClientId"
set "OS_TYPE=windows"
set "SERVER_WS=ws://${ServerIP}:8000/ws/agent"

:: 0. Check for Client Updates from SOC Master (Silent 2-second fast check)
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$ErrorActionPreference = 'SilentlyContinue'; try { `$v = Invoke-RestMethod -Uri 'http://${ServerIP}:8000/api/client/version' -TimeoutSec 2; if (`$v -and (Test-Path 'version.json')) { `$curr = Get-Content 'version.json' | ConvertFrom-Json; if (`$curr.version -ne `$v.version) { Write-Host '[AutoUpdate] New Client version found (' `$v.version '). Downloading...'; Invoke-WebRequest -Uri `$v.download_url -OutFile 'update.zip' -TimeoutSec 20; Expand-Archive -Path 'update.zip' -DestinationPath . -Force; Remove-Item 'update.zip' -Force; Set-Content -Path 'version.json' -Value (ConvertTo-Json `$v); Write-Host '[AutoUpdate] Client successfully updated to version ' `$v.version; } } elseif (`$v -and !(Test-Path 'version.json')) { Set-Content -Path 'version.json' -Value (ConvertTo-Json `$v); } } catch { }"

set "PYW_CMD=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYW_CMD%" (
    if exist "%~dp0.venv\Scripts\python.exe" set "PYW_CMD=%~dp0.venv\Scripts\python.exe"
)
if not exist "%PYW_CMD%" (
    where pythonw >nul 2>&1 && set "PYW_CMD=pythonw" || set "PYW_CMD=python"
)

:: 1. Cleanly restart Local Sniffer Daemon with current SOC Master endpoint (Port 9099)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":9099" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
timeout /t 1 >nul 2>&1
start "" "%PYW_CMD%" client_sniffer.py --client_id %CLIENT_ID% --os_type %OS_TYPE% --server_ws %SERVER_WS%

:: 2. Ensure Local Web UI Server is running on port 5174
netstat -ano | findstr ":5174" | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    start "" "%PYW_CMD%" client_server.py 5174
    ping 127.0.0.1 -n 3 >nul
)

:: 3. Open Standalone Client Dashboard Web App Window (Borderless, no URL bar or tabs)
set "APP_URL=http://localhost:5174/client"

if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" (
    start "" "%LocalAppData%\Google\Chrome\Application\chrome.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
where msedge >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start msedge --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
where chrome >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start chrome --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)

start %APP_URL%
exit /b 0
"@
Set-Content -Path $BatPath -Value $BatContent -Encoding ASCII

# Desktop Shortcut
$WshShell = New-Object -ComObject WScript.Shell
$Desktop = [Environment]::GetFolderPath('Desktop')
$Shortcut = $WshShell.CreateShortcut((Join-Path $Desktop "CYBER PULSE Client Dashboard.lnk"))
$Shortcut.TargetPath = Join-Path $TargetDir "start_client_configured.bat"
$Shortcut.WorkingDirectory = $TargetDir
$Shortcut.WindowStyle = 7
$IconFile = Join-Path $TargetDir "cyberpulse_client.ico"
if (Test-Path $IconFile) {
    $Shortcut.IconLocation = "$IconFile,0"
}
$Shortcut.Description = "CYBER PULSE Client Enclave & Telemetry Shield"
$Shortcut.Save()

# Synchronize test attack suite to Desktop so user can run tests directly from Desktop\testattack
$DesktopTestAttack = Join-Path $Desktop "testattack"
$SourceTestAttack = Join-Path $TargetDir "testattack"
if (Test-Path $SourceTestAttack) {
    if (-not (Test-Path $DesktopTestAttack)) {
        New-Item -Path $DesktopTestAttack -ItemType Directory -Force | Out-Null
    }
    Copy-Item -Path (Join-Path $SourceTestAttack "*") -Destination $DesktopTestAttack -Recurse -Force
    if (Test-Path $CfgPath) {
        Copy-Item -Path $CfgPath -Destination (Join-Path $DesktopTestAttack "client_config.json") -Force
    }
    Write-Host "[+] Synchronized test attack suite to $DesktopTestAttack" -ForegroundColor Green
}

Write-Host ""
Write-Host "======================================================================" -ForegroundColor Green
Write-Host " [SUCCESS] CYBER PULSE Client Node successfully installed!" -ForegroundColor Green
Write-Host " Desktop shortcut 'CYBER PULSE Client Dashboard' is now active." -ForegroundColor Green
Write-Host "======================================================================" -ForegroundColor Green

# Launch Immediately
Start-Process -FilePath (Join-Path $TargetDir "start_client_configured.bat") -WorkingDirectory $TargetDir -WindowStyle Minimized
