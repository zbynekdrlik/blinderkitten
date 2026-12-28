# Installs or updates bk_scenes.py (#49) on this computer as the scheduled task "BK scenes API".
# Run it in the folder with the copied files: bk_scenes.py bk_lights.py bk_live.py bk_mcp.py bk_viz.py
$ErrorActionPreference = 'Stop'
$name = 'BK scenes API'
$dir = 'C:\Users\newlevel\bk_scenes'
if ($PSScriptRoot -eq $dir) { throw "run it from another folder than $dir" }
New-Item -ItemType Directory -Force $dir | Out-Null
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name; Start-Sleep 2 }
foreach ($f in 'bk_scenes.py', 'bk_lights.py', 'bk_live.py', 'bk_mcp.py', 'bk_viz.py') { Copy-Item (Join-Path $PSScriptRoot $f) $dir -Force }
$pythonw = Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$dir\bk_scenes.py`" --log `"$dir\bk_scenes.log`" --state `"$dir\state.json`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# started again every minute when it ended; a second copy is not started; normal priority, a scene must start at once
$again = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 5
$who = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger, $again -Settings $settings -Principal $who -Force | Out-Null
Start-ScheduledTask -TaskName $name
Start-Sleep 4
# 503 = the service runs and BlinderKitten is closed
curl.exe -s -S --fail-early -w " HTTP %{http_code}" http://127.0.0.1:42011/api/scene
if ($LASTEXITCODE -ne 0) { throw "the service does not answer, see $dir\bk_scenes.log" }
