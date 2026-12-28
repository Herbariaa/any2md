# Any2MD

把 DOCX、PDF、图片、音频和视频转换为结构化 Markdown 的工具与服务。前身是 Word2MD，现在统一为 Any2MD：浏览器版可直接使用，也可以下载本地安装包，在自己的设备上完成 OCR 与语音转写。

- 在线使用（MilitAI 浏览器版，DOCX / PDF 文本层 / 图片 OCR）：https://www.militai.top/projects/any2md
- Python 在线服务（旧版界面与 API，可能冷启动）：https://word2md-online.onrender.com
- 源码：https://github.com/Herbariaa/any2md
- 本地安装包：https://github.com/Herbariaa/any2md/releases/latest

> 浏览器版的文件不会上传：DOCX 由 mammoth + Turndown 转成 Markdown，PDF 提取文本层，图片在本地运行 Tesseract.js OCR。音频 / 视频转写请使用本地安装包。MilitAI 站点已经不再把 Any2MD 的文件发送到 Render。

## 支持格式

| 类型 | 扩展名 | 处理方式 |
| --- | --- | --- |
| Word | `.docx` | 解析 OOXML：标题、段落、项目符号/编号列表、GFM 表格、行内格式、超链接、图片位置 |
| PDF | `.pdf` | 优先提取文本层；文本过少的扫描页渲染为图片后走 RapidOCR（默认最多 30 页 OCR） |
| 图片 | `.png .jpg .jpeg .webp .bmp .tif .tiff .gif` | RapidOCR 识别文字，输出 Markdown |
| 音频 | `.mp3 .wav .m4a .flac .ogg .aac .wma .opus` | faster-whisper 转写，输出全文与带时间戳的片段 |
| 视频 | `.mp4 .mov .mkv .webm .avi .m4v .flv` | ffmpeg 抽帧做 OCR + 提取音轨转写，按时间戳组织 Markdown |

在线版默认安装 DOCX / PDF / 图片所需依赖；音频与视频需要额外安装 `faster-whisper` 和系统 `ffmpeg`（本地安装包会安装 `[media]` 依赖）。如果在线实例没有安装媒体引擎，上传音频/视频会返回 503 并给出安装提示。

## 本地安装包（推荐用于音频/视频）

从 [Releases](https://github.com/Herbariaa/any2md/releases/latest) 下载 `any2md-local-<version>.zip`，解压后：

```bash
# macOS / Linux
chmod +x install.sh run.sh
./install.sh        # 创建 .venv 并安装依赖（含 faster-whisper）
./run.sh            # 启动本地网页界面 http://127.0.0.1:8000
```

```powershell
# Windows PowerShell
.\install.ps1
.\run.ps1
```

需要系统 `ffmpeg` 才能处理音频/视频；首次转写会下载 faster-whisper 模型，模型与文件都在本机处理。详细说明见 [LOCAL_INSTALL.md](LOCAL_INSTALL.md)。

## 命令行

```bash
pip install -e ".[media]"

any2md info                                  # 查看支持的格式与本地引擎状态
any2md convert demo.docx -o demo.md
any2md convert report.pdf -o report.md
any2md convert photo.png
any2md convert meeting.mp3 --whisper-model small --language zh
any2md convert clip.mp4 --frame-interval 5 --max-frames 12
any2md serve --open                          # 启动本地网页界面
```

默认 OCR 使用 `rapidocr-onnxruntime`（CPU 即可），语音使用 `faster-whisper`（CPU 默认 `int8`，可通过 `WHISPER_MODEL` 调整模型大小）。

## HTTP 服务

```bash
pip install -e ".[media]"
uvicorn app:app --host 0.0.0.0 --port 8000
```

- `GET /`：网页界面
- `GET /health`：版本、支持格式、`capabilities`（docx/pdf/ocr/asr/ffmpeg）、图片存储配置
- `POST /convert`：上传文件，返回 `.md` 文件下载（响应头 `X-Any2MD-Format`）
- `POST /api/v1/convert`：返回 JSON：`filename`、`format`、`markdown`、`image_store`、`stats`
- `GET /docs`：Swagger UI

`POST /convert` 与 `POST /api/v1/convert` 都接受 multipart 字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `file` | 是 | 待转换文件，最大 100 MB |
| `image_mode` | 否 | `auto` / `github` / `inline` / `placeholder`（仅 DOCX 图片） |
| `frame_interval` | 否 | 视频抽帧间隔秒数，默认 5 |
| `max_frames` | 否 | 视频最多 OCR 帧数，默认 12（上限 60） |
| `language` | 否 | 语音语言（如 `zh` / `en`），默认自动检测 |
| `whisper_model` | 否 | faster-whisper 模型名，默认读取 `WHISPER_MODEL` 或 `small` |

示例：

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/convert -F "file=@report.pdf"
curl -sS -X POST http://127.0.0.1:8000/convert -F "file=@meeting.mp3" -F "language=zh" -o meeting.md
```

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `GITHUB_TOKEN` | 空 | DOCX 图片上传到 GitHub 所需 Token |
| `GITHUB_REPO` | 空 | 图片仓库 `owner/repo` |
| `GITHUB_BRANCH` | `main` | 图片仓库分支 |
| `GITHUB_CDN_BASE` | jsDelivr 地址 | 图片访问前缀 |
| `IMAGE_STORAGE` | `auto` | `auto` / `github` / `inline` / `placeholder` |
| `WHISPER_MODEL` | `small` | faster-whisper 模型大小 |
| `WHISPER_DEVICE` | `cpu` | `cpu` / `cuda` / `mps`（取决于本机环境） |
| `WHISPER_COMPUTE_TYPE` | CPU `int8` / GPU `float16` | CTranslate2 计算类型 |
| `HF_ENDPOINT` | 空 | Hugging Face 镜像，如 `https://hf-mirror.com` |

## 实现说明

```text
浏览器 / CLI
   │
   ▼
app.py（FastAPI） / cli.py（any2md）
   │
   ▼
dispatcher.py  ── 按扩展名分发
   ├─ converter.py    DOCX → Markdown（OOXML 结构解析，保持块顺序）
   ├─ ocr_engine.py   PDF 文本层 + 扫描页 OCR / 图片 OCR（RapidOCR，懒加载）
   └─ media_engine.py 音频转写 / 视频抽帧 OCR + 转写（faster-whisper + ffmpeg）
```

几个实现细节：

- **DOCX 保持块顺序**：直接遍历 `document.element.body`，段落和表格按原始顺序输出；列表由 `w:numPr` 与列表样式识别。
- **PDF 文本层优先**：`pymupdf` 先提取文本，文本过少的页面才渲染成图片走 OCR，避免对整份文档做无谓 OCR。
- **OCR / ASR 懒加载**：没有安装对应依赖时服务仍可启动，`/health` 会报告 `capabilities`，上传对应格式返回明确错误。
- **音频解码**：使用 ffmpeg 解码为 16k 单声道 float32 再交给 faster-whisper，避免 PyAV 版本兼容问题。
- **无状态转换**：在线转换在内存/临时目录中完成，不持久化用户文件。

## 测试

```bash
pip install -r requirements-dev.txt
pytest -q
```

测试覆盖 DOCX 结构转换、PDF 文本层与扫描页 OCR（mock）、图片 OCR（mock）、音频/视频转写（fake transcriber）、API 上传、CLI 与本地引擎信息。当前 23 个测试通过。

## 已知限制

- PDF 的复杂表格、双栏排版、公式与批注不会还原为精确 Markdown；扫描页 OCR 精度取决于图像质量与字体。
- 在线版可能未安装 faster-whisper / ffmpeg，音频与视频建议使用本地安装包。
- 视频按固定间隔抽帧，不识别镜头切换；长视频会受 `max_frames` 限制。
- 语音转写与 OCR 都是 CPU 可运行但速度有限；首次运行需下载模型。
- DOCX 中的合并单元格、公式、脚注、页眉页脚不会完整转换（详见转换器限制）。

## License

[MIT](LICENSE) © 2026 Chenglin Du
