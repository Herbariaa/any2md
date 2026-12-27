$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .\.venv\Scripts\any2md.exe)) {
    Write-Host "还没有安装，请先运行 .\install.ps1" -ForegroundColor Red
    exit 1
}
& .\.venv\Scripts\any2md.exe serve --open @args
