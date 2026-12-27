$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "未找到 python，请先安装 Python 3.10–3.12。" -ForegroundColor Red
    exit 1
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "提示：未检测到 ffmpeg。DOCX / PDF / 图片不受影响；音频与视频转写需要先安装 ffmpeg（例如 winget install Gyan.FFmpeg）。" -ForegroundColor Yellow
}

python -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[media]"

Write-Host ""
Write-Host "Any2MD 已安装到 $(Join-Path $PWD '.venv')"
Write-Host "启动网页界面：.\run.ps1"
Write-Host "命令行转换：  .\.venv\Scripts\any2md.exe convert <文件> -o <输出.md>"
