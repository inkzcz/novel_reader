# novel_reader

**轻量级本地小说/文档库管理与移动端护眼阅读器**

主打标签组合筛选、「已整理/阅读状态」管理、多格式流式兼容、离线繁简转换与护眼 PWA 阅读体验，专为家庭 NAS（极空间 ZOS、群晖、飞牛等）与局域网低资源常驻部署打造。

---

## 核心特性

### 1. 秒启动、目录级排除剪枝、SQLite 持久索引与增量扫描
- **启动不阻塞，先开网站**：服务启动时仅初始化轻量表结构并立即监听端口（毫秒级就绪，浏览器秒开）；首次自动扫描或后续书库更新均通过后台异步线程或手动触发执行，书库再大也不会阻塞 Web 访问。
- **选择性排除文件夹/文件（目录级剪枝 + 书架快捷操作）**：
  - 支持在「排除规则」面板中配置相对 `/data/novels` 的目录路径、具体文件路径与通配符/前缀规则（如 `backups/`、`quarantine/`、`.metadata/`、`*.tmp`、`~$*`），持久化存入 SQLite（WAL），也支持从书库现有子目录胶囊或书目卡片「排除」按钮一键排除单个文件或所在文件夹。
  - 执行「扫描书库」或「强制重扫」时直接在 `os.walk` 目录级剪枝跳过匹配目录与文件，显著降低 CPU 与磁盘 I/O；支持一键隐藏或从 SQLite 索引库清理已命中规则的旧记录（**绝不修改或删除磁盘源文件**）。
- **SQLite WAL 持久化索引（升级不丢数据）**：书目元数据、排除规则、标签关联、「已整理/已读」状态、书签、阅读进度与**章节字节偏移索引**统一持久化在挂载目录 `/data/app/library.sqlite3`（WAL 模式）中，并对指纹、`organized`、`reading_status`、`is_excluded`、文档格式与标签关联表建立复合索引。更换容器或升级镜像版本时，只要 `/data/app` 挂载目录不变，所有数据与已有章节索引直接复用，无需重头解析。
- **增量扫描与强制重扫按钮**：默认不开启高开销全盘文件监听；主书架顶部提供醒目的 **「扫描书库」** 与 **「强制重扫」** 按钮，实时展示扫描进度条与结果摘要（新增 / 改名移动保留 / 变更更新 / 未改动跳过 / 剪枝目录数）。文件改名或移动子目录时通过 SHA-256 内容指纹自动关联保留原有 Tag、状态、书签与阅读进度。

### 2. 标签大小写归一、「已整理/已读」标记与多维叠加筛选
- **标签大小写自动归一与合并**：新建标签、单本打标、批量打标、改名合并与检索筛选时，自动将大小写不同（或简繁不同）的同名标签视为同一标签统一关联，并在启动时自动归集历史大小写重复标签，杜绝重复标签与筛漏。
- **自由标签与批量整理**：支持自由新建/改名/删除 Tag（支持可选分类前缀如 `题材:科幻`、`题材:推理`、`状态:完结`、`专题:经典重读`），支持评分、收藏、「未打标」筛选与多选批量操作。
- **一键切换「已整理」与阅读状态**：在书架筛选栏、书目卡片/列表、批量工具栏与阅读器呼出面板中，均可直接点击切换 **「✓ 已整理 / 待整理」** 与 **「未读 / 在读 / 已读 / 弃读」**。
- **多 Tag `AND + NOT` 叠加筛选**：支持 **必须包含（AND）** 多个 Tag + **必须排除（NOT）** 某些 Tag，并可与「已整理状态」「阅读进度」「文档格式（TXT / DOCX / DOC）」「收藏 / 评分」及关键词组合叠加筛选。

### 3. 多格式按需解析与离线繁体转简体
- **多格式低内存支持**：
  - `.txt`：自动识别编码（`UTF-8` / `UTF-8-BOM` / `GB18030` / `UTF-16`），自动过滤常见论坛编辑/审核提示行，按章节字节偏移流式切片读取，超大文件秒开且内存占用极低。
  - `.docx` / `.doc`：`.docx` 提取段落与标题；`.doc` 采用轻量级命令行工具（`antiword` / `catdoc`）提取并增量缓存于 `/data/app/cache/`，无需安装臃肿的办公套件，**绝不修改原始小说文件**。
- **离线繁简转换**：内置纯本地 `opencc-python-reimplemented`，无任何外部网络请求，支持繁体转简体与常见地区词汇映射（`tw2sp` / `t2s`）；阅读器内支持一键切换「简体 / 原文」，书架搜索支持简繁互通匹配。

### 4. 清爽现代配色与移动端护眼 PWA 阅读器交互
- **零外部 CDN & 现代克制视觉**：所有 HTML/CSS/JS、图标、`manifest.json` 与 Service Worker 均本地托管；书架采用清爽浅灰画布 + 纯白细边框卡片 + 深石板蓝沉稳主色与低饱和度状态徽章，阅读器内独立切换护眼纸张主题。
- **移动端顺手交互细节**：
  - **点击正文中央呼出/收起菜单**：正文区支持直接点击中央呼出或收起控制面板（智能区分上下滑动滚动、手势翻页与文字选中），无遮罩压暗正文。
  - **底部适高抽屉面板**：护眼主题（纯白、暖黄羊皮纸、豆沙绿、深灰夜间、纯黑 OLED）+ 亮度遮罩、字号、行高、段距、边距、首行缩进、滚动/翻页模式以及目录、快捷打标、书签面板均以**屏幕下方紧凑抽屉**呈现，不遮挡上方阅读视野，排版改动实时可见。
  - **应用内安全返回主书架**：「返回书架」按钮与移动端系统返回手势均严格切回应用内主书架视图，不触发跳出应用的浏览器历史回退。
  - **同页书签一键添加/删除切换**：在当前页/当前阅读位置点击书签可一键记录，若该位置已有书签则自动高亮并在再次点击时直接删除，绝不重复堆积书签（书签与自动阅读进度独立存储）。

---

## 目录结构

```text
novel_reader/
├── app/
│   ├── __init__.py
│   ├── config.py          # 环境变量与持久化路径配置（默认 library.sqlite3）
│   ├── converter.py       # 纯本地离线 OpenCC 繁简转换与检索归一化
│   ├── db.py              # SQLite (WAL 模式) 表结构、排除规则表、复合索引与无损迁移
│   ├── exclusions.py      # 目录级剪枝、路径前缀与通配符排除规则引擎
│   ├── main.py            # 非阻塞启动 FastAPI 服务与本地 PWA 静态托管
│   ├── parser.py          # .txt 流式字节偏移分章、.docx/.doc 提取与增量缓存
│   ├── repository.py      # 多维叠加筛选 (AND/NOT/格式/状态)、标签、进度与独立书签
│   ├── scanner.py         # 后台非阻塞增量/强制扫描、进度追踪与指纹关联
│   └── static/            # 零外部 CDN 现代高级感前端与 PWA 资源
├── tests/
│   └── test_novel_reader.py
├── Dockerfile
├── docker-compose.yml
├── export_image.ps1       # 单一版本号 Tag 镜像构建与 .tar 导出校验脚本
├── requirements.txt
├── .env.example
└── LICENSE
```

---

## Docker 部署与极空间（ZOS NAS）导入指南

### 方式一：`docker-compose` 部署

```yaml
services:
  novel_reader:
    image: novel_reader:0.4.0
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

启动服务：

```bash
docker compose up -d
```

---

### 方式二：导出单一版本号 `.tar` 镜像包部署到极空间（ZOS NAS）

使用 `export_image.ps1` 构建并导出镜像时，**严格仅打单一版本号 Tag（如 `novel_reader:0.4.0`），绝不附带 `latest` Tag**，并禁用多余的 provenance/SBOM 附加索引，确保导入极空间后本地镜像列表干净唯一。

#### 1. 构建并导出 `.tar` 包

```powershell
# 默认构建 linux/amd64，输出 novel_reader-v0.4.0-amd64.tar
.\export_image.ps1 -Version 0.4.0 -Arch amd64

# 构建 ARM64 架构，输出 novel_reader-v0.4.0-arm64.tar
.\export_image.ps1 -Version 0.4.0 -Arch arm64
```

检查 `.tar` 包内 `RepoTags`：

```powershell
tar -xf .\novel_reader-v0.4.0-amd64.tar -O manifest.json
```

#### 2. 极空间 NAS 导入与挂载配置（支持跨版本无损升级）

1. 将 `novel_reader-v0.4.0-amd64.tar` 上传至极空间目录。
2. 打开极空间 **Docker → 镜像 → 本地镜像 → 导入镜像**，导入后镜像列表仅显示 `novel_reader:0.4.0`。
3. 创建或升级容器：
   - **文件夹挂载**：
     - 本地小说/文档目录 → `/data/novels`（建议勾选 **只读 `RO`**）
     - 应用持久化目录 → `/data/app`（保持 **读写 `RW`**，存放 `library.sqlite3` 与 `cache/`；升级版本时只要挂载目录不变，所有标签、排除规则、「已整理/已读」标记、书签、阅读进度及章节索引会自动迁移并完整保留）
   - **端口映射**：本地端口（如 `8080`）→ 容器端口 `8080`（TCP）。
4. 启动后浏览器访问 `http://<极空间IP>:8080`，秒开进入主书架（标题栏显示当前运行版本 `v0.4.0`）；手机浏览器可「添加到主屏幕」作为全屏护眼阅读器使用。

---

## 本地开发与测试

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
uvicorn app.main:app --host 0.0.0.0 --port 8080 --workers 1
```

## 开源协议

[MIT License](./LICENSE)
