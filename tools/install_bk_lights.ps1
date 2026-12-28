# Installs or updates bk_lights.py (#45) on this computer as the scheduled task "BK lights API".
# Run it in the folder with the copied files: bk_lights.py bk_live.py bk_mcp.py bk_viz.py
# In Poprad (win-resolume-pp): install_bk_lights.ps1 -Venue poprad
param([ValidateSet('snv', 'poprad')][string]$Venue = 'snv')
$ErrorActionPreference = 'Stop'
$name = 'BK lights API'
$dir = 'C:\Users\newlevel\bk_lights'
New-Item -ItemType Directory -Force $dir | Out-Null
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name; Start-Sleep 2 }
foreach ($f in 'bk_lights.py', 'bk_live.py', 'bk_mcp.py', 'bk_viz.py') { Copy-Item (Join-Path $PSScriptRoot $f) $dir -Force }
$pythonw = Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$dir\bk_lights.py`" --venue $Venue --log `"$dir\bk_lights.log`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# started again every minute when it ended; a second copy is not started; below normal priority
$again = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 7
$who = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger, $again -Settings $settings -Principal $who -Force | Out-Null
if (-not (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Protocol TCP -LocalPort 42010 -RemoteAddress LocalSubnet -Action Allow | Out-Null
}
Start-ScheduledTask -TaskName $name
Start-Sleep 4
Invoke-RestMethod http://127.0.0.1:42010/api/status | ConvertTo-Json -Depth 5
