$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'Python-3.12.10\python.exe'
$script = Join-Path $PSScriptRoot 'cli.py'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Bundled Python not found: $python"
}

& $python -B $script @args
exit $LASTEXITCODE
