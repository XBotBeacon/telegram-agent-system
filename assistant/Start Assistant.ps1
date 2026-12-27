$ErrorActionPreference = 'Stop'
$taskAssistantRoot = $PSScriptRoot
$taskAssistantPython = Join-Path $taskAssistantRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskAssistantPython)) { throw 'The assistant Python environment is missing.' }
try {
    $taskAssistantHealth = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/health' -TimeoutSec 2
    if ($taskAssistantHealth.ok) { Write-Output 'Assistant is already running.'; exit 0 }
} catch { }
Start-Process -FilePath $taskAssistantPython -ArgumentList @('"' + (Join-Path $taskAssistantRoot 'main.py') + '"', 'run') -WorkingDirectory $taskAssistantRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskAssistantRoot 'logs\worker.out.log') -RedirectStandardError (Join-Path $taskAssistantRoot 'logs\worker.err.log')
Write-Output 'Assistant started. Dashboard: http://127.0.0.1:8765'
