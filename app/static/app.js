/* =========================================================
   novel_reader v0.4.0 Zero-CDN Mobile Eye-Care PWA Client
   ========================================================= */

(function () {
  "use strict";

  const STORAGE_KEY = "novel_reader_prefs_v4";

  const READER_THEME_META_COLORS = {
    white: "#FFFFFF",
    parchment: "#F5EEDB",
    green: "#D8EBD8",
    dark: "#1A1D22",
    oled: "#000000",
  };

  const BOOKSHELF_META_COLOR = "#FFFFFF";

  const FONT_STACKS = {
    sans: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
    serif: '"Songti SC", "STSong", "SimSun", "Noto Serif CJK SC", Georgia, serif',
    kai: '"Kaiti SC", "STKaiti", "KaiTi", "DFKai-SB", serif',
  };

  const STATUS_LABELS = {
    unread: "未读",
    reading: "在读",
    finished: "已读",
    dropped: "弃读",
  };

  const RULE_TYPE_LABELS = {
    folder: "目录剪枝",
    file: "指定文件",
    glob: "通配规则",
    auto: "路径前缀",
  };

  const DEFAULT_PREFS = {
    theme: "parchment",
    dimmer: 0,
    pageMode: "scroll", // 'scroll' | 'paginated'
    openccProfile: "raw", // 'raw' | 'tw2sp' | 't2s'
    lastSimplifiedMode: "tw2sp",
    fontFamily: "sans",
    fontSize: 19,
    lineHeight: 1.85,
    paraGap: 14,
    paddingX: 20,
    firstLineIndent: true,
    bookshelfView: "grid", // 'grid' | 'list'
  };

  function loadPrefs() {
    try {
      const raw =
        localStorage.getItem(STORAGE_KEY) ||
        localStorage.getItem("novel_reader_prefs_v3") ||
        localStorage.getItem("novel_reader_prefs_v2") ||
        localStorage.getItem("novel_reader_prefs_v1");
      if (!raw) return { ...DEFAULT_PREFS };
      return { ...DEFAULT_PREFS, ...JSON.parse(raw) };
    } catch (_err) {
      return { ...DEFAULT_PREFS };
    }
  }

  function savePrefs() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state.prefs));
    } catch (_err) {
      // Ignore storage quota restrictions
    }
  }

  const state = {
    prefs: loadPrefs(),
    stats: null,
    tags: [],
    books: [],
    excludeRules: [],
    excludedBookCount: 0,
    libraryFolders: [],
    quickExcludeBook: null,
    totalBooks: 0,
    page: 1,
    pageSize: 36,
    scanPollTimer: null,
    filters: {
      q: "",
      organized: "all",
      readingStatus: "all",
      ext: "all",
      favorite: false,
      untagged: false,
      minRating: 0,
      includeTags: new Set(),
      excludeTags: new Set(),
      sort: "recent_read",
    },
    batchMode: false,
    selectedBookIds: new Set(),
    batchTagOps: new Map(),
    editModalSelectedTags: new Set(),

    reader: {
      active: false,
      book: null,
      chapters: [],
      tocReversed: false,
      tocFilter: "",
      chapterIndex: 0,
      chapterData: null,
      bookmarks: [],
      menuOpen: false,
      activePanel: null, // 'toc' | 'settings' | 'tags' | 'bookmarks' | null
      pageIndex: 0,
      totalPages: 1,
      pageStepPx: 1,
      progressTimer: null,
    },
  };

  const $ = (id) => document.getElementById(id);

  function isSimplifiedActive() {
    return state.prefs.openccProfile !== "raw";
  }

  function activeOpenccMode() {
    return state.prefs.openccProfile === "t2s" ? "t2s" : "tw2sp";
  }

  function normalizeTagKeyClient(name) {
    return String(name || "").trim().replace(/：/g, ":").replace(/\s+/g, " ").toLowerCase();
  }

  function formatBytes(bytes) {
    if (!bytes || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, durationMs = 2300) {
    const container = $("toast-container");
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, durationMs);
  }

  async function apiRequest(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.body);
    }
    const resp = await fetch(path, { ...options, headers });
    if (!resp.ok) {
      let detail = `请求失败 (${resp.status})`;
      try {
        const errJson = await resp.json();
        if (errJson && errJson.detail) detail = errJson.detail;
      } catch (_e) {
        // Ignore fallback
      }
      throw new Error(detail);
    }
    return resp.json();
  }

  // --- Apply Visual & Typography Preferences ---
  function applyVisualPrefs() {
    const p = state.prefs;

    const readerView = $("reader-view");
    readerView.setAttribute("data-reader-theme", p.theme);

    const metaTheme = $("meta-theme-color");
    if (metaTheme) {
      const color = state.reader.active
        ? READER_THEME_META_COLORS[p.theme] || "#F5EEDB"
        : BOOKSHELF_META_COLOR;
      metaTheme.setAttribute("content", color);
    }

    const mask = $("brightness-mask");
    mask.classList.toggle("hidden", !state.reader.active || p.dimmer <= 0);
    mask.style.opacity = String(Math.max(0, Math.min(0.75, p.dimmer / 100)));

    const rootStyle = document.documentElement.style;
    rootStyle.setProperty("--reader-font-size", `${p.fontSize}px`);
    rootStyle.setProperty("--reader-line-height", String(p.lineHeight));
    rootStyle.setProperty("--reader-para-gap", `${p.paraGap}px`);
    rootStyle.setProperty("--reader-padding-x", `${p.paddingX}px`);
    rootStyle.setProperty("--reader-indent", p.firstLineIndent ? "2em" : "0");
    rootStyle.setProperty("--reader-font-family", FONT_STACKS[p.fontFamily] || FONT_STACKS.sans);

    $("label-global-simplified").textContent = isSimplifiedActive() ? "简体" : "原文";
    $("btn-callout-simplified").textContent = isSimplifiedActive() ? "简/原: 简体" : "简/原: 原文";
    $("btn-callout-simplified").classList.toggle("active", isSimplifiedActive());

    $("label-view-mode").textContent = p.bookshelfView === "grid" ? "列表" : "卡片";
    $("books-container").className = p.bookshelfView === "grid" ? "books-grid" : "books-list";

    document.querySelectorAll("[data-set-theme]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.setTheme === p.theme);
    });
    $("slider-dimmer").value = String(p.dimmer);
    $("val-dimmer").textContent = `${p.dimmer}%`;

    document.querySelectorAll("[data-pagemode]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.pagemode === p.pageMode);
    });
    $("select-opencc-profile").value = p.openccProfile;

    document.querySelectorAll("[data-font]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.font === p.fontFamily);
    });
    $("slider-fontsize").value = String(p.fontSize);
    $("val-fontsize").textContent = String(p.fontSize);
    $("slider-lineheight").value = String(p.lineHeight);
    $("val-lineheight").textContent = Number(p.lineHeight).toFixed(2);
    $("slider-paragap").value = String(p.paraGap);
    $("val-paragap").textContent = String(p.paraGap);
    $("slider-paddingx").value = String(p.paddingX);
    $("val-paddingx").textContent = String(p.paddingX);
    $("btn-toggle-indent").classList.toggle("active", Boolean(p.firstLineIndent));

    if (state.reader.active) {
      syncReaderModeContainers();
    }
  }

  // =========================================================
  // Bookshelf Data, Non-Blocking Scan Polling & Rendering
  // =========================================================
  async function refreshAllBookshelfData() {
    await Promise.all([loadStats(), loadTags(), loadBooks()]);
  }

  function applyStatsToDom(stats) {
    if (!stats) return;
    state.stats = stats;
    if (stats.version) {
      $("app-version-badge").textContent = `v${stats.version}`;
    }
    $("library-summary-badge").textContent = `共 ${stats.total} 册 · 已整理 ${stats.organized}`;
    $("stat-total").textContent = stats.total;
    $("stat-organized").textContent = stats.organized;
    $("stat-unorganized").textContent = stats.unorganized;
    $("stat-unread").textContent = stats.unread;
    $("stat-reading").textContent = stats.reading;
    $("stat-finished").textContent = stats.finished;
    $("stat-dropped").textContent = stats.dropped;
    $("stat-txt").textContent = stats.txt_count ?? 0;
    $("stat-docx").textContent = stats.docx_count ?? 0;
    $("stat-doc").textContent = stats.doc_count ?? 0;
    $("stat-favorites").textContent = stats.favorites;
    $("stat-untagged").textContent = stats.untagged;

    const ruleCount = stats.exclude_rule_count ?? 0;
    $("label-exclusions-btn").textContent = ruleCount > 0 ? `排除规则 (${ruleCount})` : "排除规则";
  }

  async function loadStats() {
    try {
      const stats = await apiRequest("/api/library/stats");
      applyStatsToDom(stats);
      if (stats.scan_status && stats.scan_status.running) {
        renderScanProgressBanner(stats.scan_status);
        startScanPolling();
      }
    } catch (err) {
      showToast(err.message);
    }
  }

  async function triggerLibraryScan(force = false) {
    if (
      force &&
      !window.confirm("强制重扫将重新校验未排除文件的指纹并刷新解析缓存（已有的标签、已整理/已读标记、书签、阅读进度与排除规则均完整保留）。确定继续吗？")
    ) {
      return;
    }

    $("btn-scan-library").disabled = true;
    $("btn-force-scan").disabled = true;
    $("label-scan-btn").textContent = "扫描中...";

    try {
      const res = await apiRequest(`/api/library/scan?force=${force}&background=true`, {
        method: "POST",
      });
      renderScanProgressBanner(res.scan_status);
      startScanPolling();
    } catch (err) {
      $("btn-scan-library").disabled = false;
      $("btn-force-scan").disabled = false;
      $("label-scan-btn").textContent = "扫描书库";
      showToast(err.message);
    }
  }

  function renderScanProgressBanner(scanStatus) {
    if (!scanStatus) return;
    const banner = $("scan-banner");
    const dot = $("scan-spinner");
    const titleEl = $("scan-banner-title");
    const detailEl = $("scan-banner-detail");
    const fillEl = $("scan-progress-fill");
    const dismissBtn = $("btn-dismiss-scan-banner");

    if (scanStatus.running) {
      banner.classList.remove("hidden");
      dismissBtn.classList.add("hidden");
      dot.classList.add("pulsing");
      $("btn-scan-library").disabled = true;
      $("btn-force-scan").disabled = true;
      $("label-scan-btn").textContent = "扫描中...";

      const modeLabel = scanStatus.mode === "force" ? "强制全量重扫" : "增量扫描";
      const pct = Math.round(scanStatus.percent || 0);
      titleEl.textContent = `${modeLabel}进行中 (${scanStatus.processed_files || 0} / ${scanStatus.total_files || 0} · ${pct}%)`;
      detailEl.textContent = scanStatus.current_file ? `当前：${scanStatus.current_file}` : "正在扫描并剪枝排除目录...";
      fillEl.style.width = `${pct}%`;
      return;
    }

    $("btn-scan-library").disabled = false;
    $("btn-force-scan").disabled = false;
    $("label-scan-btn").textContent = "扫描书库";
    dot.classList.remove("pulsing");

    if (scanStatus.error) {
      banner.classList.remove("hidden");
      dismissBtn.classList.remove("hidden");
      titleEl.textContent = "扫描出现异常";
      detailEl.textContent = scanStatus.error;
      fillEl.style.width = "100%";
      return;
    }

    if (scanStatus.last_result) {
      const r = scanStatus.last_result;
      banner.classList.remove("hidden");
      dismissBtn.classList.remove("hidden");
      const modeText = r.mode === "force" ? "强制重扫完成" : "增量扫描完成";
      const pruneParts = [];
      if (r.pruned_dirs > 0) pruneParts.push(`剪枝目录 ${r.pruned_dirs}`);
      if (r.skipped_excluded_files > 0) pruneParts.push(`排除文件 ${r.skipped_excluded_files}`);
      const pruneSuffix = pruneParts.length ? ` · ${pruneParts.join(" / ")}` : "";

      titleEl.textContent = `${modeText}（耗时 ${r.duration_ms ?? 0} ms）`;
      detailEl.textContent = `有效书目 ${r.total_on_disk} 册 · 新增 ${r.added} · 改名/移动保留 ${r.relinked} · 变更更新 ${r.updated} · 未变跳过 ${r.unchanged}${pruneSuffix}`;
      fillEl.style.width = "100%";
    }
  }

  function startScanPolling() {
    if (state.scanPollTimer) return;
    state.scanPollTimer = setInterval(async () => {
      try {
        const res = await apiRequest("/api/library/scan/status");
        applyStatsToDom(res.stats);
        renderScanProgressBanner(res.scan_status);
        if (!res.scan_status.running) {
          clearInterval(state.scanPollTimer);
          state.scanPollTimer = null;
          state.page = 1;
          await Promise.all([loadTags(), loadBooks()]);
        }
      } catch (_err) {
        clearInterval(state.scanPollTimer);
        state.scanPollTimer = null;
      }
    }, 350);
  }

  async function loadTags() {
    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const data = await apiRequest(`/api/tags?${params.toString()}`);
      state.tags = data.items || [];
      renderTagFilterBar();
    } catch (err) {
      showToast(err.message);
    }
  }

  async function loadBooks() {
    const f = state.filters;
    const params = new URLSearchParams({
      q: f.q,
      organized: f.organized,
      reading_status: f.readingStatus,
      ext: f.ext,
      favorite: String(f.favorite),
      untagged: String(f.untagged),
      min_rating: String(f.minRating),
      include_tags: Array.from(f.includeTags).join(","),
      exclude_tags: Array.from(f.excludeTags).join(","),
      sort: f.sort,
      page: String(state.page),
      page_size: String(state.pageSize),
      simplified: String(isSimplifiedActive()),
      mode: activeOpenccMode(),
    });

    try {
      const data = await apiRequest(`/api/books?${params.toString()}`);
      state.books = data.items || [];
      state.totalBooks = data.total || 0;
      renderBookshelf();
      updateResetFiltersButton();
    } catch (err) {
      showToast(err.message);
    }
  }

  function hasActiveFilters() {
    const f = state.filters;
    return (
      f.q.trim() !== "" ||
      f.organized !== "all" ||
      f.readingStatus !== "all" ||
      f.ext !== "all" ||
      f.favorite ||
      f.untagged ||
      f.minRating > 0 ||
      f.includeTags.size > 0 ||
      f.excludeTags.size > 0
    );
  }

  function updateResetFiltersButton() {
    $("btn-reset-filters").classList.toggle("hidden", !hasActiveFilters());
  }

  function formatTagChipHtml(tag, prefixSymbol = "") {
    const label = tag.display_name || tag.name;
    const idx = label.indexOf(":");
    if (idx > 0) {
      const cat = escapeHtml(label.slice(0, idx + 1));
      const rest = escapeHtml(label.slice(idx + 1));
      return `${prefixSymbol ? `<span>${prefixSymbol}</span>` : ""}<span class="tag-cat">${cat}</span><span>${rest}</span>`;
    }
    return `${prefixSymbol ? `<span>${prefixSymbol}</span>` : ""}<span>${escapeHtml(label)}</span>`;
  }

  function renderTagFilterBar() {
    const wrap = $("tag-filter-list");
    if (!state.tags.length) {
      wrap.innerHTML = '<span class="muted-text">暂无标签，可在「标签管理」或阅读器底部面板中创建</span>';
      return;
    }

    wrap.innerHTML = state.tags
      .map((tag) => {
        const isInc = state.filters.includeTags.has(tag.id);
        const isExc = state.filters.excludeTags.has(tag.id);
        const cls = isInc ? "tag-chip state-include" : isExc ? "tag-chip state-exclude" : "tag-chip";
        const sym = isInc ? "+ " : isExc ? "− " : "";
        return `<button type="button" class="${cls}" data-filter-tag-id="${tag.id}" title="单击包含(AND)，再点排除(NOT)">
          ${formatTagChipHtml(tag, sym)}
          <small style="opacity:0.72">(${tag.book_count ?? 0})</small>
        </button>`;
      })
      .join("");
  }

  function renderBookshelf() {
    const container = $("books-container");
    const emptyEl = $("empty-state");
    const pageBar = $("pagination-bar");

    if (!state.books.length) {
      container.innerHTML = "";
      emptyEl.classList.remove("hidden");
      pageBar.classList.add("hidden");
      return;
    }

    emptyEl.classList.add("hidden");

    container.innerHTML = state.books
      .map((book) => {
        const checked = state.selectedBookIds.has(book.id) ? "checked" : "";
        const checkboxHtml = state.batchMode
          ? `<input type="checkbox" class="batch-checkbox" data-select-book="${book.id}" ${checked} aria-label="选择书目" />`
          : "";

        const orgClass = book.organized ? "organized-switch-btn is-organized" : "organized-switch-btn";
        const orgText = book.organized ? "✓ 已整理" : "待整理";

        const folderHint = book.folder_rel ? `<span title="所在子目录">${escapeHtml(book.folder_rel)}</span> · ` : "";
        const authorPart = book.display_author ? `<span>${escapeHtml(book.display_author)}</span> · ` : "";
        const chapPart = book.chapter_count > 0 ? ` · ${book.chapter_count} 章` : "";
        const bmPart = book.bookmark_count > 0 ? ` · 书签 ${book.bookmark_count}` : "";
        const ratingPart = book.rating > 0 ? ` · ${"★".repeat(book.rating)}` : "";

        const pct = book.progress ? book.progress.overall_percent : 0;
        const progressText = book.progress
          ? `${escapeHtml(book.progress.chapter_title || `第 ${book.progress.chapter_index + 1} 章`)} · ${pct}%`
          : "未开始阅读";

        const tagsHtml = (book.tags || [])
          .map(
            (t) =>
              `<button type="button" class="book-tag-pill" data-quick-filter-tag="${t.id}" title="点击按此标签筛选">${escapeHtml(
                t.display_name || t.name
              )}</button>`
          )
          .join("");

        return `
        <article class="book-card" data-book-card="${book.id}">
          <div class="book-card-top">
            <div class="book-title-group">
              ${checkboxHtml}
              <div>
                <button type="button" class="book-title-link" data-open-book="${book.id}">
                  ${escapeHtml(book.display_title || book.title)}
                </button>
                <div class="book-meta-line">
                  <span class="ext-badge">${escapeHtml(book.ext.replace(".", ""))}</span>
                  <span>${folderHint}${authorPart}${formatBytes(book.file_size)}${chapPart}${bmPart}${ratingPart}</span>
                </div>
              </div>
            </div>
            <button type="button" class="${orgClass}" data-toggle-organized="${book.id}" title="点击切换已整理状态">
              ${orgText}
            </button>
          </div>

          <div class="book-progress-row">
            <span class="muted-text" style="max-width:74%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${progressText}</span>
            <div class="mini-progress-track"><div class="mini-progress-fill" style="width:${pct}%"></div></div>
          </div>

          ${tagsHtml ? `<div class="book-tags-row">${tagsHtml}</div>` : ""}

          <div class="book-status-bar">
            <select class="status-badge-select" data-status-tone="${book.reading_status}" data-change-status="${book.id}" aria-label="阅读状态">
              <option value="unread" ${book.reading_status === "unread" ? "selected" : ""}>未读</option>
              <option value="reading" ${book.reading_status === "reading" ? "selected" : ""}>在读</option>
              <option value="finished" ${book.reading_status === "finished" ? "selected" : ""}>已读</option>
              <option value="dropped" ${book.reading_status === "dropped" ? "selected" : ""}>弃读</option>
            </select>

            <div class="book-quick-icons">
              <button type="button" class="icon-btn ${book.is_favorite ? "fav-active" : ""}" data-toggle-fav="${book.id}" title="收藏">
                ${book.is_favorite ? "★ 收藏" : "☆ 收藏"}
              </button>
              <button type="button" class="icon-btn" data-edit-book="${book.id}" title="编辑书名作者与标签">
                编辑
              </button>
              <button type="button" class="icon-btn" data-quick-exclude="${book.id}" title="排除此文件或所在文件夹">
                排除
              </button>
            </div>
          </div>
        </article>`;
      })
      .join("");

    const totalPages = Math.max(1, Math.ceil(state.totalBooks / state.pageSize));
    if (totalPages > 1) {
      pageBar.classList.remove("hidden");
      $("page-info-text").textContent = `第 ${state.page} / ${totalPages} 页（共 ${state.totalBooks} 册）`;
      $("btn-page-prev").disabled = state.page <= 1;
      $("btn-page-next").disabled = state.page >= totalPages;
    } else {
      pageBar.classList.add("hidden");
    }

    $("batch-selected-count").textContent = String(state.selectedBookIds.size);
  }

  // --- Quick Single-Book Mutations ---
  async function toggleBookOrganized(bookId) {
    const book =
      (state.reader.active && state.reader.book && state.reader.book.id === bookId
        ? state.reader.book
        : null) || state.books.find((b) => b.id === bookId);
    if (!book) return;

    const nextVal = !book.organized;
    try {
      const res = await apiRequest(`/api/books/${bookId}`, {
        method: "PATCH",
        body: { organized: nextVal },
      });
      syncUpdatedBookInState(res.book);
      loadStats();
      showToast(nextVal ? "已标记为「已整理」" : "已设为「待整理」");
    } catch (err) {
      showToast(err.message);
    }
  }

  async function changeBookStatus(bookId, newStatus) {
    try {
      const res = await apiRequest(`/api/books/${bookId}`, {
        method: "PATCH",
        body: { reading_status: newStatus },
      });
      syncUpdatedBookInState(res.book);
      loadStats();
      showToast(`阅读状态已设为「${STATUS_LABELS[newStatus] || newStatus}」`);
    } catch (err) {
      showToast(err.message);
    }
  }

  async function toggleBookFavorite(bookId) {
    const book =
      (state.reader.active && state.reader.book && state.reader.book.id === bookId
        ? state.reader.book
        : null) || state.books.find((b) => b.id === bookId);
    if (!book) return;

    const nextFav = !book.is_favorite;
    try {
      const res = await apiRequest(`/api/books/${bookId}`, {
        method: "PATCH",
        body: { is_favorite: nextFav },
      });
      syncUpdatedBookInState(res.book);
      loadStats();
    } catch (err) {
      showToast(err.message);
    }
  }

  function syncUpdatedBookInState(updatedBook) {
    if (!updatedBook) return;
    const idx = state.books.findIndex((b) => b.id === updatedBook.id);
    if (idx >= 0) {
      const oldProgress = state.books[idx].progress;
      state.books[idx] = {
        ...updatedBook,
        progress: updatedBook.progress || oldProgress,
      };
      renderBookshelf();
    }
    if (state.reader.active && state.reader.book && state.reader.book.id === updatedBook.id) {
      state.reader.book = {
        ...updatedBook,
        progress: updatedBook.progress || state.reader.book.progress,
      };
      renderReaderBookControls();
    }
  }

  // =========================================================
  // Exclusion Rules Management & Bookshelf Quick Exclude
  // =========================================================
  async function loadExclusionsModalData() {
    try {
      const [exclData, foldersData] = await Promise.all([
        apiRequest("/api/exclusions"),
        apiRequest("/api/library/folders"),
      ]);
      state.excludeRules = exclData.items || [];
      state.excludedBookCount = exclData.excluded_book_count || 0;
      state.libraryFolders = foldersData.items || [];
      renderExclusionsModal();
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderExclusionsModal() {
    $("exclusion-summary-text").textContent = `当前已隐藏命中记录 ${state.excludedBookCount} 册`;

    // Folder quick-pick chips
    const folderBlock = $("exclusion-folders-block");
    const folderWrap = $("exclusion-folders-list");
    if (state.libraryFolders.length > 0) {
      folderBlock.classList.remove("hidden");
      folderWrap.innerHTML = state.libraryFolders
        .map((f) => {
          const cls = f.excluded ? "tag-chip state-exclude" : "tag-chip";
          const sym = f.excluded ? "已排除 " : "+ ";
          return `<button type="button" class="${cls}" data-pick-exclude-folder="${escapeHtml(f.path)}" ${
            f.excluded ? "disabled" : ""
          }>${sym}${escapeHtml(f.path)}</button>`;
        })
        .join("");
    } else {
      folderBlock.classList.add("hidden");
    }

    // Rules list
    const listEl = $("exclusion-rules-list");
    if (!state.excludeRules.length) {
      listEl.innerHTML =
        '<p class="muted-text">当前尚未配置自定义排除规则（系统默认自动跳过隐藏点目录与 ~$ 临时锁文件）。</p>';
      return;
    }

    listEl.innerHTML = state.excludeRules
      .map((r) => {
        const typeLabel = RULE_TYPE_LABELS[r.rule_type] || "规则";
        const noteHtml = r.note ? `<span class="muted-text"> · ${escapeHtml(r.note)}</span>` : "";
        const matchText = r.matched_count > 0 ? ` · 命中索引 ${r.matched_count} 册` : "";
        return `
        <div class="tag-manager-item ${r.enabled ? "" : "rule-disabled"}">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
              <code class="rule-pattern-code">${escapeHtml(r.pattern)}</code>
              <span class="rule-type-badge">${typeLabel}</span>
            </div>
            <div class="muted-text" style="margin-top:2px;">
              ${r.enabled ? "启用中（扫描自动跳过）" : "已停用"}${matchText}${noteHtml}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button type="button" class="btn btn-sm btn-surface" data-toggle-exclude-rule="${r.id}" data-rule-enabled="${r.enabled}">
              ${r.enabled ? "停用" : "启用"}
            </button>
            <button type="button" class="btn btn-sm btn-danger-outline" data-delete-exclude-rule="${r.id}">
              删除
            </button>
          </div>
        </div>`;
      })
      .join("");
  }

  function openQuickExcludeModal(bookId) {
    const book = state.books.find((b) => b.id === bookId);
    if (!book) return;
    state.quickExcludeBook = book;

    $("qe-book-title").textContent = book.display_title || book.title;
    $("qe-book-path").textContent = `相对路径：${book.rel_path}`;
    $("qe-file-pattern").textContent = book.rel_path;

    const folderBtn = $("btn-qe-folder");
    if (book.folder_rel) {
      folderBtn.disabled = false;
      $("qe-folder-pattern").textContent = `${book.folder_rel}（跳过该目录及子目录下全部文件）`;
    } else {
      folderBtn.disabled = true;
      $("qe-folder-pattern").textContent = "该文件直接位于书库根目录，不可排除整个根目录";
    }

    $("checkbox-qe-purge").checked = false;
    openModal("modal-quick-exclude");
  }

  async function submitQuickExclude(kind) {
    const book = state.quickExcludeBook;
    if (!book) return;

    const isFolder = kind === "folder";
    if (isFolder && !book.folder_rel) return;

    const pattern = isFolder ? book.folder_rel : book.rel_path;
    const ruleType = isFolder ? "folder" : "file";
    const purge = $("checkbox-qe-purge").checked;

    try {
      const res = await apiRequest("/api/exclusions", {
        method: "POST",
        body: {
          pattern,
          rule_type: ruleType,
          note: isFolder ? "书架快捷排除目录" : "书架快捷排除单文件",
          apply_now: true,
          purge,
        },
      });
      closeModal("modal-quick-exclude");
      closeModal("modal-edit-book");
      applyStatsToDom(res.stats);
      await Promise.all([loadTags(), loadBooks()]);

      const countAffected = purge
        ? res.applied?.purged ?? 0
        : res.applied?.newly_hidden ?? 0;
      const actionVerb = purge ? "已从索引库清理" : "已从书架隐藏";
      showToast(`已排除「${res.rule.pattern}」，${actionVerb} ${countAffected} 册（源文件未改动）`, 3000);
    } catch (err) {
      showToast(err.message);
    }
  }

  // =========================================================
  // Other Modals: Tag Manager, Edit Book, Batch Tags
  // =========================================================
  function openModal(id) {
    $(id).classList.remove("hidden");
  }

  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  function renderTagManagerModal() {
    const listEl = $("tag-manager-list");
    if (!state.tags.length) {
      listEl.innerHTML = '<p class="muted-text">当前尚无标签，可在上方输入框创建（大小写自动合并，如 题材:科幻）。</p>';
      return;
    }

    listEl.innerHTML = state.tags
      .map(
        (t) => `
        <div class="tag-manager-item">
          <div>
            <strong>${escapeHtml(t.name)}</strong>
            <span class="muted-text">（关联 ${t.book_count ?? 0} 册）</span>
          </div>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn btn-sm btn-surface" data-rename-tag="${t.id}" data-tag-name="${escapeHtml(t.name)}">改名/合并</button>
            <button type="button" class="btn btn-sm btn-danger-outline" data-delete-tag="${t.id}">删除</button>
          </div>
        </div>`
      )
      .join("");
  }

  function openEditBookModal(bookId) {
    const book = state.books.find((b) => b.id === bookId);
    if (!book) return;

    $("edit-book-id").value = String(book.id);
    $("edit-book-title").value = book.title;
    $("edit-book-author").value = book.author || "";
    $("edit-book-status").value = book.reading_status || "unread";
    $("edit-book-rating").value = String(book.rating || 0);
    $("edit-book-organized").checked = Boolean(book.organized);
    $("edit-book-favorite").checked = Boolean(book.is_favorite);
    $("edit-book-filepath").textContent = book.rel_path;
    $("edit-book-quick-tag").value = "";

    state.editModalSelectedTags = new Set((book.tags || []).map((t) => t.id));
    renderEditBookTagsPicker();
    openModal("modal-edit-book");
  }

  function renderEditBookTagsPicker() {
    const wrap = $("edit-book-tags-picker");
    if (!state.tags.length) {
      wrap.innerHTML = '<span class="muted-text">暂无可选标签，可在上方输入新建</span>';
      return;
    }
    wrap.innerHTML = state.tags
      .map((t) => {
        const active = state.editModalSelectedTags.has(t.id);
        return `<button type="button" class="tag-chip ${active ? "state-include" : ""}" data-edit-pick-tag="${t.id}">
          ${formatTagChipHtml(t, active ? "✓ " : "")}
        </button>`;
      })
      .join("");
  }

  function openBatchTagsModal() {
    if (state.selectedBookIds.size === 0) {
      showToast("请先勾选需要操作的书目");
      return;
    }
    state.batchTagOps.clear();
    $("batch-new-tag-input").value = "";
    renderBatchTagsPicker();
    openModal("modal-batch-tags");
  }

  function renderBatchTagsPicker() {
    const wrap = $("batch-tags-picker");
    if (!state.tags.length) {
      wrap.innerHTML = '<span class="muted-text">暂无标签，可在上方直接输入创建并纳入批量添加</span>';
      return;
    }
    wrap.innerHTML = state.tags
      .map((t) => {
        const op = state.batchTagOps.get(t.id);
        const cls = op === "add" ? "tag-chip state-include" : op === "remove" ? "tag-chip state-exclude" : "tag-chip";
        const sym = op === "add" ? "+ " : op === "remove" ? "− " : "";
        return `<button type="button" class="${cls}" data-batch-op-tag="${t.id}">
          ${formatTagChipHtml(t, sym)}
        </button>`;
      })
      .join("");
  }

  // =========================================================
  // Mobile Eye-Care Reader, In-App Back, Bottom Sheet & Same-Page Bookmark Toggle
  // =========================================================
  async function openBookInReader(bookId) {
    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const tocData = await apiRequest(`/api/books/${bookId}/toc?${params.toString()}`);

      state.reader.active = true;
      state.reader.book = tocData.book;
      state.reader.chapters = tocData.chapters || [];
      state.reader.bookmarks = tocData.bookmarks || [];
      state.reader.menuOpen = false;
      state.reader.activePanel = null;

      if (!window.history.state || window.history.state.novelReaderView !== "reader") {
        window.history.pushState({ novelReaderView: "reader", bookId }, "", "#reader");
      }

      $("bookshelf-view").classList.add("hidden");
      $("reader-view").classList.remove("hidden");
      closeReaderCalloutMenu();
      applyVisualPrefs();

      const prog = tocData.book.progress;
      const startChapter = prog ? Math.min(prog.chapter_index, Math.max(0, state.reader.chapters.length - 1)) : 0;
      const startRatio = prog ? prog.position_ratio : 0;

      renderReaderBookControls();
      renderTocList();
      renderBookmarksList();

      await loadReaderChapter(startChapter, { targetRatio: startRatio });
    } catch (err) {
      showToast(err.message);
    }
  }

  function closeReaderToBookshelf() {
    if (!state.reader.active) return;
    flushReadingProgressNow();
    state.reader.active = false;
    closeReaderCalloutMenu();
    $("reader-view").classList.add("hidden");
    $("bookshelf-view").classList.remove("hidden");

    const cleanUrl = window.location.pathname + window.location.search;
    window.history.replaceState({ novelReaderView: "bookshelf" }, "", cleanUrl);

    applyVisualPrefs();
    refreshAllBookshelfData();
  }

  function syncReaderModeContainers() {
    const isPaged = state.prefs.pageMode === "paginated";
    $("reader-scroll-container").classList.toggle("hidden", isPaged);
    $("reader-paged-container").classList.toggle("hidden", !isPaged);

    if (state.reader.active && state.reader.chapterData) {
      if (isPaged) {
        requestAnimationFrame(() => {
          recalculatePagination(getCurrentPositionRatio());
        });
      } else {
        updateReaderStatusStrip();
      }
    }
  }

  async function loadReaderChapter(chapterIndex, options = {}) {
    if (!state.reader.book) return;
    const totalCh = Math.max(1, state.reader.chapters.length);
    const safeIdx = Math.max(0, Math.min(chapterIndex, totalCh - 1));

    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const chData = await apiRequest(
        `/api/books/${state.reader.book.id}/chapters/${safeIdx}?${params.toString()}`
      );

      state.reader.chapterIndex = chData.index;
      state.reader.chapterData = chData;

      renderChapterContent(chData);
      renderTocList();
      updateCalloutProgressDock();

      if (state.prefs.pageMode === "paginated") {
        requestAnimationFrame(() => {
          if (options.goLastPage) {
            recalculatePagination(1.0, true);
          } else if (typeof options.paragraphIndex === "number" && options.paragraphIndex > 0) {
            const ratioEstimate =
              chData.paragraphs.length > 0 ? options.paragraphIndex / chData.paragraphs.length : 0;
            recalculatePagination(options.targetRatio || ratioEstimate);
          } else {
            recalculatePagination(options.targetRatio || 0);
          }
          syncBookmarkToggleVisualState();
          scheduleReadingProgressSave();
        });
      } else {
        const scroller = $("reader-scroll-container");
        requestAnimationFrame(() => {
          if (typeof options.paragraphIndex === "number" && options.paragraphIndex > 0) {
            const pEl = scroller.querySelector(`[data-p-idx="${options.paragraphIndex}"]`);
            if (pEl) {
              pEl.scrollIntoView({ block: "start" });
            } else if (options.targetRatio) {
              scroller.scrollTop = options.targetRatio * Math.max(0, scroller.scrollHeight - scroller.clientHeight);
            } else {
              scroller.scrollTop = 0;
            }
          } else if (options.targetRatio && options.targetRatio > 0) {
            scroller.scrollTop = options.targetRatio * Math.max(0, scroller.scrollHeight - scroller.clientHeight);
          } else {
            scroller.scrollTop = 0;
          }
          updateReaderStatusStrip();
          syncBookmarkToggleVisualState();
          scheduleReadingProgressSave();
        });
      }
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderChapterContent(chData) {
    const bookTitle = state.reader.book ? state.reader.book.display_title || state.reader.book.title : "";
    const paragraphsHtml = (chData.paragraphs || [])
      .map((p, idx) => `<p data-p-idx="${idx}">${escapeHtml(p)}</p>`)
      .join("");

    $("scroll-book-title").textContent = bookTitle;
    $("scroll-chapter-title").textContent = chData.title;
    $("scroll-paragraphs").innerHTML = paragraphsHtml || '<p class="muted-text">（本章无正文内容）</p>';
    $("btn-scroll-prev-chapter").disabled = chData.index <= 0;
    $("btn-scroll-next-chapter").disabled = chData.index >= chData.chapter_count - 1;

    $("paged-top-caption").textContent = `${bookTitle} · ${chData.title}`;
    $("paged-columns").innerHTML =
      `<h2 class="paged-chapter-title">${escapeHtml(chData.title)}</h2>` +
      (paragraphsHtml || '<p class="muted-text">（本章无正文内容）</p>');

    $("callout-book-title").textContent = bookTitle;
    $("callout-chapter-title").textContent = chData.title;
    $("strip-chapter-name").textContent = chData.title;
  }

  function recalculatePagination(targetRatio = 0, jumpToLast = false) {
    const viewport = $("paged-viewport");
    const cols = $("paged-columns");
    if (!viewport || !cols) return;

    const pageW = Math.max(200, viewport.clientWidth);
    const pageH = Math.max(200, viewport.clientHeight);
    const gap = 32;

    cols.style.width = `${pageW}px`;
    cols.style.height = `${pageH}px`;
    cols.style.columnWidth = `${pageW}px`;
    cols.style.columnGap = `${gap}px`;

    const totalScrollW = cols.scrollWidth;
    const step = pageW + gap;
    const totalPages = Math.max(1, Math.round((totalScrollW + gap) / step));

    state.reader.pageStepPx = step;
    state.reader.totalPages = totalPages;

    if (jumpToLast) {
      state.reader.pageIndex = totalPages - 1;
    } else {
      state.reader.pageIndex = Math.max(
        0,
        Math.min(totalPages - 1, Math.round(targetRatio * Math.max(0, totalPages - 1)))
      );
    }

    applyPagedTransform();
  }

  function applyPagedTransform() {
    const cols = $("paged-columns");
    const offset = state.reader.pageIndex * state.reader.pageStepPx;
    cols.style.transform = `translate3d(-${offset}px, 0, 0)`;
    updateReaderStatusStrip();
    syncBookmarkToggleVisualState();
  }

  function turnPage(delta) {
    if (!state.reader.active || !state.reader.chapterData) return;
    const nextIdx = state.reader.pageIndex + delta;
    if (nextIdx >= 0 && nextIdx < state.reader.totalPages) {
      state.reader.pageIndex = nextIdx;
      applyPagedTransform();
      scheduleReadingProgressSave();
      return;
    }
    if (delta > 0) {
      if (state.reader.chapterIndex < state.reader.chapters.length - 1) {
        loadReaderChapter(state.reader.chapterIndex + 1, { targetRatio: 0 });
      } else {
        showToast("已读至最后一章末页");
      }
    } else if (delta < 0) {
      if (state.reader.chapterIndex > 0) {
        loadReaderChapter(state.reader.chapterIndex - 1, { goLastPage: true });
      } else {
        showToast("已是第一章首页");
      }
    }
  }

  function getCurrentPositionRatio() {
    if (state.prefs.pageMode === "paginated") {
      if (state.reader.totalPages <= 1) return 0;
      return state.reader.pageIndex / (state.reader.totalPages - 1);
    }
    const scroller = $("reader-scroll-container");
    const maxScroll = scroller.scrollHeight - scroller.clientHeight;
    if (maxScroll <= 0) return 0;
    return Math.max(0, Math.min(1, scroller.scrollTop / maxScroll));
  }

  function getVisibleScrollParagraphRange() {
    const scroller = $("reader-scroll-container");
    const scrollerRect = scroller.getBoundingClientRect();
    const topEdge = scrollerRect.top + 28;
    const bottomEdge = scrollerRect.bottom - 36;
    const pNodes = scroller.querySelectorAll("[data-p-idx]");
    let firstIdx = null;
    let lastIdx = null;

    for (const node of pNodes) {
      const rect = node.getBoundingClientRect();
      if (rect.bottom >= topEdge && rect.top <= bottomEdge) {
        const idx = Number(node.dataset.pIdx) || 0;
        if (firstIdx === null) firstIdx = idx;
        lastIdx = idx;
      }
    }
    return {
      firstIdx: firstIdx ?? 0,
      lastIdx: lastIdx ?? (firstIdx ?? 0),
    };
  }

  function getCurrentParagraphAndExcerpt() {
    const chData = state.reader.chapterData;
    if (!chData || !chData.paragraphs || !chData.paragraphs.length) {
      return { paragraphIndex: 0, excerpt: "" };
    }

    if (state.prefs.pageMode === "scroll") {
      const { firstIdx } = getVisibleScrollParagraphRange();
      return {
        paragraphIndex: firstIdx,
        excerpt: (chData.paragraphs[firstIdx] || "").slice(0, 88),
      };
    }

    const ratio = getCurrentPositionRatio();
    const estIdx = Math.min(
      chData.paragraphs.length - 1,
      Math.max(0, Math.floor(ratio * chData.paragraphs.length))
    );
    return {
      paragraphIndex: estIdx,
      excerpt: (chData.paragraphs[estIdx] || "").slice(0, 88),
    };
  }

  // --- Same-Page / Current-Position Bookmark Detection & Toggle (Add <-> Delete) ---
  function findBookmarkAtCurrentPosition() {
    const list = state.reader.bookmarks || [];
    if (!list.length || !state.reader.active) return null;

    const chapIdx = state.reader.chapterIndex;
    const inChapter = list.filter((bm) => bm.chapter_index === chapIdx);
    if (!inChapter.length) return null;

    if (state.prefs.pageMode === "paginated") {
      const totalP = Math.max(1, state.reader.totalPages);
      if (totalP === 1) {
        return inChapter[0];
      }
      const currPage = state.reader.pageIndex;
      return (
        inChapter.find((bm) => {
          const mappedPage = Math.round((bm.position_ratio || 0) * (totalP - 1));
          return mappedPage === currPage;
        }) || null
      );
    }

    const scroller = $("reader-scroll-container");
    const maxScroll = scroller.scrollHeight - scroller.clientHeight;
    if (maxScroll <= 24) {
      return inChapter[0];
    }

    const currRatio = getCurrentPositionRatio();
    const { firstIdx } = getVisibleScrollParagraphRange();
    return (
      inChapter.find((bm) => {
        if (Math.abs((bm.position_ratio || 0) - currRatio) <= 0.045) return true;
        if (Math.abs((bm.paragraph_index || 0) - firstIdx) <= 1) return true;
        return false;
      }) || null
    );
  }

  function syncBookmarkToggleVisualState() {
    if (!state.reader.active) return;
    const matched = findBookmarkAtCurrentPosition();
    const topBtn = $("btn-callout-quick-bookmark");
    const panelActionBtn = $("btn-panel-bookmark-action");
    const stripFlag = $("strip-bookmark-flag");

    if (matched) {
      topBtn.textContent = "删书签";
      topBtn.classList.add("bookmark-exists");
      topBtn.title = "当前页已有书签，再次点击即删除";
      stripFlag.classList.remove("hidden");

      if (panelActionBtn) {
        const hasTypedNote = $("input-bookmark-note").value.trim().length > 0;
        panelActionBtn.textContent = hasTypedNote ? "更新备注" : "删除当前页书签";
      }
    } else {
      topBtn.textContent = "+ 书签";
      topBtn.classList.remove("bookmark-exists");
      topBtn.title = "在当前页添加书签";
      stripFlag.classList.add("hidden");

      if (panelActionBtn) {
        panelActionBtn.textContent = "+ 添加书签";
      }
    }
  }

  async function toggleCurrentPositionBookmark(optionalNote = null) {
    if (!state.reader.active || !state.reader.book || !state.reader.chapterData) return;

    const existing = findBookmarkAtCurrentPosition();
    if (existing) {
      if (optionalNote !== null && optionalNote.trim().length > 0 && optionalNote.trim() !== (existing.note || "")) {
        try {
          await apiRequest(`/api/books/${state.reader.book.id}/bookmarks/${existing.id}`, {
            method: "PATCH",
            body: { note: optionalNote.trim() },
          });
          await reloadReaderBookmarks();
          showToast("已更新当前页书签备注");
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      try {
        await apiRequest(`/api/books/${state.reader.book.id}/bookmarks/${existing.id}`, {
          method: "DELETE",
        });
        await reloadReaderBookmarks();
        showToast("已删除当前页书签");
      } catch (err) {
        showToast(err.message);
      }
      return;
    }

    const { paragraphIndex, excerpt } = getCurrentParagraphAndExcerpt();
    const ratio = getCurrentPositionRatio();
    try {
      await apiRequest(`/api/books/${state.reader.book.id}/bookmarks`, {
        method: "POST",
        body: {
          chapter_index: state.reader.chapterIndex,
          chapter_title: state.reader.chapterData.raw_title || state.reader.chapterData.title || "",
          paragraph_index: paragraphIndex,
          position_ratio: ratio,
          excerpt,
          note: (optionalNote || "").trim(),
        },
      });
      await reloadReaderBookmarks();
      showToast("已添加当前页书签");
    } catch (err) {
      showToast(err.message);
    }
  }

  function computeOverallPercent() {
    const totalCh = Math.max(1, state.reader.chapters.length);
    const ratio = getCurrentPositionRatio();
    const pct = ((state.reader.chapterIndex + ratio) / totalCh) * 100;
    return Math.max(0, Math.min(100, Number(pct.toFixed(1))));
  }

  function updateReaderStatusStrip() {
    const overall = computeOverallPercent();
    if (state.prefs.pageMode === "paginated") {
      $("strip-progress-info").textContent = `${state.reader.pageIndex + 1}/${state.reader.totalPages} 页 · ${overall}%`;
    } else {
      const intra = Math.round(getCurrentPositionRatio() * 100);
      $("strip-progress-info").textContent = `本章 ${intra}% · 总 ${overall}%`;
    }
    updateCalloutProgressDock();
  }

  function updateCalloutProgressDock() {
    const totalCh = Math.max(1, state.reader.chapters.length);
    const slider = $("slider-chapter-progress");
    slider.max = String(Math.max(0, totalCh - 1));
    slider.value = String(state.reader.chapterIndex);
    $("dock-progress-label").textContent = `第 ${state.reader.chapterIndex + 1} / ${totalCh} 章 · 总进度 ${computeOverallPercent()}%`;
    $("btn-dock-prev-chapter").disabled = state.reader.chapterIndex <= 0;
    $("btn-dock-next-chapter").disabled = state.reader.chapterIndex >= totalCh - 1;
  }

  function scheduleReadingProgressSave() {
    if (state.reader.progressTimer) {
      clearTimeout(state.reader.progressTimer);
    }
    state.reader.progressTimer = setTimeout(() => {
      flushReadingProgressNow();
    }, 850);
  }

  async function flushReadingProgressNow() {
    if (state.reader.progressTimer) {
      clearTimeout(state.reader.progressTimer);
      state.reader.progressTimer = null;
    }
    if (!state.reader.active || !state.reader.book || !state.reader.chapterData) return;

    const { paragraphIndex } = getCurrentParagraphAndExcerpt();
    const payload = {
      chapter_index: state.reader.chapterIndex,
      chapter_title: state.reader.chapterData.raw_title || state.reader.chapterData.title || "",
      position_ratio: getCurrentPositionRatio(),
      paragraph_index: paragraphIndex,
      overall_percent: computeOverallPercent(),
    };

    try {
      const res = await apiRequest(`/api/books/${state.reader.book.id}/progress`, {
        method: "PUT",
        body: payload,
      });
      if (state.reader.book) {
        state.reader.book.progress = res.progress;
        if (state.reader.book.reading_status === "unread") {
          state.reader.book.reading_status = "reading";
          renderReaderBookControls();
        }
      }
    } catch (_err) {
      // Silent background sync
    }
  }

  // --- Center-Tap Callout Menu & Bottom Drawer Management ---
  function toggleReaderCalloutMenu() {
    if (state.reader.menuOpen) {
      closeReaderCalloutMenu();
    } else {
      openReaderCalloutMenu();
    }
  }

  function openReaderCalloutMenu(defaultPanel = null) {
    state.reader.menuOpen = true;
    $("reader-menu-overlay").classList.remove("hidden");
    renderReaderBookControls();
    updateCalloutProgressDock();
    syncBookmarkToggleVisualState();
    switchCalloutSubpanel(defaultPanel);
  }

  function closeReaderCalloutMenu() {
    state.reader.menuOpen = false;
    state.reader.activePanel = null;
    $("reader-menu-overlay").classList.add("hidden");
    $("callout-subpanel").classList.add("hidden");
    document.querySelectorAll(".callout-tab-btn[data-panel]").forEach((b) => b.classList.remove("active"));
  }

  function switchCalloutSubpanel(panelName) {
    if (!panelName || state.reader.activePanel === panelName) {
      state.reader.activePanel = null;
      $("callout-subpanel").classList.add("hidden");
      document.querySelectorAll(".callout-tab-btn[data-panel]").forEach((b) => b.classList.remove("active"));
      return;
    }

    state.reader.activePanel = panelName;
    $("callout-subpanel").classList.remove("hidden");
    ["toc", "settings", "tags", "bookmarks"].forEach((p) => {
      $(`panel-${p}`).classList.toggle("hidden", p !== panelName);
    });
    document.querySelectorAll(".callout-tab-btn[data-panel]").forEach((b) => {
      b.classList.toggle("active", b.dataset.panel === panelName);
    });

    if (panelName === "toc") {
      renderTocList();
      requestAnimationFrame(() => {
        const activeEl = $("toc-list").querySelector(".toc-item.active");
        if (activeEl) activeEl.scrollIntoView({ block: "center" });
      });
    } else if (panelName === "tags") {
      renderReaderBookControls();
    } else if (panelName === "bookmarks") {
      renderBookmarksList();
      syncBookmarkToggleVisualState();
    }
  }

  function renderTocList() {
    const chapters = state.reader.chapters || [];
    $("toc-total-count").textContent = String(chapters.length);

    const kw = state.reader.tocFilter.trim().toLowerCase();
    let list = chapters.filter((c) => !kw || c.title.toLowerCase().includes(kw));
    if (state.reader.tocReversed) {
      list = [...list].reverse();
    }

    $("toc-list").innerHTML = list
      .map(
        (c) => `
        <button type="button" class="toc-item ${c.index === state.reader.chapterIndex ? "active" : ""}" data-jump-chapter="${c.index}">
          <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(c.title)}</span>
          <small style="opacity:0.65">#${c.index + 1}</small>
        </button>`
      )
      .join("");
  }

  function renderReaderBookControls() {
    const book = state.reader.book;
    if (!book) return;

    const orgText = book.organized ? "✓ 已整理" : "待整理";
    ["btn-callout-organized", "btn-panel-organized"].forEach((id) => {
      const btn = $(id);
      if (!btn) return;
      btn.textContent = orgText;
      btn.classList.toggle("is-organized", Boolean(book.organized));
    });

    const favBtn = $("btn-panel-favorite");
    favBtn.textContent = book.is_favorite ? "★ 已收藏" : "☆ 收藏";
    favBtn.classList.toggle("active", Boolean(book.is_favorite));

    document.querySelectorAll("[data-rstatus]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.rstatus === book.reading_status);
    });

    $("reader-rating-stars").innerHTML = [1, 2, 3, 4, 5]
      .map(
        (n) =>
          `<button type="button" class="star-btn ${n <= (book.rating || 0) ? "lit" : ""}" data-reader-rate="${n}" title="${n}星">★</button>`
      )
      .join("");

    const currentTags = book.tags || [];
    const currentIds = new Set(currentTags.map((t) => t.id));
    $("reader-current-tags").innerHTML = currentTags.length
      ? currentTags
          .map(
            (t) =>
              `<button type="button" class="tag-chip state-include" data-detach-reader-tag="${t.id}" title="点击移除标签">
                ${formatTagChipHtml(t)} <span>×</span>
              </button>`
          )
          .join("")
      : '<span class="c-label">暂无关联标签</span>';

    const sortedTags = [...state.tags].sort((a, b) => {
      const luA = a.last_used_at || "";
      const luB = b.last_used_at || "";
      if (luA !== luB) return luB.localeCompare(luA);
      return (b.use_count || 0) - (a.use_count || 0);
    });

    $("reader-recent-tags").innerHTML = sortedTags.length
      ? sortedTags
          .slice(0, 20)
          .map((t) => {
            const attached = currentIds.has(t.id);
            return `<button type="button" class="tag-chip ${attached ? "state-include" : ""}" data-toggle-reader-tag="${t.id}">
              ${formatTagChipHtml(t, attached ? "✓ " : "+ ")}
            </button>`;
          })
          .join("")
      : '<span class="c-label">暂无历史标签</span>';

    $("tab-bookmark-count").textContent = state.reader.bookmarks.length
      ? `(${state.reader.bookmarks.length})`
      : "";
  }

  function renderBookmarksList() {
    const list = state.reader.bookmarks || [];
    $("tab-bookmark-count").textContent = list.length ? `(${list.length})` : "";
    const wrap = $("bookmarks-list");
    const activeBm = findBookmarkAtCurrentPosition();

    if (!list.length) {
      wrap.innerHTML = '<span class="c-label">当前书目暂无书签。点击上方「+ 书签」即可记录当前页，在同一页再次点击即可删除。</span>';
      return;
    }

    wrap.innerHTML = list
      .map((bm) => {
        const chTitle = bm.display_chapter_title || bm.chapter_title || `第 ${bm.chapter_index + 1} 章`;
        const excerpt = bm.display_excerpt || bm.excerpt || "";
        const isHere = activeBm && activeBm.id === bm.id;
        return `
        <div class="bookmark-card ${isHere ? "bm-current-page" : ""}">
          <div class="bookmark-card-top">
            <button type="button" class="bookmark-jump-btn" data-jump-bookmark="${bm.id}">
              ${isHere ? "● 当前页 · " : ""}${escapeHtml(chTitle)} (${Math.round((bm.position_ratio || 0) * 100)}%)
            </button>
            <div style="display:flex;gap:5px;">
              <button type="button" class="callout-chip-btn" data-edit-bookmark="${bm.id}">备注</button>
              <button type="button" class="callout-chip-btn bookmark-exists" data-del-bookmark="${bm.id}">删除</button>
            </div>
          </div>
          ${bm.note ? `<div class="bookmark-note">备注：${escapeHtml(bm.note)}</div>` : ""}
          ${excerpt ? `<div class="bookmark-excerpt">“${escapeHtml(excerpt)}”</div>` : ""}
        </div>`;
      })
      .join("");
  }

  async function reloadReaderBookmarks() {
    if (!state.reader.book) return;
    const params = new URLSearchParams({
      simplified: String(isSimplifiedActive()),
      mode: activeOpenccMode(),
    });
    const data = await apiRequest(`/api/books/${state.reader.book.id}/bookmarks?${params.toString()}`);
    state.reader.bookmarks = data.items || [];
    state.reader.book.bookmark_count = state.reader.bookmarks.length;
    renderBookmarksList();
    syncBookmarkToggleVisualState();
  }

  async function switchSimplifiedProfile(newProfile) {
    state.prefs.openccProfile = newProfile;
    if (newProfile !== "raw") {
      state.prefs.lastSimplifiedMode = newProfile;
    }
    savePrefs();
    applyVisualPrefs();

    if (state.reader.active && state.reader.book) {
      const currentRatio = getCurrentPositionRatio();
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const tocData = await apiRequest(`/api/books/${state.reader.book.id}/toc?${params.toString()}`);
      state.reader.book = tocData.book;
      state.reader.chapters = tocData.chapters || [];
      state.reader.bookmarks = tocData.bookmarks || [];
      renderTocList();
      renderBookmarksList();
      await loadReaderChapter(state.reader.chapterIndex, { targetRatio: currentRatio });
      loadTags();
    } else {
      await Promise.all([loadTags(), loadBooks()]);
    }
  }

  // =========================================================
  // Event Listeners Binding
  // =========================================================
  function bindEvents() {
    window.addEventListener("popstate", () => {
      if (state.reader.active) {
        flushReadingProgressNow();
        state.reader.active = false;
        closeReaderCalloutMenu();
        $("reader-view").classList.add("hidden");
        $("bookshelf-view").classList.remove("hidden");
        applyVisualPrefs();
        refreshAllBookshelfData();
      }
    });

    const toggleSimplifiedQuick = () => {
      const next = isSimplifiedActive() ? "raw" : state.prefs.lastSimplifiedMode || "tw2sp";
      switchSimplifiedProfile(next);
      showToast(next === "raw" ? "已切换为「原文」显示" : "已开启「离线繁体转简体」");
    };
    $("btn-global-simplified").addEventListener("click", toggleSimplifiedQuick);
    $("btn-callout-simplified").addEventListener("click", toggleSimplifiedQuick);

    $("btn-view-mode").addEventListener("click", () => {
      state.prefs.bookshelfView = state.prefs.bookshelfView === "grid" ? "list" : "grid";
      savePrefs();
      applyVisualPrefs();
    });

    $("btn-scan-library").addEventListener("click", () => triggerLibraryScan(false));
    $("btn-force-scan").addEventListener("click", () => triggerLibraryScan(true));
    $("btn-dismiss-scan-banner").addEventListener("click", () => {
      $("scan-banner").classList.add("hidden");
    });

    // Search input
    let searchTimer = null;
    $("search-input").addEventListener("input", (e) => {
      const val = e.target.value;
      $("btn-clear-search").classList.toggle("hidden", !val);
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.filters.q = val;
        state.page = 1;
        loadBooks();
      }, 220);
    });

    $("btn-clear-search").addEventListener("click", () => {
      $("search-input").value = "";
      $("btn-clear-search").classList.add("hidden");
      state.filters.q = "";
      state.page = 1;
      loadBooks();
    });

    $("sort-select").addEventListener("change", (e) => {
      state.filters.sort = e.target.value;
      state.page = 1;
      loadBooks();
    });

    $("filter-organized-group").addEventListener("click", (e) => {
      const pill = e.target.closest("[data-organized]");
      if (!pill) return;
      state.filters.organized = pill.dataset.organized;
      document.querySelectorAll("#filter-organized-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el === pill);
      });
      state.page = 1;
      loadBooks();
    });

    $("filter-status-group").addEventListener("click", (e) => {
      const pill = e.target.closest("[data-status]");
      if (!pill) return;
      state.filters.readingStatus = pill.dataset.status;
      document.querySelectorAll("#filter-status-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el === pill);
      });
      state.page = 1;
      loadBooks();
    });

    $("filter-ext-group").addEventListener("click", (e) => {
      const pill = e.target.closest("[data-ext]");
      if (!pill) return;
      state.filters.ext = pill.dataset.ext;
      document.querySelectorAll("#filter-ext-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el === pill);
      });
      state.page = 1;
      loadBooks();
    });

    $("filter-favorite-btn").addEventListener("click", () => {
      state.filters.favorite = !state.filters.favorite;
      $("filter-favorite-btn").classList.toggle("active", state.filters.favorite);
      state.page = 1;
      loadBooks();
    });

    $("filter-untagged-btn").addEventListener("click", () => {
      state.filters.untagged = !state.filters.untagged;
      $("filter-untagged-btn").classList.toggle("active", state.filters.untagged);
      state.page = 1;
      loadBooks();
    });

    $("filter-rating-select").addEventListener("change", (e) => {
      state.filters.minRating = Number(e.target.value) || 0;
      state.page = 1;
      loadBooks();
    });

    $("tag-filter-list").addEventListener("click", (e) => {
      const chip = e.target.closest("[data-filter-tag-id]");
      if (!chip) return;
      const tid = Number(chip.dataset.filterTagId);
      if (state.filters.includeTags.has(tid)) {
        state.filters.includeTags.delete(tid);
        state.filters.excludeTags.add(tid);
      } else if (state.filters.excludeTags.has(tid)) {
        state.filters.excludeTags.delete(tid);
      } else {
        state.filters.includeTags.add(tid);
      }
      renderTagFilterBar();
      state.page = 1;
      loadBooks();
    });

    $("btn-reset-filters").addEventListener("click", () => {
      state.filters.q = "";
      state.filters.organized = "all";
      state.filters.readingStatus = "all";
      state.filters.ext = "all";
      state.filters.favorite = false;
      state.filters.untagged = false;
      state.filters.minRating = 0;
      state.filters.includeTags.clear();
      state.filters.excludeTags.clear();

      $("search-input").value = "";
      $("btn-clear-search").classList.add("hidden");
      $("filter-rating-select").value = "0";
      $("filter-favorite-btn").classList.remove("active");
      $("filter-untagged-btn").classList.remove("active");
      document.querySelectorAll("#filter-organized-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el.dataset.organized === "all");
      });
      document.querySelectorAll("#filter-status-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el.dataset.status === "all");
      });
      document.querySelectorAll("#filter-ext-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el.dataset.ext === "all");
      });
      renderTagFilterBar();
      state.page = 1;
      loadBooks();
    });

    // Bookshelf delegated actions
    $("books-container").addEventListener("click", (e) => {
      const openBtn = e.target.closest("[data-open-book]");
      if (openBtn) {
        openBookInReader(Number(openBtn.dataset.openBook));
        return;
      }

      const orgBtn = e.target.closest("[data-toggle-organized]");
      if (orgBtn) {
        toggleBookOrganized(Number(orgBtn.dataset.toggleOrganized));
        return;
      }

      const favBtn = e.target.closest("[data-toggle-fav]");
      if (favBtn) {
        toggleBookFavorite(Number(favBtn.dataset.toggleFav));
        return;
      }

      const editBtn = e.target.closest("[data-edit-book]");
      if (editBtn) {
        openEditBookModal(Number(editBtn.dataset.editBook));
        return;
      }

      const exclBtn = e.target.closest("[data-quick-exclude]");
      if (exclBtn) {
        openQuickExcludeModal(Number(exclBtn.dataset.quickExclude));
        return;
      }

      const tagPill = e.target.closest("[data-quick-filter-tag]");
      if (tagPill) {
        const tid = Number(tagPill.dataset.quickFilterTag);
        state.filters.excludeTags.delete(tid);
        state.filters.includeTags.add(tid);
        renderTagFilterBar();
        state.page = 1;
        loadBooks();
      }
    });

    $("books-container").addEventListener("change", (e) => {
      const statusSel = e.target.closest("[data-change-status]");
      if (statusSel) {
        statusSel.setAttribute("data-status-tone", statusSel.value);
        changeBookStatus(Number(statusSel.dataset.changeStatus), statusSel.value);
        return;
      }

      const cb = e.target.closest("[data-select-book]");
      if (cb) {
        const bid = Number(cb.dataset.selectBook);
        if (cb.checked) state.selectedBookIds.add(bid);
        else state.selectedBookIds.delete(bid);
        $("batch-selected-count").textContent = String(state.selectedBookIds.size);
      }
    });

    // Pagination
    $("btn-page-prev").addEventListener("click", () => {
      if (state.page > 1) {
        state.page -= 1;
        loadBooks();
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    });

    $("btn-page-next").addEventListener("click", () => {
      const totalPages = Math.ceil(state.totalBooks / state.pageSize);
      if (state.page < totalPages) {
        state.page += 1;
        loadBooks();
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    });

    // Batch mode
    $("btn-toggle-batch").addEventListener("click", () => {
      state.batchMode = !state.batchMode;
      state.selectedBookIds.clear();
      $("batch-toolbar").classList.toggle("hidden", !state.batchMode);
      $("btn-toggle-batch").classList.toggle("btn-primary", state.batchMode);
      $("btn-toggle-batch").classList.toggle("btn-surface", !state.batchMode);
      renderBookshelf();
    });

    $("btn-batch-select-all").addEventListener("click", () => {
      state.books.forEach((b) => state.selectedBookIds.add(b.id));
      renderBookshelf();
    });

    $("btn-batch-clear").addEventListener("click", () => {
      state.selectedBookIds.clear();
      renderBookshelf();
    });

    async function runBatchPayload(payload, successMsg) {
      if (state.selectedBookIds.size === 0) {
        showToast("请先勾选书目");
        return;
      }
      try {
        await apiRequest("/api/books/batch", {
          method: "POST",
          body: {
            book_ids: Array.from(state.selectedBookIds),
            ...payload,
          },
        });
        showToast(successMsg);
        await refreshAllBookshelfData();
      } catch (err) {
        showToast(err.message);
      }
    }

    $("btn-batch-org-true").addEventListener("click", () =>
      runBatchPayload({ organized: true }, "已批量设为「已整理」")
    );
    $("btn-batch-org-false").addEventListener("click", () =>
      runBatchPayload({ organized: false }, "已批量设为「待整理」")
    );
    $("btn-batch-fav").addEventListener("click", () =>
      runBatchPayload({ is_favorite: true }, "已批量加入收藏")
    );
    $("batch-status-select").addEventListener("change", async (e) => {
      const val = e.target.value;
      if (!val) return;
      e.target.value = "";
      await runBatchPayload({ reading_status: val }, `已批量更新状态为「${STATUS_LABELS[val]}」`);
    });

    $("btn-batch-tags-modal").addEventListener("click", openBatchTagsModal);

    $("btn-batch-create-tag").addEventListener("click", async () => {
      const input = $("batch-new-tag-input");
      const name = input.value.trim();
      if (!name) return;
      try {
        const res = await apiRequest("/api/tags", { method: "POST", body: { name } });
        input.value = "";
        await loadTags();
        state.batchTagOps.set(res.tag.id, "add");
        renderBatchTagsPicker();
      } catch (err) {
        showToast(err.message);
      }
    });

    $("batch-tags-picker").addEventListener("click", (e) => {
      const chip = e.target.closest("[data-batch-op-tag]");
      if (!chip) return;
      const tid = Number(chip.dataset.batchOpTag);
      const curr = state.batchTagOps.get(tid);
      if (!curr) state.batchTagOps.set(tid, "add");
      else if (curr === "add") state.batchTagOps.set(tid, "remove");
      else state.batchTagOps.delete(tid);
      renderBatchTagsPicker();
    });

    $("btn-apply-batch-tags").addEventListener("click", async () => {
      const addIds = [];
      const removeIds = [];
      state.batchTagOps.forEach((op, tid) => {
        if (op === "add") addIds.push(tid);
        if (op === "remove") removeIds.push(tid);
      });
      const pendingTyped = $("batch-new-tag-input").value.trim();
      const addNames = pendingTyped ? [pendingTyped] : [];

      if (!addIds.length && !removeIds.length && !addNames.length) {
        closeModal("modal-batch-tags");
        return;
      }
      await runBatchPayload(
        { add_tag_ids: addIds, remove_tag_ids: removeIds, add_tag_names: addNames },
        "批量标签更新已完成"
      );
      closeModal("modal-batch-tags");
    });

    // Modal close buttons
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) backdrop.classList.add("hidden");
      });
    });

    // =========================================================
    // Exclusion Rules Modal & Quick Exclude Modal Listeners
    // =========================================================
    $("btn-open-exclusions").addEventListener("click", async () => {
      openModal("modal-exclusions");
      await loadExclusionsModalData();
    });

    document.querySelectorAll(".chip-exclude-tpl").forEach((chip) => {
      chip.addEventListener("click", () => {
        const input = $("input-exclude-pattern");
        input.value = chip.dataset.tpl || "";
        input.focus();
      });
    });

    $("form-create-exclusion").addEventListener("submit", async (e) => {
      e.preventDefault();
      const patInput = $("input-exclude-pattern");
      const noteInput = $("input-exclude-note");
      const pattern = patInput.value.trim();
      if (!pattern) return;

      try {
        const res = await apiRequest("/api/exclusions", {
          method: "POST",
          body: {
            pattern,
            rule_type: "auto",
            note: noteInput.value.trim(),
            apply_now: true,
          },
        });
        patInput.value = "";
        noteInput.value = "";
        applyStatsToDom(res.stats);
        await Promise.all([loadExclusionsModalData(), loadTags(), loadBooks()]);
        showToast(`排除规则「${res.rule.pattern}」已生效`);
      } catch (err) {
        showToast(err.message);
      }
    });

    $("exclusion-folders-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-pick-exclude-folder]");
      if (!btn || btn.disabled) return;
      const folderPath = btn.dataset.pickExcludeFolder;
      try {
        const res = await apiRequest("/api/exclusions", {
          method: "POST",
          body: {
            pattern: folderPath,
            rule_type: "folder",
            note: "子目录剪枝跳过",
            apply_now: true,
          },
        });
        applyStatsToDom(res.stats);
        await Promise.all([loadExclusionsModalData(), loadTags(), loadBooks()]);
        showToast(`已排除目录「${res.rule.pattern}」`);
      } catch (err) {
        showToast(err.message);
      }
    });

    $("exclusion-rules-list").addEventListener("click", async (e) => {
      const toggleBtn = e.target.closest("[data-toggle-exclude-rule]");
      if (toggleBtn) {
        const rid = Number(toggleBtn.dataset.toggleExcludeRule);
        const currEnabled = toggleBtn.dataset.ruleEnabled === "true";
        try {
          const res = await apiRequest(`/api/exclusions/${rid}`, {
            method: "PATCH",
            body: { enabled: !currEnabled, apply_now: true },
          });
          applyStatsToDom(res.stats);
          await Promise.all([loadExclusionsModalData(), loadTags(), loadBooks()]);
          showToast(!currEnabled ? "规则已启用" : "规则已停用");
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      const delBtn = e.target.closest("[data-delete-exclude-rule]");
      if (delBtn) {
        const rid = Number(delBtn.dataset.deleteExcludeRule);
        try {
          const res = await apiRequest(`/api/exclusions/${rid}`, { method: "DELETE" });
          applyStatsToDom(res.stats);
          await Promise.all([loadExclusionsModalData(), loadTags(), loadBooks()]);
          showToast("排除规则已删除");
        } catch (err) {
          showToast(err.message);
        }
      }
    });

    $("btn-apply-exclusions-hide").addEventListener("click", async () => {
      try {
        const res = await apiRequest("/api/exclusions/apply?purge=false", { method: "POST" });
        applyStatsToDom(res.stats);
        await Promise.all([loadExclusionsModalData(), loadTags(), loadBooks()]);
        showToast(`已同步隐藏状态（新隐藏 ${res.applied.newly_hidden} 册，恢复 ${res.applied.restored} 册）`);
      } catch (err) {
        showToast(err.message);
      }
    });

    $("btn-apply-exclusions-purge").addEventListener("click", async () => {
      if (
        !window.confirm(
          "确定从 SQLite 索引库与解析缓存中清理所有已命中排除规则的记录吗？（磁盘原始小说文件绝不会被修改或删除）"
        )
      ) {
        return;
      }
      try {
        const res = await apiRequest("/api/exclusions/apply?purge=true", { method: "POST" });
        applyStatsToDom(res.stats);
        await Promise.all([loadExclusionsModalData(), loadTags(), loadBooks()]);
        showToast(`已从索引库清理 ${res.applied.purged} 条命中记录（磁盘源文件完好无损）`);
      } catch (err) {
        showToast(err.message);
      }
    });

    // Quick Exclude Modal buttons & Edit Modal bridge
    $("btn-qe-file").addEventListener("click", () => submitQuickExclude("file"));
    $("btn-qe-folder").addEventListener("click", () => submitQuickExclude("folder"));
    $("btn-edit-open-exclude").addEventListener("click", () => {
      const bid = Number($("edit-book-id").value);
      if (bid) openQuickExcludeModal(bid);
    });

    // Tag Manager Modal
    $("btn-open-tag-manager").addEventListener("click", () => {
      renderTagManagerModal();
      openModal("modal-tag-manager");
    });

    document.querySelectorAll(".chip-prefix").forEach((chip) => {
      chip.addEventListener("click", () => {
        const input = $("input-new-tag-name");
        const prefix = chip.dataset.prefix;
        if (!input.value.includes(":")) {
          input.value = prefix + input.value;
        }
        input.focus();
      });
    });

    $("form-create-tag").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = $("input-new-tag-name");
      const name = input.value.trim();
      if (!name) return;
      const existedBefore = state.tags.some((t) => normalizeTagKeyClient(t.name) === normalizeTagKeyClient(name));
      try {
        const res = await apiRequest("/api/tags", { method: "POST", body: { name } });
        input.value = "";
        await Promise.all([loadTags(), loadStats()]);
        renderTagManagerModal();
        showToast(existedBefore ? `已归一化匹配现有标签「${res.tag.name}」` : `标签「${res.tag.name}」已创建`);
      } catch (err) {
        showToast(err.message);
      }
    });

    $("tag-manager-list").addEventListener("click", async (e) => {
      const renameBtn = e.target.closest("[data-rename-tag]");
      if (renameBtn) {
        const tid = Number(renameBtn.dataset.renameTag);
        const oldName = renameBtn.dataset.tagName || "";
        const nextName = window.prompt("修改标签名称（若与现有标签仅大小写不同将自动合并关联）：", oldName);
        if (!nextName || !nextName.trim() || nextName.trim() === oldName) return;
        try {
          const res = await apiRequest(`/api/tags/${tid}`, {
            method: "PATCH",
            body: { name: nextName.trim() },
          });
          await refreshAllBookshelfData();
          renderTagManagerModal();
          showToast(`已更新为「${res.tag.name}」`);
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      const delBtn = e.target.closest("[data-delete-tag]");
      if (delBtn) {
        const tid = Number(delBtn.dataset.deleteTag);
        if (!window.confirm("确定删除该标签吗？（不会影响原始小说文件）")) return;
        try {
          await apiRequest(`/api/tags/${tid}`, { method: "DELETE" });
          state.filters.includeTags.delete(tid);
          state.filters.excludeTags.delete(tid);
          await refreshAllBookshelfData();
          renderTagManagerModal();
          showToast("标签已删除");
        } catch (err) {
          showToast(err.message);
        }
      }
    });

    // Edit Book Modal
    $("edit-book-tags-picker").addEventListener("click", (e) => {
      const chip = e.target.closest("[data-edit-pick-tag]");
      if (!chip) return;
      const tid = Number(chip.dataset.editPickTag);
      if (state.editModalSelectedTags.has(tid)) state.editModalSelectedTags.delete(tid);
      else state.editModalSelectedTags.add(tid);
      renderEditBookTagsPicker();
    });

    $("btn-edit-book-add-tag").addEventListener("click", async () => {
      const input = $("edit-book-quick-tag");
      const name = input.value.trim();
      if (!name) return;
      try {
        const res = await apiRequest("/api/tags", { method: "POST", body: { name } });
        input.value = "";
        await loadTags();
        state.editModalSelectedTags.add(res.tag.id);
        renderEditBookTagsPicker();
      } catch (err) {
        showToast(err.message);
      }
    });

    $("form-edit-book").addEventListener("submit", async (e) => {
      e.preventDefault();
      const bookId = Number($("edit-book-id").value);
      if (!bookId) return;
      try {
        await apiRequest(`/api/books/${bookId}`, {
          method: "PATCH",
          body: {
            title: $("edit-book-title").value.trim(),
            author: $("edit-book-author").value.trim(),
            reading_status: $("edit-book-status").value,
            rating: Number($("edit-book-rating").value) || 0,
            organized: $("edit-book-organized").checked,
            is_favorite: $("edit-book-favorite").checked,
            tag_ids: Array.from(state.editModalSelectedTags),
          },
        });
        closeModal("modal-edit-book");
        await refreshAllBookshelfData();
        showToast("书目信息已保存");
      } catch (err) {
        showToast(err.message);
      }
    });

    // =========================================================
    // Reader Interactions: In-App Back, Reliable Center-Tap, Bottom Drawer & Bookmark Toggle
    // =========================================================
    $("btn-reader-back").addEventListener("click", closeReaderToBookshelf);
    $("btn-footer-back-shelf").addEventListener("click", closeReaderToBookshelf);
    $("callout-dismiss-zone").addEventListener("click", closeReaderCalloutMenu);

    let lastScrollTime = 0;
    let scrollTouchOrigin = null;
    let scrollTouchMoved = false;

    const scrollerEl = $("reader-scroll-container");
    scrollerEl.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches && e.touches.length === 1) {
          scrollTouchOrigin = { x: e.touches[0].clientX, y: e.touches[0].clientY };
          scrollTouchMoved = false;
        }
      },
      { passive: true }
    );

    scrollerEl.addEventListener(
      "touchmove",
      (e) => {
        if (!scrollTouchOrigin || !e.touches || !e.touches.length) return;
        const dx = Math.abs(e.touches[0].clientX - scrollTouchOrigin.x);
        const dy = Math.abs(e.touches[0].clientY - scrollTouchOrigin.y);
        if (dx > 14 || dy > 14) {
          scrollTouchMoved = true;
        }
      },
      { passive: true }
    );

    scrollerEl.addEventListener(
      "scroll",
      () => {
        lastScrollTime = Date.now();
        if (!state.reader.active || state.prefs.pageMode !== "scroll") return;
        updateReaderStatusStrip();
        syncBookmarkToggleVisualState();
        scheduleReadingProgressSave();
      },
      { passive: true }
    );

    scrollerEl.addEventListener("click", (e) => {
      if (!state.reader.active || state.prefs.pageMode !== "scroll") return;
      if (e.target.closest("button, a, input, select, label")) return;
      if (scrollTouchMoved || Date.now() - lastScrollTime < 140) {
        scrollTouchMoved = false;
        return;
      }
      const sel = window.getSelection();
      if (sel && sel.toString().trim().length > 0) return;

      const rx = e.clientX / Math.max(1, window.innerWidth);
      const ry = e.clientY / Math.max(1, window.innerHeight);
      if (rx >= 0.08 && rx <= 0.92 && ry >= 0.08 && ry <= 0.92) {
        toggleReaderCalloutMenu();
      }
    });

    // Paginated Mode
    let pagedTouchOrigin = null;
    let lastPagedSwipeTime = 0;
    const pagedEl = $("reader-paged-container");

    pagedEl.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches && e.touches.length === 1) {
          pagedTouchOrigin = { x: e.touches[0].clientX, y: e.touches[0].clientY };
        }
      },
      { passive: true }
    );

    pagedEl.addEventListener(
      "touchend",
      (e) => {
        if (!pagedTouchOrigin || !e.changedTouches || !e.changedTouches.length) return;
        const dx = e.changedTouches[0].clientX - pagedTouchOrigin.x;
        const dy = e.changedTouches[0].clientY - pagedTouchOrigin.y;
        pagedTouchOrigin = null;

        if (Math.abs(dx) > 38 && Math.abs(dx) > Math.abs(dy) * 1.25) {
          lastPagedSwipeTime = Date.now();
          if (dx < 0) turnPage(1);
          else turnPage(-1);
        }
      },
      { passive: true }
    );

    pagedEl.addEventListener("click", (e) => {
      if (!state.reader.active || state.prefs.pageMode !== "paginated") return;
      if (Date.now() - lastPagedSwipeTime < 260) return;

      const ratioX = e.clientX / Math.max(1, window.innerWidth);
      if (ratioX < 0.3) {
        turnPage(-1);
      } else if (ratioX > 0.7) {
        turnPage(1);
      } else {
        toggleReaderCalloutMenu();
      }
    });

    window.addEventListener("keydown", (e) => {
      if (!state.reader.active) return;
      if (e.target && ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;

      if (e.key === "Escape") {
        if (state.reader.menuOpen) {
          closeReaderCalloutMenu();
          return;
        }
      }

      if (state.prefs.pageMode === "paginated" && !state.reader.menuOpen) {
        if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === " ") {
          e.preventDefault();
          turnPage(1);
        } else if (e.key === "ArrowLeft" || e.key === "PageUp") {
          e.preventDefault();
          turnPage(-1);
        }
      }
    });

    window.addEventListener("resize", () => {
      if (state.reader.active && state.prefs.pageMode === "paginated") {
        recalculatePagination(getCurrentPositionRatio());
      }
    });

    const goPrevChapter = () => {
      if (state.reader.chapterIndex > 0) {
        loadReaderChapter(state.reader.chapterIndex - 1, { targetRatio: 0 });
      }
    };
    const goNextChapter = () => {
      if (state.reader.chapterIndex < state.reader.chapters.length - 1) {
        loadReaderChapter(state.reader.chapterIndex + 1, { targetRatio: 0 });
      }
    };

    $("btn-scroll-prev-chapter").addEventListener("click", goPrevChapter);
    $("btn-scroll-next-chapter").addEventListener("click", goNextChapter);
    $("btn-dock-prev-chapter").addEventListener("click", goPrevChapter);
    $("btn-dock-next-chapter").addEventListener("click", goNextChapter);

    $("slider-chapter-progress").addEventListener("input", (e) => {
      const idx = Number(e.target.value) || 0;
      const totalCh = Math.max(1, state.reader.chapters.length);
      const ch = state.reader.chapters[idx];
      $("dock-progress-label").textContent = `${ch ? ch.title : `第 ${idx + 1} 章`} (${idx + 1}/${totalCh})`;
    });

    $("slider-chapter-progress").addEventListener("change", (e) => {
      const idx = Number(e.target.value) || 0;
      loadReaderChapter(idx, { targetRatio: 0 });
    });

    document.querySelectorAll(".callout-tab-btn[data-panel]").forEach((btn) => {
      btn.addEventListener("click", () => switchCalloutSubpanel(btn.dataset.panel));
    });

    $("toc-search-input").addEventListener("input", (e) => {
      state.reader.tocFilter = e.target.value;
      renderTocList();
    });

    $("btn-toc-reverse").addEventListener("click", () => {
      state.reader.tocReversed = !state.reader.tocReversed;
      $("btn-toc-reverse").textContent = state.reader.tocReversed ? "正序" : "倒序";
      renderTocList();
    });

    $("toc-list").addEventListener("click", (e) => {
      const item = e.target.closest("[data-jump-chapter]");
      if (!item) return;
      const idx = Number(item.dataset.jumpChapter);
      closeReaderCalloutMenu();
      loadReaderChapter(idx, { targetRatio: 0 });
    });

    const toggleReaderOrganized = () => {
      if (state.reader.book) toggleBookOrganized(state.reader.book.id);
    };
    $("btn-callout-organized").addEventListener("click", toggleReaderOrganized);
    $("btn-panel-organized").addEventListener("click", toggleReaderOrganized);

    $("btn-panel-favorite").addEventListener("click", () => {
      if (state.reader.book) toggleBookFavorite(state.reader.book.id);
    });

    $("reader-status-pills").addEventListener("click", (e) => {
      const pill = e.target.closest("[data-rstatus]");
      if (!pill || !state.reader.book) return;
      changeBookStatus(state.reader.book.id, pill.dataset.rstatus);
    });

    $("reader-rating-stars").addEventListener("click", async (e) => {
      const star = e.target.closest("[data-reader-rate]");
      if (!star || !state.reader.book) return;
      const clicked = Number(star.dataset.readerRate);
      const nextRating = state.reader.book.rating === clicked ? 0 : clicked;
      try {
        const res = await apiRequest(`/api/books/${state.reader.book.id}`, {
          method: "PATCH",
          body: { rating: nextRating },
        });
        syncUpdatedBookInState(res.book);
      } catch (err) {
        showToast(err.message);
      }
    });

    $("reader-current-tags").addEventListener("click", async (e) => {
      const chip = e.target.closest("[data-detach-reader-tag]");
      if (!chip || !state.reader.book) return;
      const tid = Number(chip.dataset.detachReaderTag);
      try {
        const res = await apiRequest(`/api/books/${state.reader.book.id}/tags/${tid}`, {
          method: "DELETE",
        });
        syncUpdatedBookInState(res.book);
        await loadTags();
        renderReaderBookControls();
      } catch (err) {
        showToast(err.message);
      }
    });

    $("reader-recent-tags").addEventListener("click", async (e) => {
      const chip = e.target.closest("[data-toggle-reader-tag]");
      if (!chip || !state.reader.book) return;
      const tid = Number(chip.dataset.toggleReaderTag);
      const attached = (state.reader.book.tags || []).some((t) => t.id === tid);
      try {
        let res;
        if (attached) {
          res = await apiRequest(`/api/books/${state.reader.book.id}/tags/${tid}`, {
            method: "DELETE",
          });
        } else {
          res = await apiRequest(`/api/books/${state.reader.book.id}/tags`, {
            method: "POST",
            body: { tag_id: tid },
          });
        }
        syncUpdatedBookInState(res.book);
        await loadTags();
        renderReaderBookControls();
      } catch (err) {
        showToast(err.message);
      }
    });

    $("form-reader-new-tag").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.reader.book) return;
      const input = $("input-reader-new-tag");
      const name = input.value.trim();
      if (!name) return;
      try {
        const res = await apiRequest(`/api/books/${state.reader.book.id}/tags`, {
          method: "POST",
          body: { name },
        });
        input.value = "";
        syncUpdatedBookInState(res.book);
        await loadTags();
        renderReaderBookControls();
        showToast("标签已关联");
      } catch (err) {
        showToast(err.message);
      }
    });

    $("btn-callout-quick-bookmark").addEventListener("click", () => {
      toggleCurrentPositionBookmark(null);
    });

    $("input-bookmark-note").addEventListener("input", () => {
      syncBookmarkToggleVisualState();
    });

    $("form-add-bookmark").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = $("input-bookmark-note");
      await toggleCurrentPositionBookmark(input.value);
      input.value = "";
      syncBookmarkToggleVisualState();
    });

    $("bookmarks-list").addEventListener("click", async (e) => {
      const jumpBtn = e.target.closest("[data-jump-bookmark]");
      if (jumpBtn) {
        const bmId = Number(jumpBtn.dataset.jumpBookmark);
        const bm = state.reader.bookmarks.find((x) => x.id === bmId);
        if (!bm) return;
        closeReaderCalloutMenu();
        await loadReaderChapter(bm.chapter_index, {
          targetRatio: bm.position_ratio || 0,
          paragraphIndex: bm.paragraph_index || 0,
        });
        showToast("已跳转至书签位置");
        return;
      }

      const editBtn = e.target.closest("[data-edit-bookmark]");
      if (editBtn && state.reader.book) {
        const bmId = Number(editBtn.dataset.editBookmark);
        const bm = state.reader.bookmarks.find((x) => x.id === bmId);
        if (!bm) return;
        const nextNote = window.prompt("编辑书签备注：", bm.note || "");
        if (nextNote === null) return;
        try {
          await apiRequest(`/api/books/${state.reader.book.id}/bookmarks/${bmId}`, {
            method: "PATCH",
            body: { note: nextNote },
          });
          await reloadReaderBookmarks();
          showToast("书签备注已更新");
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      const delBtn = e.target.closest("[data-del-bookmark]");
      if (delBtn && state.reader.book) {
        const bmId = Number(delBtn.dataset.delBookmark);
        try {
          await apiRequest(`/api/books/${state.reader.book.id}/bookmarks/${bmId}`, {
            method: "DELETE",
          });
          await reloadReaderBookmarks();
          showToast("书签已删除");
        } catch (err) {
          showToast(err.message);
        }
      }
    });

    // Eye-Care & Typography Bottom Drawer Controls
    $("theme-swatches").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-set-theme]");
      if (!btn) return;
      state.prefs.theme = btn.dataset.setTheme;
      savePrefs();
      applyVisualPrefs();
    });

    $("slider-dimmer").addEventListener("input", (e) => {
      state.prefs.dimmer = Number(e.target.value) || 0;
      savePrefs();
      applyVisualPrefs();
    });

    $("page-mode-group").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-pagemode]");
      if (!btn) return;
      const ratio = getCurrentPositionRatio();
      state.prefs.pageMode = btn.dataset.pagemode;
      savePrefs();
      applyVisualPrefs();
      if (state.prefs.pageMode === "paginated") {
        recalculatePagination(ratio);
      } else {
        const scroller = $("reader-scroll-container");
        scroller.scrollTop = ratio * Math.max(0, scroller.scrollHeight - scroller.clientHeight);
      }
      syncBookmarkToggleVisualState();
    });

    $("select-opencc-profile").addEventListener("change", (e) => {
      switchSimplifiedProfile(e.target.value);
    });

    $("font-family-group").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-font]");
      if (!btn) return;
      state.prefs.fontFamily = btn.dataset.font;
      savePrefs();
      applyVisualPrefs();
    });

    const setFontSize = (sz) => {
      state.prefs.fontSize = Math.max(14, Math.min(32, sz));
      savePrefs();
      applyVisualPrefs();
    };
    $("slider-fontsize").addEventListener("input", (e) => setFontSize(Number(e.target.value)));
    $("btn-font-dec").addEventListener("click", () => setFontSize(state.prefs.fontSize - 1));
    $("btn-font-inc").addEventListener("click", () => setFontSize(state.prefs.fontSize + 1));

    $("slider-lineheight").addEventListener("input", (e) => {
      state.prefs.lineHeight = Number(e.target.value);
      savePrefs();
      applyVisualPrefs();
    });

    $("slider-paragap").addEventListener("input", (e) => {
      state.prefs.paraGap = Number(e.target.value);
      savePrefs();
      applyVisualPrefs();
    });

    $("slider-paddingx").addEventListener("input", (e) => {
      state.prefs.paddingX = Number(e.target.value);
      savePrefs();
      applyVisualPrefs();
    });

    $("btn-toggle-indent").addEventListener("click", () => {
      state.prefs.firstLineIndent = !state.prefs.firstLineIndent;
      savePrefs();
      applyVisualPrefs();
    });

    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") {
        flushReadingProgressNow();
      }
    });
  }

  function registerLocalServiceWorker() {
    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("/sw.js").catch(() => {});
      });
    }
  }

  applyVisualPrefs();
  bindEvents();
  registerLocalServiceWorker();
  refreshAllBookshelfData();
})();
