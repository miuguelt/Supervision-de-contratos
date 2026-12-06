param(
    [switch]$Stop,
    [switch]$Status,
    [switch]$Daemon,
    [switch]$Install,
    [int]$Port = 8065
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$StartPy = Join-Path $ProjectRoot "start.py"

$PythonExe = $null
foreach ($cand in @(
    (Join-Path $ProjectRoot ".venv\Scripts\python.exe"),
    (Join-Path $ProjectRoot "venv_win\Scripts\python.exe"),
    (Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe")
)) {
    if (Test-Path -LiteralPath $cand -PathType Leaf) { $PythonExe = $cand; break }
}
if (-not $PythonExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $PythonExe = $cmd.Source }
}
if (-not $PythonExe) {
    $uvRoot = Join-Path $env:APPDATA "uv\python"
    if (Test-Path -LiteralPath $uvRoot) {
        $uvPy = Get-ChildItem -Path $uvRoot -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($uvPy) { $PythonExe = $uvPy.FullName }
    }
}
if (-not $PythonExe) {
    throw "No se encontró Python para ejecutar $StartPy."
}

$pyArgs = @($StartPy)
if ($Stop) { $pyArgs += "--stop" }
elseif ($Status) { $pyArgs += "--status" }
elseif ($Daemon) { $pyArgs += "--daemon" }
if ($Install) { $pyArgs += "--install" }


& $PythonExe @pyArgs
exit $LASTEXITCODE
