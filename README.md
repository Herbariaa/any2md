# Word2MD

将 `.docx` 文档转换为结构化 Markdown 的在线工具与 HTTP 服务，保留标题层级、列表、表格、链接和图片位置。它也是 [MilitAI](https://www.militai.top/#/tools/word2md) 平台的文档转换工具，可作为 RAG 文档入库前的前置解析步骤。

- 在线使用：https://word2md-online.onrender.com
- 平台入口：https://www.militai.top/#/tools/word2md
- API 文档：在线服务启动后访问 `/docs`

## 转换能力

| 文档元素 | 输出 |
| --- | --- |
| 标题（Heading 1–6 / Title / Subtitle） | `#` ~ `######` Markdown 标题 |
| 段落 | 保留段落顺序，空段落跳过 |
| 项目符号 / 编号列表 | `-` / `1.`，支持嵌套层级（由 `w:numPr` 或列表样式识别） |
| 表格 | GFM 表格，保持表格在文档中的原始位置；单元格内的 `|` 转义，换行转为 `<br>` |
| 行内格式 | 粗体、斜体、粗斜体、删除线、行内代码 |
| 超链接 | `[文本](url)` |
| 图片 | 保持在原位置；按配置上传 GitHub 图床或内嵌为 data URI |
| 引用段落 | `> ` 引用块 |

## 实现

```text
浏览器（static/index.html，原生 JS）
        │  multipart/form-data
        ▼
FastAPI（app.py）
  ├─ 上传校验：扩展名、10MB 上限、zip/docx 结构
  ├─ converter.py：按文档顺序遍历 OOXML 的段落与表格
  │    ├─ _Numbering：解析 numbering.xml，区分项目符号 / 编号
  │    ├─ _render_inline：run 格式、超链接、图片
  │    └─ _render_table：GFM 表格
  └─ image_store.py：图片存储后端
       ├─ github      上传 GitHub Contents API，返回 jsDelivr 链接
       ├─ inline      内嵌 data URI（默认无 Token 时使用）
       └─ placeholder 不保存图片，返回占位符与 warning
```

几个实现细节：

- **保持块顺序**：直接遍历 `document.element.body` 的子元素，段落和表格按原始顺序输出，不再把表格统一追加到文末。
- **列表识别**：优先读取段落 `w:numPr` 的 `numId` / `ilvl`，再查 `numbering.xml` 判断 `bullet` 还是编号格式；对没有 `numPr` 的「List Bullet / List Number」样式也做了兜底。
- **图片不阻塞转换**：上传失败时自动降级为内嵌 data URI，并在 `stats.warnings` 中记录；同一张图片在一次转换中只上传一次。
- **无状态转换**：直接基于上传字节在内存中解析，不落地临时文件。

## 本地运行

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

打开 http://127.0.0.1:8000 。不配置 GitHub 时，图片会以 data URI 内嵌到 Markdown 中。

运行测试：

```bash
pytest
```

测试覆盖：标题/列表/表格/行内格式/超链接/图片转换，表格位置顺序，占位与上传失败降级，GitHub 存储（mock），API 的下载与 JSON 两种返回格式，以及非法输入校验。

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `GITHUB_TOKEN` | 空 | 上传图片到 GitHub 所需的 Token（需对目标仓库有写权限） |
| `GITHUB_REPO` | 空 | 图片仓库，格式 `owner/repo` |
| `GITHUB_BRANCH` | `main` | 图片仓库分支 |
| `GITHUB_CDN_BASE` | `https://cdn.jsdelivr.net/gh/{owner}/{repo}@{branch}/images` | 图片访问前缀 |
| `IMAGE_STORAGE` | `auto` | `auto` / `github` / `inline` / `placeholder` |
| `GITHUB_TIMEOUT` | `20` | 上传 GitHub 的超时时间（秒） |

`auto` 模式下：配置了 `GITHUB_TOKEN` 和 `GITHUB_REPO` 时使用 GitHub 图床，否则使用 `inline`。

## API

### `POST /convert`

上传 `.docx`，返回可下载的 Markdown 文件。

```bash
curl -sS -X POST http://127.0.0.1:8000/convert \
  -F "file=@demo.docx" \
  -F "image_mode=inline" \
  -o demo.md
```

- `file`：`.docx`，最大 10 MB
- `image_mode`（可选）：`auto` / `github` / `inline` / `placeholder`
- 响应头包含 `Content-Disposition` 与 `X-Word2MD-Image-Store`

### `POST /api/v1/convert`

返回 JSON，包含 Markdown 与结构统计，便于接入其它系统：

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/convert -F "file=@demo.docx"
```

```json
{
  "filename": "demo.md",
  "markdown": "# 标题\n\n- 列表项\n...",
  "image_store": "inline",
  "stats": {
    "headings": 3,
    "paragraphs": 2,
    "list_items": 3,
    "tables": 1,
    "images": 0,
    "characters": 245,
    "warnings": []
  }
}
```

### 其它端点

- `GET /health`：版本、图片存储配置、GitHub 是否已配置、上传大小上限
- `GET /docs`：Swagger UI
- `GET /`：前端页面

## 目录结构

```text
.
├── app.py                  # FastAPI 路由与上传校验
├── converter.py            # DOCX → Markdown 核心实现
├── image_store.py          # 图片存储后端
├── static/index.html       # 前端页面（原生 HTML/CSS/JS）
├── tests/                  # pytest 测试
├── requirements.txt        # 运行依赖
├── requirements-dev.txt    # 测试依赖
├── Dockerfile
└── LICENSE                 # MIT
```

## 已知限制

- 只支持 `.docx`，不支持旧版 `.doc`；PDF/扫描件需要 OCR 与版面解析，不在本项目范围内。
- 合并单元格在 GFM 中无法完整表达，当前会输出为空单元格；复杂表格建议回到原文档核对。
- 公式、批注、脚注、页眉页脚、文本框不会完整转换为 Markdown。
- GitHub 图床需要配置 `GITHUB_TOKEN` / `GITHUB_REPO`；未配置时图片会内嵌为 data URI，文件体积会变大。

## 部署

```bash
docker build -t word2md .
docker run -p 8000:8000 -e GITHUB_TOKEN=... -e GITHUB_REPO=owner/repo word2md
```

Render 等平台按 `Dockerfile` 或 `uvicorn app:app --host 0.0.0.0 --port $PORT` 启动即可；服务无状态，可直接水平扩展。

## License

[MIT](LICENSE) © 2026 Chenglin Du
