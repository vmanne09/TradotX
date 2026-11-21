# Creates the TradotX desktop shortcut. Optional: -AutoStart also starts the bot
# hidden at Windows sign-in (a per-user Task Scheduler task, no admin needed).
#   powershell -ExecutionPolicy Bypass -File desktop\install.ps1
#   powershell -ExecutionPolicy Bypass -File desktop\install.ps1 -AutoStart
#   powershell -ExecutionPolicy Bypass -File desktop\install.ps1 -RemoveAutoStart
param([switch]$AutoStart, [switch]$RemoveAutoStart)

$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon = Join-Path $PSScriptRoot "tradotx.ico"
if (-not (Test-Path $pythonw)) { throw "Missing $pythonw - create the .venv first." }

$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "TradotX.lnk"))
$link.TargetPath = $pythonw
$link.Arguments = "`"$(Join-Path $PSScriptRoot 'launcher.pyw')`""
$link.WorkingDirectory = $root
$link.IconLocation = $icon
$link.Description = "TradotX trading dashboard"
$link.Save()
Write-Host "Desktop shortcut created: TradotX"

$taskName = "TradotX Bot"
if ($AutoStart) {
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument "main.py" -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
        -Description "Runs the TradotX trading bot in the background" -Force | Out-Null
    Write-Host "Bot will start automatically at sign-in (task '$taskName')."
}
if ($RemoveAutoStart) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed auto-start task '$taskName'."
}
