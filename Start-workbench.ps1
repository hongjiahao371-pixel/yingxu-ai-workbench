param([switch]$NoBrowser, [string]$DataDir)
$ErrorActionPreference = 'Stop'
try {
    . (Join-Path $PSScriptRoot 'Workbench-runtime.ps1')
    $exe = Get-YingxuPython -AppRoot $PSScriptRoot -UseVenv
    Assert-YingxuRuntime -PythonPath $exe -Requirements (Join-Path $PSScriptRoot 'requirements.txt')
    if (-not $DataDir) { $DataDir = Join-Path $PSScriptRoot 'data' }
    $env:AICUT_DATA_DIR = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDir)
    [Environment]::SetEnvironmentVariable('YINGXU_PORT', $null, 'Process')
    $argsForLauncher = @('-B','-X','utf8',(Join-Path $PSScriptRoot 'launch.py'))
    if ($NoBrowser) { $argsForLauncher += '--no-browser' }
    & $exe @argsForLauncher
    exit $LASTEXITCODE
} catch {
    if ($NoBrowser) { [Console]::Error.WriteLine($_.Exception.Message) }
    else {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, '映序 · 启动失败') | Out-Null
    }
    exit 1
}
