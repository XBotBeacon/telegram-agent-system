$ErrorActionPreference = 'Stop'
$taskAssistantPidFile = Join-Path $PSScriptRoot 'state\worker.pid'
if (-not (Test-Path -LiteralPath $taskAssistantPidFile)) { Write-Output 'No worker pid found.'; exit 0 }
$taskAssistantPid = [int](Get-Content -LiteralPath $taskAssistantPidFile)
$taskAssistantProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$taskAssistantPid"
$taskAssistantExpected = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '.venv\Scripts\python.exe'))
$taskAssistantAllowed = @($taskAssistantExpected)
$taskAssistantVenvConfig = Get-Content -LiteralPath (Join-Path $PSScriptRoot '.venv\pyvenv.cfg')
foreach ($taskAssistantVenvLine in $taskAssistantVenvConfig) {
    if ($taskAssistantVenvLine -match '^executable\s*=\s*(.+)$') { $taskAssistantAllowed += [System.IO.Path]::GetFullPath($Matches[1]) }
}
foreach ($taskAssistantPythonPath in @($taskAssistantAllowed)) {
    $taskAssistantAllowed += Join-Path ([System.IO.Path]::GetDirectoryName($taskAssistantPythonPath)) 'pythonw.exe'
}
if ($taskAssistantProcess -and $taskAssistantAllowed -contains $taskAssistantProcess.ExecutablePath -and $taskAssistantProcess.CommandLine.Contains((Join-Path $PSScriptRoot 'main.py'))) {
    Stop-Process -Id $taskAssistantPid
    Wait-Process -Id $taskAssistantPid -Timeout 20 -ErrorAction SilentlyContinue
    Write-Output 'Assistant stopped.'
} elseif ($taskAssistantProcess) { throw 'PID belongs to a different process; nothing was stopped.' }
else { Write-Output 'Worker is not running.' }
