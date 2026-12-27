# Any2MD 本地安装包

本地版和在线版使用同一套转换代码，区别是：**所有文件、模型和计算都在你的设备上完成**，不需要把文档上传到服务器。

## 环境要求

- Python 3.10–3.12
- 系统 `ffmpeg`（仅音频 / 视频转写需要）
  - macOS：`brew install ffmpeg`
  - Ubuntu / Debian：`sudo apt-get install -y ffmpeg`
  - Windows：`winget install Gyan.FFmpeg`（或下载 ffmpeg 并加入 PATH）
- 首次运行音频 / 视频转写时会下载 faster-whisper 模型（默认 `small`，可用 `WHISPER_MODEL=tiny|base|small|medium` 调整）；OCR 模型由 `rapidocr-onnxruntime` 自带。

## macOS / Linux

解压安装包后，在目录内执行：

```bash
chmod +x install.sh run.sh
./install.sh        # 创建 .venv 并安装依赖（含 faster-whisper）
./run.sh            # 启动本地网页界面（默认 http://127.0.0.1:8000）
```

命令行转换：

```bash
.venv/bin/any2md info
.venv/bin/any2md convert demo.pdf -o demo.md
.venv/bin/any2md convert meeting.mp3 --whisper-model small --language zh
.venv/bin/any2md convert clip.mp4 --frame-interval 5 --max-frames 12
```

## Windows（PowerShell）

```powershell
.\install.ps1
.\run.ps1
```

命令行转换：

```powershell
.\.venv\Scripts\any2md.exe info
.\.venv\Scripts\any2md.exe convert demo.docx -o demo.md
```

## 支持的格式

| 类型 | 扩展名 | 说明 |
| --- | --- | --- |
| Word | `.docx` | 保留标题、列表、GFM 表格、链接、行内格式与图片位置 |
| PDF | `.pdf` | 文本层优先；扫描页用 RapidOCR 识别 |
| 图片 | `.png .jpg .jpeg .webp .bmp .tif .tiff .gif` | RapidOCR 识别文字 |
| 音频 | `.mp3 .wav .m4a .flac .ogg .aac .wma .opus` | faster-whisper 转写，输出全文与时间戳 |
| 视频 | `.mp4 .mov .mkv .webm .avi .m4v .flv` | 按间隔抽帧 OCR + 音轨转写 |

## 常见问题

- **音频/视频转写报错找不到 ffmpeg**：先安装 ffmpeg 并确认 `ffmpeg -version` 可用。
- **首次转写很慢**：首次会下载模型；CPU 上可先用 `WHISPER_MODEL=tiny` 或 `base` 测试。
- **模型下载超时**：可设置 `HF_ENDPOINT=https://hf-mirror.com` 后重试。
- **图片/PDF 没有文字**：确认图片清晰度；扫描 PDF 会逐页 OCR，页数上限默认 30 页（可在代码中调整）。
- **完全离线**：首次下载模型后可离线使用；如需离线安装依赖，可提前在联网环境准备 wheel 缓存。
