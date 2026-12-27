$ErrorActionPreference = 'Stop'
$taskAssistantPython = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$taskAssistantMain = Join-Path $PSScriptRoot 'main.py'
$taskAssistantAction = New-ScheduledTaskAction -Execute $taskAssistantPython -Argument ('"' + $taskAssistantMain + '" run') -WorkingDirectory $PSScriptRoot
$taskAssistantUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskAssistantTrigger = New-ScheduledTaskTrigger -AtLogOn -User $taskAssistantUser
$taskAssistantPrincipal = New-ScheduledTaskPrincipal -UserId $taskAssistantUser -LogonType Interactive -RunLevel Limited
$taskAssistantSettings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'Andrew Local Assistant' -Action $taskAssistantAction -Trigger $taskAssistantTrigger -Principal $taskAssistantPrincipal -Settings $taskAssistantSettings -Description 'Local school email, Telegram voice inbox, briefing, follow-ups, documents and Roblox diagnostics' -Force | Select-Object TaskName,State
