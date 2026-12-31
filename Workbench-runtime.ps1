# Offline checks shared by the installer and Windows launcher.
function Get-YingxuPython {
    param([string]$AppRoot, [switch]$UseVenv)
    if ($UseVenv) {
        $local = Join-Path $AppRoot '.venv\Scripts\python.exe'
        if (Test-Path -LiteralPath $local -PathType Leaf) { return $local }
    }
    foreach ($base in @($env:LOCALAPPDATA, (Join-Path $env:USERPROFILE 'AppData\Local'))) {
        $candidate = Join-Path $base 'Python\pythoncore-3.14-64\python.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    foreach ($exe in @(Get-Command python.exe -CommandType Application -All -ErrorAction SilentlyContinue)) {
        if ($exe.Source -notmatch '\\WindowsApps\\') { return $exe.Source }
    }
    throw '找不到可用的 Python。请安装 64 位 Python 3.11 或更新版本，并按《安装说明.md》准备依赖。'
}

function Assert-YingxuRuntime {
    param([string]$PythonPath, [string]$Requirements)
    foreach ($binary in @('ffmpeg.exe','ffprobe.exe')) {
        if (-not (Get-Command $binary -CommandType Application -ErrorAction SilentlyContinue)) {
            throw "找不到 $binary。请将 FFmpeg 的 bin 目录添加到 PATH 后重新打开终端，详见《安装说明.md》。"
        }
    }
    $probe = @"
import sys
if sys.version_info < (3,11) or sys.maxsize <= 2**32:
    print('Python 3.11+ x64')
    sys.exit(2)
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
try:
    from packaging.requirements import Requirement
except ImportError:
    try:
        from pip._vendor.packaging.requirements import Requirement
    except ImportError:
        print('pip or packaging')
        sys.exit(2)
missing = []
for line in Path(sys.argv[1]).read_text(encoding='utf-8-sig').splitlines():
    if not line.strip() or line.lstrip().startswith('#'):
        continue
    req = Requirement(line)
    if req.name == 'pytest':
        continue
    options = [req.name]
    if req.name == 'opencv-python':
        options += ['opencv-contrib-python', 'opencv-python-headless', 'opencv-contrib-python-headless']
    for name in options:
        try:
            if req.specifier.contains(version(name)):
                break
        except PackageNotFoundError:
            continue
    else:
        missing.append(line)
if missing:
    print(', '.join(missing))
    sys.exit(2)
"@
    $report = & $PythonPath -B -X utf8 -c $probe $Requirements
    if ($LASTEXITCODE -ne 0) {
        throw "环境缺少依赖或版本不匹配（$PythonPath）。$report。按《安装说明.md》创建 .venv，安装 requirements.txt 中的依赖后重试。"
    }
}
