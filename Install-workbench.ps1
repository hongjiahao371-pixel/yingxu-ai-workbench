[CmdletBinding(DefaultParameterSetName='Install')]
param(
    [Parameter(ParameterSetName='Install')][string]$Destination = (Join-Path $env:LOCALAPPDATA 'Programs\Yingxu\0.61'),
    [Parameter(ParameterSetName='Install')][switch]$FilesOnly,
    [Parameter(ParameterSetName='Check')][switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$stage = $null

function Get-YingxuHash([string]$Name) {
    $algo = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($algo.ComputeHash([IO.File]::ReadAllBytes($Name))).Replace('-','') }
    finally { $algo.Dispose() }
}

function Read-YingxuManifest([string]$Root) {
    $index = [IO.Path]::Combine($Root,'Package.sha256')
    if (-not [IO.File]::Exists($index)) { throw '缺少 Package.sha256。请先把安装包完整解压到本机。' }
    if ([IO.File]::GetAttributes($index) -band [IO.FileAttributes]::ReparsePoint) { throw '清单不能是文件链接。' }
    $entries = @{}
    foreach ($line in [IO.File]::ReadAllLines($index, [Text.Encoding]::UTF8)) {
        if ($line -notmatch '^([0-9a-f]{64})  (.+)$') { throw '文件清单格式错误。' }
        $hash = $Matches[1]
        $name = $Matches[2]
        if ($entries.ContainsKey($name) -or $name -match '[\\:*?"<>|\x00-\x1f]' -or
            ($name -notmatch '\.(py|js|jsx|html|css|svg|txt|md|json|cmd|ps1)$' -and $name -cnotin @('backend/detectors/face_detection_yunet_2023mar.onnx','backend/detectors/slimsam_encoder.onnx','backend/detectors/slimsam_decoder.onnx')) -or
            ($name.Contains('/') -and $name -notmatch '^(backend|docs|examples|frontend|licenses|presets|skills|tests|web)/')) {
            throw "文件清单有重复或非法条目 $name"
        }
        $full = $Root
        foreach ($part in $name.Split('/')) {
            if (-not $part -or $part -match '^\.' -or $part -match '[. ]$' -or
                $part -in @('data','models','node_modules','__pycache__','cache','logs','tmp')) {
                throw "不允许安装此文件 $name"
            }
            $full = [IO.Path]::Combine($full,$part)
            if ([IO.File]::GetAttributes($full) -band [IO.FileAttributes]::ReparsePoint) {
                throw "安装包中存在链接 $name"
            }
        }
        if ((Get-YingxuHash $full) -ne $hash) { throw "完整性检查失败。请重新解压原包再试。文件 $name" }
        $entries[$name] = $hash
    }
    foreach ($item in @('web/index.html','backend/server.py','launch.py','wb_port.py','requirements.txt','Workbench-runtime.ps1','Start-workbench.ps1','打开工作台.cmd')) {
        if (-not $entries.ContainsKey($item)) { throw "清单不完整，缺少 $item" }
    }
    $entries['Package.sha256'] = Get-YingxuHash $index
    return $entries
}

try {
    if (-not $CheckOnly) {
        if ([string]::IsNullOrWhiteSpace($Destination)) { throw '请选择全新安装目录。' }
        $target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
        $target = [IO.Path]::GetFullPath($target).TrimEnd('\','/')
        if (Test-Path -LiteralPath $target) { throw "目标目录已存在。请指定新目录，原文件保持不变。$target" }
        if ($target.StartsWith(($PSScriptRoot + '\'), [StringComparison]::OrdinalIgnoreCase)) {
            throw '请将安装目录放在解压目录以外。'
        }
    }
    $entries = Read-YingxuManifest $PSScriptRoot
    Write-Host "映序 0.61 · 已校验 $($entries.Count - 1) 个程序文件。"
    if (-not $FilesOnly) {
        . (Join-Path $PSScriptRoot 'Workbench-runtime.ps1')
        $pythonExe = Get-YingxuPython -AppRoot $PSScriptRoot -UseVenv:$CheckOnly
        Assert-YingxuRuntime -PythonPath $pythonExe -Requirements (Join-Path $PSScriptRoot 'requirements.txt')
        Write-Host "Python 依赖、FFmpeg 和 ffprobe 检查通过。$pythonExe"
    }
    if ($CheckOnly) { exit 0 }
    $parent = [IO.Path]::GetDirectoryName($target)
    $stage = [IO.Path]::Combine($parent, ('.yingxu-install-' + [Guid]::NewGuid().ToString('N')))
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    foreach ($name in $entries.Keys) {
        $source = [IO.Path]::Combine($PSScriptRoot,$name)
        $copy = [IO.Path]::Combine($stage,$name)
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy)) | Out-Null
        [IO.File]::Copy($source,$copy,$false)
        if ((Get-YingxuHash $copy) -ne $entries[$name]) { throw "复制校验失败 $name" }
    }
    [IO.Directory]::Move($stage,$target)
    $stage = $null
    Write-Host "已安装到 $target"
    if ($FilesOnly) { Write-Host '仅复制程序，尚未检查环境。请按安装说明准备依赖。' }
    else { Write-Host "双击 $target\打开工作台.cmd 即可启动。" }
} catch {
    [Console]::Error.WriteLine("映序 0.61 安装检查失败。$($_.Exception.Message)")
    if ($stage -and [IO.Directory]::Exists($stage)) { [Console]::Error.WriteLine("本次安装的临时文件留在 $stage") }
    exit 1
}
