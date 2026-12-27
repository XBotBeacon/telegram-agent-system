$ErrorActionPreference = 'Stop'
$taskWord = New-Object -ComObject Word.Application
$taskWord.Visible = $false
$taskWord.DisplayAlerts = 0
$taskWordDocument = $null
try {
    $taskWordDocument = $taskWord.Documents.Open((Join-Path $PSScriptRoot 'output\workflow-verification.docx'), $false, $true, $false)
    $taskWordDocument.ExportAsFixedFormat((Join-Path $PSScriptRoot 'state\document-qa\workflow-verification-word.pdf'), 17)
} finally {
    if ($taskWordDocument) { $taskWordDocument.Close(0); [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($taskWordDocument) }
    $taskWord.Quit(0)
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($taskWord)
}
