param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
try {
    $pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonPath)) { $pythonPath = (Get-Command python -ErrorAction Stop).Source }
    $launchPath = Join-Path $PSScriptRoot 'launch.py'
    if ($NoBrowser) { & $pythonPath -X utf8 $launchPath --no-browser }
    else { & $pythonPath -X utf8 $launchPath }
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'AI Workbench - startup error') | Out-Null
}
