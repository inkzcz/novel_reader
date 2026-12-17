# novel_reader

**轻量级本地文档/小说库管理与移动端护眼阅读器**

主打标签筛选、多格式兼容、离线繁简转换、书签与阅读状态管理，专为家庭 NAS（极空间 ZOS、群晖、飞牛等）与局域网移动端离线阅读场景打造。

---

## 核心特性

### 1. 标签管理、专属「已整理」标记与多维组合筛选
- **自由标签体系**：支持自由新建、改名与删除 Tag，支持可选分类前缀（如 `题材:科幻`、`题材:历史`、`状态:完结`、`专题:经典重读`），支持单本编辑与多选批量打标、评分、收藏及「未打标」快速筛选。
- **独立「已整理」与阅读状态**：提供独立的 **`已整理`**（`organized`）开关与 **`阅读状态`**（`未读 / 在读 / 已读 / 弃读`），在书架筛选栏、书目卡片/列表行及阅读器中央呼出菜单中均可一键点击切换。
- **多 Tag 组合查询**：支持 **必须包含（AND）** 多个 Tag、**必须排除（NOT）** 某些 Tag，并与「已整理/待整理」「阅读状态」「收藏」「评分」及关键词组合查询。
- **内容指纹关联**：基于 SHA-256 内容指纹识别文档，文件重命名或移动到子目录后执行「扫描书库」，自动保留原有的全部 Tag、「已整理」状态、评分、书签与阅读进度。

### 2. 离线繁体转简体与简繁互通检索
- 内置纯本地繁简转换引擎（`opencc-python-reimplemented`），无任何外部网络请求，支持繁体字形转简体及常见地区词汇映射（`tw2sp` / `t2s`）。
- **源文件零改动**：仅在读取输出层转换，阅读器呼出菜单支持一键切换「简体 / 原文」。
- **简繁兼容搜索**：输入简体或繁体关键词均可检索匹配的书名、作者、文件名与标签。

### 3. 移动端护眼 PWA 阅读器与中央呼出菜单
- **零外部 CDN & 局域网秒开**：HTML/CSS/JS、图标、`manifest.json` 与 Service Worker 全部本地化，支持手机浏览器「添加到主屏幕」全屏阅读，并禁用下拉刷新误触。
- **护眼主题与精细排版**：内置 **纯白、暖黄羊皮纸、豆沙绿、深灰夜间、纯黑 OLED** 五套护眼预设与 **0%~75% 亮度遮罩**；支持字号、字体（黑体/宋体/楷体）、行高、段间距、左右边距、首行缩进调节，支持 **上下滚动** 与 **分栏点击/滑动翻页** 两种模式，偏好自动记忆。
- **点击屏幕中央呼出菜单**：集成章节目录检索、章节进度跳转条、主题与排版设置、繁简开关、**「已整理」开关**、当前书目 **快捷打 Tag**（含常用/最近 Tag 胶囊与直接新建 Tag），以及 **独立书签管理**（支持一键添加、备注与精确跳转，与自动同步的阅读进度分开存储）。

### 4. 低资源占用与按需流式解析
- **极简运行时**：基于 `python:3.11-slim`，后端采用 `FastAPI + Uvicorn (单 Worker) + SQLite (WAL 模式)`，无常驻重型索引进程。
- **按需分章与增量缓存**：
  - 大体积 `.txt` 自动识别编码（`UTF-8` / `UTF-8-BOM` / `GB18030` / `UTF-16`），按字节偏移流式读取单章内容，自动过滤常见论坛编辑/审核提示行，绝不一次性全量载入内存。
  - `.docx` 提取段落与标题层级；`.doc` 采用轻量级命令行工具（`antiword` / `catdoc`）提取文本，无需安装臃肿的办公套件。
  - 章节索引按文件 `size + mtime_ns` 增量缓存在 `/data/app/cache/`，绝不修改原始文档。

---

## 技术架构与目录结构

```text
novel_reader/
├── app/
│   ├── __init__.py
│   ├── config.py          # 环境变量与轻量运行配置
│   ├── converter.py       # 本地 OpenCC 繁简转换与检索归一化
│   ├── db.py              # SQLite (WAL 模式) 数据库初始化与会话管理
│   ├── main.py            # FastAPI 路由与本地 PWA 静态资源托管
│   ├── parser.py          # .txt 流式偏移分章、.docx/.doc 提取与增量缓存
│   ├── repository.py      # 多维组合筛选 (AND/NOT)、标签、进度与独立书签存储
│   ├── scanner.py         # 按需增量扫描与 SHA-256 内容指纹重命名关联
│   └── static/            # 零外部 CDN 前端与 PWA 资源
├── tests/
│   └── test_novel_reader.py
├── Dockerfile
├── docker-compose.yml
├── export_image.ps1       # 单一版本号 Tag 镜像构建与 .tar 导出脚本
├── requirements.txt
├── .env.example
└── LICENSE
```

---

## Docker 部署方式

### 方式一：使用 `docker-compose` 启动

1. 将本地文档/小说目录挂载至容器 `/data/novels:ro`（建议使用 `:ro` 只读挂载保护源文件），应用数据目录挂载至 `/data/app`：

```yaml
services:
  novel_reader:
    image: novel_reader:0.1.0
    container_name: novel_reader
    ports:
      - "8080:8080"
    volumes:
      - ./novels:/data/novels:ro
      - ./app_data:/data/app
    environment:
      - TZ=Asia/Shanghai
      - NOVEL_READER_PORT=8080
      - NOVEL_READER_SCAN_ON_STARTUP=auto
      - NOVEL_READER_FILTER_FORUM_LINES=true
      - NOVEL_READER_OPENCC_MODE=tw2sp
    restart: unless-stopped
```

2. 启动服务：

```bash
docker compose up -d
```

3. 浏览器访问 `http://<NAS或宿主机IP>:8080`。在手机浏览器中打开后，可通过菜单选择「添加到主屏幕」以全屏 PWA 模式阅读。

---

### 方式二：导出单一版本号 `.tar` 镜像包并部署到极空间（ZOS NAS）

为避免导入极空间 NAS 后同时出现 `latest` 与版本号两个重复条目，本项目提供 `export_image.ps1` 脚本，**严格仅打单一版本号 Tag（如 `novel_reader:0.1.0`），绝不附带 `latest` Tag**。

#### 1. 构建并导出 `.tar` 镜像包

在 PowerShell 中执行：

```powershell
# 默认构建 linux/amd64 架构，输出 novel_reader-v0.1.0-amd64.tar
.\export_image.ps1 -Version 0.1.0 -Arch amd64

# 如需构建 ARM64 机型镜像，输出 novel_reader-v0.1.0-arm64.tar
.\export_image.ps1 -Version 0.1.0 -Arch arm64
```

脚本完成后会自动读取 `.tar` 包内的 `manifest.json` 校验 `RepoTags` 唯一性。也可手动检查：

```powershell
tar -xf .\novel_reader-v0.1.0-amd64.tar -O manifest.json
```

#### 2. 极空间 NAS 导入与创建容器步骤

1. 将 `novel_reader-v0.1.0-amd64.tar` 上传至极空间个人空间目录。
2. 打开极空间 **Docker** -> **镜像** -> **本地镜像** -> **导入镜像**，选择该 `.tar` 文件（导入后镜像列表仅显示 `novel_reader:0.1.0`）。
3. 双击 `novel_reader:0.1.0` 创建容器：
   - **文件夹挂载**：
     - 本地小说库目录 -> 装载路径 `/data/novels`，权限勾选 **只读（RO）**
     - 新建 `novel_reader_data` 目录 -> 装载路径 `/data/app`，权限 **读写（RW）**
   - **端口设置**：本地端口（如 `8080`）映射到容器端口 `8080`（TCP）。
   - 启动容器后，在局域网手机或电脑访问 `http://<极空间IP>:8080` 即可使用。

---

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `NOVEL_READER_NOVELS_DIR` | `/data/novels` | 文档/小说库根目录（支持嵌套子目录） |
| `NOVEL_READER_APP_DIR` | `/data/app` | 应用持久化数据根目录（存放 SQLite 与缓存） |
| `NOVEL_READER_PORT` | `8080` | Web 服务监听端口 |
| `NOVEL_READER_SCAN_ON_STARTUP` | `auto` | `auto`（仅首次空库扫描）/ `always` / `manual` |
| `NOVEL_READER_FILTER_FORUM_LINES` | `true` | 是否过滤常见论坛编辑/审核提示行 |
| `NOVEL_READER_OPENCC_MODE` | `tw2sp` | 默认繁转简模式：`tw2sp`（含词汇映射）或 `t2s`（仅字形） |

---

## 本地开发与测试

```bash
pip install -r requirements.txt

# 运行自动化测试
python -m unittest discover -s tests -v

# 本地单进程启动
uvicorn app.main:app --host 0.0.0.0 --port 8080 --workers 1
```

## 开源协议

[MIT License](./LICENSE)
