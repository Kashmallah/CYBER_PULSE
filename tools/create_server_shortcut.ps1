$WshShell = New-Object -ComObject WScript.Shell
$DesktopPath = [Environment]::GetFolderPath('Desktop')
$WorkDir = "c:\Users\kashm\Desktop\CYBER_PULSE"
$ExeTarget = Join-Path $WorkDir "dist\CyberPulse_Server_Dashboard.exe"
if (-not (Test-Path $ExeTarget)) {
    $ExeTarget = Join-Path $WorkDir "CyberPulse_Server_Dashboard.exe"
}
$VbsTarget = Join-Path $WorkDir "launchers\launch_server_silent.vbs"
if (-not (Test-Path $VbsTarget)) {
    $VbsTarget = Join-Path $WorkDir "launch_server_silent.vbs"
}
$IconTarget = Join-Path $WorkDir "assets\cyberpulse_server.ico"
if (-not (Test-Path $IconTarget)) {
    $IconTarget = Join-Path $WorkDir "cyberpulse_server.ico"
}

# Use standalone executable if present, else silent VBS launcher
$UseExe = Test-Path $ExeTarget

# 1. Primary: CYBER PULSE Server Dashboard
$s1Path = Join-Path $DesktopPath "CYBER PULSE Server Dashboard.lnk"
$s1 = $WshShell.CreateShortcut($s1Path)
if ($UseExe) {
    $s1.TargetPath = $ExeTarget
} else {
    $s1.TargetPath = "wscript.exe"
    $s1.Arguments = "`"$VbsTarget`""
}
$s1.WorkingDirectory = $WorkDir
$s1.IconLocation = "$IconTarget,0"
$s1.Description = "CYBER PULSE Central SOC Master Server Dashboard"
$s1.Save()

# 2. Alias: CYBER PULSE SOC Master
$s2Path = Join-Path $DesktopPath "CYBER PULSE SOC Master.lnk"
$s2 = $WshShell.CreateShortcut($s2Path)
if ($UseExe) {
    $s2.TargetPath = $ExeTarget
} else {
    $s2.TargetPath = "wscript.exe"
    $s2.Arguments = "`"$VbsTarget`""
}
$s2.WorkingDirectory = $WorkDir
$s2.IconLocation = "$IconTarget,0"
$s2.Description = "CYBER PULSE Central SOC Master Platform"
$s2.Save()

Write-Host "[SUCCESS] Created Desktop App Shortcuts:" -ForegroundColor Green
Write-Host "  -> $s1Path" -ForegroundColor Cyan
Write-Host "  -> $s2Path" -ForegroundColor Cyan
