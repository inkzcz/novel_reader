/* =========================================================
   novel_reader v0.6.3 Zero-CDN Mobile Eye-Care PWA Client
   ========================================================= */

(function () {
  "use strict";

  const STORAGE_KEY = "novel_reader_prefs_v5";
  const MAX_STREAM_CHAPTERS = 6;
  const AUTHOR_BAR_DEFAULT_LIMIT = 32;
  const AUTHOR_BAR_STEP = 48;
  const TAG_BAR_DEFAULT_LIMIT = 48;
  const TAG_BAR_STEP = 64;
  const TAG_MANAGER_STEP = 80;
  const MERGE_TARGET_LIMIT = 120;
  const MODAL_TAG_DEFAULT_LIMIT = 60;
  const MODAL_TAG_STEP = 80;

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
        localStorage.getItem("novel_reader_prefs_v4") ||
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
    facets: null,
    tagCounts: null,
    authorCounts: null,
    authors: [],
    authorByNorm: new Map(),
    authorFilterQuery: "",
    authorBarLimit: AUTHOR_BAR_DEFAULT_LIMIT,
    tags: [],
    tagById: new Map(),
    recentSortedTags: [],
    tagFilterQuery: "",
    tagBarLimit: TAG_BAR_DEFAULT_LIMIT,
    tagManagerQuery: "",
    tagManagerSort: "popular",
    tagManagerLimit: TAG_MANAGER_STEP,
    tagManagerFilteredTotal: 0,
    tagAliases: [],
    tagAliasTotal: 0,
    tagAliasQuery: "",
    similarTagsAnchorId: 0,
    similarTags: [],
    similarTagsLoading: false,
    mergeTargetQuery: "",
    editTagQuery: "",
    editTagLimit: MODAL_TAG_DEFAULT_LIMIT,
    batchTagQuery: "",
    batchTagLimit: MODAL_TAG_DEFAULT_LIMIT,
    books: [],
    excludeRules: [],
    excludedBookCount: 0,
    libraryFolders: [],
    quickExcludeBook: null,
    mergeSourceTagIds: new Set(),
    roamExpandedTagBooks: new Set(),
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
      unauthored: false,
      minRating: 0,
      includeAuthors: new Set(),
      excludeAuthors: new Set(),
      includeTags: new Set(),
      excludeTags: new Set(),
      sort: "recent_read",
    },
    batchMode: false,
    selectedBookIds: new Set(),
    batchTagOps: new Map(),
    editModalSelectedTags: new Set(),

    roam: {
      active: false,
      items: [],
      seenIds: new Set(),
      poolTotal: 0,
      currentIndex: 0,
      loading: false,
    },

    reader: {
      active: false,
      openedFrom: "bookshelf", // 'bookshelf' | 'roam'
      book: null,
      chapters: [],
      tocReversed: false,
      tocFilter: "",
      chapterIndex: 0,
      chapterData: null,
      loadedChapters: new Map(),
      minLoadedChapter: 0,
      maxLoadedChapter: 0,
      loadingNextChapter: false,
      loadingPrevChapter: false,
      lastKnownScrollTop: 0,
      lastPrependTime: 0,
      streamObserver: null,
      bookmarks: [],
      authorFilter: "",
      tagSearchQuery: "",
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

  function formatWordEstimate(chars) {
    const n = Number(chars) || 0;
    if (n <= 0) return "";
    if (n >= 10000) return `约 ${(n / 10000).toFixed(1)} 万字`;
    return `约 ${n} 字`;
  }

  function findKnownBookById(bookId) {
    if (state.reader.active && state.reader.book && state.reader.book.id === bookId) {
      return state.reader.book;
    }
    const fromShelf = state.books.find((b) => b.id === bookId);
    if (fromShelf) return fromShelf;
    const fromRoam = state.roam.items.find((b) => b.id === bookId);
    if (fromRoam) return fromRoam;
    return null;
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
    if ($("label-roam-simplified")) {
      $("label-roam-simplified").textContent = isSimplifiedActive() ? "简体" : "原文";
    }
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
    await Promise.all([loadStats(), loadTags(), loadAuthors(), loadBooks()]);
  }

  function syncSummaryBadge() {
    const badge = $("library-summary-badge");
    if (!badge) return;
    const globalTotal = state.stats ? state.stats.total : state.totalBooks;
    const globalOrg = state.stats ? state.stats.organized : 0;
    if (hasActiveFilters() && state.facets) {
      badge.textContent = `筛选 ${state.facets.total} / 共 ${globalTotal} 册`;
    } else if (state.facets) {
      badge.textContent = `共 ${state.facets.total} 册 · 已整理 ${state.facets.organized}`;
    } else if (state.stats) {
      badge.textContent = `共 ${globalTotal} 册 · 已整理 ${globalOrg}`;
    }
  }

  function applyFacetCountsToDom(facets) {
    if (!facets) return;
    state.facets = facets;
    $("stat-total").textContent = facets.total ?? 0;
    if ($("stat-status-all")) $("stat-status-all").textContent = facets.total ?? 0;
    if ($("stat-ext-all")) $("stat-ext-all").textContent = facets.total ?? 0;
    $("stat-organized").textContent = facets.organized ?? 0;
    $("stat-unorganized").textContent = facets.unorganized ?? 0;
    $("stat-unread").textContent = facets.unread ?? 0;
    $("stat-reading").textContent = facets.reading ?? 0;
    $("stat-finished").textContent = facets.finished ?? 0;
    $("stat-dropped").textContent = facets.dropped ?? 0;
    $("stat-txt").textContent = facets.txt_count ?? 0;
    $("stat-docx").textContent = facets.docx_count ?? 0;
    $("stat-doc").textContent = facets.doc_count ?? 0;
    $("stat-favorites").textContent = facets.favorites ?? 0;
    $("stat-untagged").textContent = facets.untagged ?? 0;
    if ($("stat-unauthored")) $("stat-unauthored").textContent = facets.unauthored ?? 0;
    syncSummaryBadge();
  }

  function applyStatsToDom(stats) {
    if (!stats) return;
    state.stats = stats;
    if (stats.version) {
      $("app-version-badge").textContent = `v${stats.version}`;
    }
    const ruleCount = stats.exclude_rule_count ?? 0;
    $("label-exclusions-btn").textContent = ruleCount > 0 ? `排除规则 (${ruleCount})` : "排除规则";

    if (!hasActiveFilters() && !state.facets) {
      applyFacetCountsToDom(stats);
    } else {
      syncSummaryBadge();
    }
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
      const extraParts = [];
      if (r.auto_author_books > 0) extraParts.push(`路径识别作者 ${r.auto_author_books} 册`);
      if (r.auto_tagged_books > 0) extraParts.push(`自动提取标签 ${r.auto_tagged_books} 册`);
      if (r.alias_redirected_count > 0) extraParts.push(`命中合并映射 ${r.alias_redirected_count} 次`);
      if (r.synced_duplicate_books > 0) extraParts.push(`重名同步标签 ${r.synced_duplicate_books} 册`);
      if (r.skipped_empty_files > 0) extraParts.push(`跳过空文件 ${r.skipped_empty_files} 个`);
      if (r.pruned_dirs > 0) extraParts.push(`剪枝目录 ${r.pruned_dirs}`);
      if (r.skipped_excluded_files > 0) extraParts.push(`排除文件 ${r.skipped_excluded_files}`);
      const extraSuffix = extraParts.length ? ` · ${extraParts.join(" / ")}` : "";

      titleEl.textContent = `${modeText}（耗时 ${r.duration_ms ?? 0} ms）`;
      detailEl.textContent = `有效书目 ${r.total_on_disk} 册 · 新增 ${r.added} · 改名/移动保留 ${r.relinked} · 变更更新 ${r.updated} · 未变跳过 ${r.unchanged}${extraSuffix}`;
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
          await Promise.all([loadTags(), loadAuthors(), loadBooks()]);
        }
      } catch (_err) {
        clearInterval(state.scanPollTimer);
        state.scanPollTimer = null;
      }
    }, 350);
  }

  function renderExistingAuthorsDatalist() {
    const dl = $("datalist-existing-authors");
    if (!dl) return;
    dl.innerHTML = state.authors
      .map((a) => `<option value="${escapeHtml(a.name)}">${escapeHtml(a.display_name || a.name)} (${a.book_count}册)</option>`)
      .join("");
  }

  async function loadAuthors() {
    try {
      const params = new URLSearchParams({
        limit: "3000",
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const data = await apiRequest(`/api/authors?${params.toString()}`);
      const items = data.items || [];
      const byNorm = new Map();
      for (let i = 0; i < items.length; i += 1) {
        const a = items[i];
        a._searchKey = `${a.name || ""} ${a.display_name || ""} ${a.author_norm || ""}`
          .toLowerCase()
          .replace(/\s+/g, " ");
        if (a.author_norm) {
          byNorm.set(a.author_norm, a);
        }
      }
      state.authors = items;
      state.authorByNorm = byNorm;

      const badgeEl = $("author-total-badge");
      if (badgeEl) {
        badgeEl.textContent = items.length > 0 ? `(${items.length})` : "";
      }
      renderAuthorFilterBar();
      renderExistingAuthorsDatalist();
      if (state.reader.active && state.reader.book) {
        renderReaderAuthorControls(false);
      }
    } catch (_err) {
      // Non-critical helper list
    }
  }

  function normalizeTagSearchKw(raw) {
    return String(raw || "")
      .trim()
      .replace(/^#+/, "")
      .replace(/：/g, ":")
      .replace(/\s+/g, " ")
      .toLowerCase();
  }

  function tagMatchesQuery(tag, normKw) {
    if (!normKw) return true;
    return (tag._searchKey || "").includes(normKw);
  }

  async function loadTags() {
    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const data = await apiRequest(`/api/tags?${params.toString()}`);
      const items = data.items || [];
      const byId = new Map();
      for (let i = 0; i < items.length; i += 1) {
        const t = items[i];
        t._searchKey = `${t.name || ""} ${t.display_name || ""} ${t.name_norm || ""}`
          .toLowerCase()
          .replace(/：/g, ":");
        byId.set(t.id, t);
      }
      state.tags = items;
      state.tagById = byId;
      state.recentSortedTags = [...items].sort((a, b) => {
        const luA = a.last_used_at || "";
        const luB = b.last_used_at || "";
        if (luA !== luB) return luB.localeCompare(luA);
        return (b.use_count || 0) - (a.use_count || 0);
      });

      const badgeEl = $("tag-total-badge");
      if (badgeEl) {
        badgeEl.textContent = items.length > 0 ? `(${items.length})` : "";
      }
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
      unauthored: String(f.unauthored),
      min_rating: String(f.minRating),
      include_authors: Array.from(f.includeAuthors).join("||"),
      exclude_authors: Array.from(f.excludeAuthors).join("||"),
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
      if (data.facets) {
        applyFacetCountsToDom(data.facets);
      }
      if (data.tag_counts) {
        state.tagCounts = data.tag_counts;
        renderTagFilterBar();
      }
      if (data.author_counts) {
        state.authorCounts = data.author_counts;
        renderAuthorFilterBar();
      }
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
      f.unauthored ||
      f.minRating > 0 ||
      f.includeAuthors.size > 0 ||
      f.excludeAuthors.size > 0 ||
      f.includeTags.size > 0 ||
      f.excludeTags.size > 0
    );
  }

  function updateResetFiltersButton() {
    $("btn-reset-filters").classList.toggle("hidden", !hasActiveFilters());
  }

  function authorMatchesQuery(author, normKw) {
    if (!normKw) return true;
    return (author._searchKey || "").includes(normKw);
  }

  function hasNonAuthorIncludeFilters() {
    const f = state.filters;
    return (
      f.q.trim() !== "" ||
      f.organized !== "all" ||
      f.readingStatus !== "all" ||
      f.ext !== "all" ||
      f.favorite ||
      f.untagged ||
      f.unauthored ||
      f.minRating > 0 ||
      f.excludeAuthors.size > 0 ||
      f.includeTags.size > 0 ||
      f.excludeTags.size > 0
    );
  }

  function getAuthorDynamicCount(author) {
    if (state.filters.unauthored) return 0;
    if (state.authorCounts !== null && state.authorCounts !== undefined) {
      return state.authorCounts[author.author_norm] ?? 0;
    }
    return author.book_count ?? 0;
  }

  function renderSingleFilterAuthorChip(author) {
    const norm = author.author_norm;
    const isInc = state.filters.includeAuthors.has(norm);
    const isExc = state.filters.excludeAuthors.has(norm);
    const cls = isInc ? "tag-chip state-include" : isExc ? "tag-chip state-exclude" : "tag-chip";
    const sym = isInc ? "+ " : isExc ? "− " : "";
    const label = author.display_name || author.name || norm;
    const dynamicCount = getAuthorDynamicCount(author);
    return `<button type="button" class="${cls}" data-filter-author-norm="${escapeHtml(norm)}" title="单击选中该作者(支持多选)，再点排除(NOT)">
      ${sym ? `<span>${sym}</span>` : ""}<span>${escapeHtml(label)}</span>
      <small style="opacity:0.72">(${dynamicCount})</small>
    </button>`;
  }

  function getFilteredBookshelfAuthors(normKw) {
    const pinned = [];
    const seenPinned = new Set();
    const rest = [];
    const incSet = state.filters.includeAuthors;
    const excSet = state.filters.excludeAuthors;

    for (let i = 0; i < state.authors.length; i += 1) {
      const a = state.authors[i];
      const norm = a.author_norm;
      if (incSet.has(norm) || excSet.has(norm)) {
        pinned.push(a);
        seenPinned.add(norm);
        continue;
      }
      if (!normKw || authorMatchesQuery(a, normKw)) {
        rest.push(a);
      }
    }

    [incSet, excSet].forEach((setObj) => {
      setObj.forEach((norm) => {
        if (!seenPinned.has(norm)) {
          seenPinned.add(norm);
          pinned.push(
            state.authorByNorm.get(norm) || {
              name: norm,
              display_name: norm,
              author_norm: norm,
              book_count: 0,
            }
          );
        }
      });
    });

    if (hasNonAuthorIncludeFilters() && state.authorCounts) {
      rest.sort((a, b) => {
        const diff = getAuthorDynamicCount(b) - getAuthorDynamicCount(a);
        if (diff !== 0) return diff;
        return (b.book_count || 0) - (a.book_count || 0);
      });
    }
    return { pinned, rest };
  }

  function renderAuthorFilterBar() {
    const wrap = $("author-filter-list");
    if (!wrap) return;
    if (!state.authors.length && !state.filters.includeAuthors.size && !state.filters.excludeAuthors.size) {
      wrap.innerHTML = '<span class="muted-text">暂无已识别作者，扫描 P站目录或在阅读器/编辑弹窗中设置后自动呈现</span>';
      return;
    }

    const normKw = normalizeTagSearchKw(state.authorFilterQuery);
    const { pinned, rest } = getFilteredBookshelfAuthors(normKw);
    const effectiveLimit = normKw ? Math.max(64, state.authorBarLimit) : state.authorBarLimit;
    const visibleRest = rest.slice(0, effectiveLimit);
    const hiddenCount = Math.max(0, rest.length - visibleRest.length);

    if (!pinned.length && !visibleRest.length) {
      wrap.innerHTML = `<span class="muted-text">未找到包含「${escapeHtml(state.authorFilterQuery.trim())}」的作者</span>`;
      return;
    }

    const parts = [];
    for (let i = 0; i < pinned.length; i += 1) {
      parts.push(renderSingleFilterAuthorChip(pinned[i]));
    }
    for (let i = 0; i < visibleRest.length; i += 1) {
      parts.push(renderSingleFilterAuthorChip(visibleRest[i]));
    }

    if (hiddenCount > 0) {
      const nextStep = Math.min(AUTHOR_BAR_STEP, hiddenCount);
      parts.push(
        `<button type="button" class="tag-chip tag-chip-more" data-author-bar-more="1" title="加载更多作者">
          + 展开更多 (${nextStep} / 剩余 ${hiddenCount})
        </button>`
      );
    }
    if (!normKw && state.authorBarLimit > AUTHOR_BAR_DEFAULT_LIMIT && rest.length > AUTHOR_BAR_DEFAULT_LIMIT) {
      parts.push(
        `<button type="button" class="tag-chip" data-author-bar-collapse="1" title="收起为常用前 ${AUTHOR_BAR_DEFAULT_LIMIT} 位作者">
          收起
        </button>`
      );
    }

    wrap.innerHTML = parts.join("");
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

  function getTagDynamicCount(tag) {
    if (state.tagCounts !== null && state.tagCounts !== undefined) {
      return state.tagCounts[tag.id] ?? state.tagCounts[String(tag.id)] ?? 0;
    }
    return tag.book_count ?? 0;
  }

  function renderSingleFilterTagChip(tag) {
    const isInc = state.filters.includeTags.has(tag.id);
    const isExc = state.filters.excludeTags.has(tag.id);
    const cls = isInc ? "tag-chip state-include" : isExc ? "tag-chip state-exclude" : "tag-chip";
    const sym = isInc ? "+ " : isExc ? "− " : "";
    const dynamicCount = getTagDynamicCount(tag);
    return `<button type="button" class="${cls}" data-filter-tag-id="${tag.id}" title="单击包含(AND)，再点排除(NOT)">
      ${formatTagChipHtml(tag, sym)}
      <small style="opacity:0.72">(${dynamicCount})</small>
    </button>`;
  }

  function getFilteredBookshelfTags(normKw) {
    const pinned = [];
    const rest = [];
    const incSet = state.filters.includeTags;
    const excSet = state.filters.excludeTags;

    for (let i = 0; i < state.tags.length; i += 1) {
      const tag = state.tags[i];
      if (incSet.has(tag.id) || excSet.has(tag.id)) {
        pinned.push(tag);
        continue;
      }
      if (!normKw || tagMatchesQuery(tag, normKw)) {
        rest.push(tag);
      }
    }

    if (hasActiveFilters() && state.tagCounts) {
      rest.sort((a, b) => {
        const diff = getTagDynamicCount(b) - getTagDynamicCount(a);
        if (diff !== 0) return diff;
        return (b.book_count || 0) - (a.book_count || 0);
      });
    }
    return { pinned, rest };
  }

  function renderTagFilterBar() {
    const wrap = $("tag-filter-list");
    if (!state.tags.length) {
      wrap.innerHTML = '<span class="muted-text">暂无标签，可在「标签管理」或阅读器底部面板中创建</span>';
      return;
    }

    const normKw = normalizeTagSearchKw(state.tagFilterQuery);
    const { pinned, rest } = getFilteredBookshelfTags(normKw);
    const effectiveLimit = normKw ? Math.max(80, state.tagBarLimit) : state.tagBarLimit;
    const visibleRest = rest.slice(0, effectiveLimit);
    const hiddenCount = Math.max(0, rest.length - visibleRest.length);

    if (!pinned.length && !visibleRest.length) {
      wrap.innerHTML = `<span class="muted-text">未找到包含「${escapeHtml(state.tagFilterQuery.trim())}」的标签</span>`;
      return;
    }

    const parts = [];
    for (let i = 0; i < pinned.length; i += 1) {
      parts.push(renderSingleFilterTagChip(pinned[i]));
    }
    for (let i = 0; i < visibleRest.length; i += 1) {
      parts.push(renderSingleFilterTagChip(visibleRest[i]));
    }

    if (hiddenCount > 0) {
      const nextStep = Math.min(TAG_BAR_STEP, hiddenCount);
      parts.push(
        `<button type="button" class="tag-chip tag-chip-more" data-tag-bar-more="1" title="加载更多标签">
          + 展开更多 (${nextStep} / 剩余 ${hiddenCount})
        </button>`
      );
    }
    if (!normKw && state.tagBarLimit > TAG_BAR_DEFAULT_LIMIT && rest.length > TAG_BAR_DEFAULT_LIMIT) {
      parts.push(
        `<button type="button" class="tag-chip" data-tag-bar-collapse="1" title="收起为常用前 ${TAG_BAR_DEFAULT_LIMIT} 个标签">
          收起
        </button>`
      );
    }

    wrap.innerHTML = parts.join("");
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
        const authorPart = book.display_author
          ? `<button type="button" class="book-author-link" data-quick-filter-author="${escapeHtml(
              book.display_author
            )}" data-quick-filter-author-norm="${escapeHtml(
              book.author_norm || normalizeTagKeyClient(book.author)
            )}" title="点击在上方作者筛选列选中该作者">${escapeHtml(book.display_author)}</button> · `
          : "";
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
    const book = findKnownBookById(bookId);
    if (!book) return;

    const nextVal = !book.organized;
    try {
      const res = await apiRequest(`/api/books/${bookId}`, {
        method: "PATCH",
        body: { organized: nextVal },
      });
      syncUpdatedBookInState(res.book);
      loadStats();
      if (!state.reader.active && !state.roam.active) {
        loadBooks();
      }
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
      if (!state.reader.active && !state.roam.active) {
        loadBooks();
      }
      showToast(`阅读状态已设为「${STATUS_LABELS[newStatus] || newStatus}」`);
    } catch (err) {
      showToast(err.message);
    }
  }

  async function toggleBookFavorite(bookId) {
    const book = findKnownBookById(bookId);
    if (!book) return;

    const nextFav = !book.is_favorite;
    try {
      const res = await apiRequest(`/api/books/${bookId}`, {
        method: "PATCH",
        body: { is_favorite: nextFav },
      });
      syncUpdatedBookInState(res.book);
      loadStats();
      if (!state.reader.active && !state.roam.active) {
        loadBooks();
      }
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
    const rIdx = state.roam.items.findIndex((b) => b.id === updatedBook.id);
    if (rIdx >= 0) {
      const prevRoam = state.roam.items[rIdx];
      state.roam.items[rIdx] = {
        ...prevRoam,
        ...updatedBook,
        progress: updatedBook.progress || prevRoam.progress,
        preview_paragraphs: prevRoam.preview_paragraphs,
        preview_text: prevRoam.preview_text,
        char_estimate: prevRoam.char_estimate,
      };
      if (state.roam.active) {
        refreshSingleRoamCardDom(updatedBook.id);
      }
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
    const book = findKnownBookById(bookId);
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

      if (state.roam.active) {
        state.roam.items = state.roam.items.filter((item) => {
          if (isFolder) return item.folder_rel !== book.folder_rel;
          return item.id !== book.id;
        });
        state.roam.poolTotal = Math.max(0, state.roam.poolTotal - 1);
        renderAllRoamSlides();
        if (state.roam.items.length < 3) {
          fetchAndAppendRoamBatch(false);
        }
      }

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

  function updateTagMergeControls() {
    Array.from(state.mergeSourceTagIds).forEach((id) => {
      if (!state.tagById.has(id)) state.mergeSourceTagIds.delete(id);
    });

    const countEl = $("merge-source-count");
    const targetSel = $("select-merge-target");
    const mergeBtn = $("btn-merge-tags");
    const clearSrcBtn = $("btn-clear-merge-sources");
    const mergePanel = $("tag-merge-panel");
    if (!countEl || !targetSel || !mergeBtn || !mergePanel) return;

    mergePanel.classList.toggle("hidden", state.tags.length < 2);
    countEl.textContent = String(state.mergeSourceTagIds.size);
    if (clearSrcBtn) {
      clearSrcBtn.classList.toggle("hidden", state.mergeSourceTagIds.size === 0);
    }

    const prevTarget = Number(targetSel.value) || 0;
    const normTargetKw = normalizeTagSearchKw(state.mergeTargetQuery);
    const matchedTargets = [];

    if (prevTarget > 0 && !state.mergeSourceTagIds.has(prevTarget) && state.tagById.has(prevTarget)) {
      matchedTargets.push(state.tagById.get(prevTarget));
    }

    for (let i = 0; i < state.tags.length && matchedTargets.length < MERGE_TARGET_LIMIT; i += 1) {
      const t = state.tags[i];
      if (t.id === prevTarget || state.mergeSourceTagIds.has(t.id)) continue;
      if (!normTargetKw || tagMatchesQuery(t, normTargetKw)) {
        matchedTargets.push(t);
      }
    }

    const moreHint =
      state.tags.length > MERGE_TARGET_LIMIT && !normTargetKw
        ? `（显示前 ${matchedTargets.length} 个常用标签，可在左侧输入关键词搜索目标）`
        : "";

    targetSel.innerHTML =
      `<option value="">选择目标标签...${moreHint}</option>` +
      matchedTargets
        .map(
          (t) =>
            `<option value="${t.id}" ${t.id === prevTarget ? "selected" : ""}>${escapeHtml(
              t.display_name || t.name
            )} (${t.book_count ?? 0})</option>`
        )
        .join("");

    if (!normTargetKw && matchedTargets.length === 0) {
      targetSel.value = "";
    } else if (normTargetKw && matchedTargets.length === 1 && prevTarget <= 0) {
      targetSel.value = String(matchedTargets[0].id);
    }

    const selectedTarget = Number(targetSel.value) || 0;
    mergeBtn.disabled = state.mergeSourceTagIds.size === 0 || selectedTarget <= 0;
  }

  function getFilteredTagManagerItems() {
    const normKw = normalizeTagSearchKw(state.tagManagerQuery);
    const sortMode = state.tagManagerSort || "popular";

    let list = state.tags.filter((t) => {
      if (sortMode === "zero" && (t.book_count || 0) > 0) return false;
      return !normKw || tagMatchesQuery(t, normKw);
    });

    if (sortMode === "name") {
      list = [...list].sort((a, b) => (a.name_norm || "").localeCompare(b.name_norm || ""));
    } else if (sortMode === "recent") {
      list = [...list].sort((a, b) => (b.last_used_at || "").localeCompare(a.last_used_at || ""));
    }
    return list;
  }

  function renderDuplicateSyncSummary(statusObj) {
    const cb = $("checkbox-dup-tag-sync");
    const sumEl = $("dup-tag-sync-summary");
    if (!cb || !sumEl || !statusObj) return;

    cb.checked = Boolean(statusObj.enabled);
    const groups = statusObj.duplicate_groups ?? 0;
    const booksInGroups = statusObj.books_in_groups ?? 0;
    const pending = statusObj.synced_books ?? 0;
    const samples = (statusObj.sample_groups || [])
      .slice(0, 3)
      .map((g) => (g.titles || []).slice(0, 2).join(" / "))
      .filter(Boolean);

    if (groups === 0 && pending === 0) {
      sumEl.textContent = "当前书库暂未检测到多版本/基本重名书目；后续新放入 A_修订版 等变体版本时将自动继承原书标签。";
      return;
    }

    const pendingText =
      pending > 0
        ? `当前有 ${pending} 册存在待补齐的标签/作者差异，点击右侧按钮可一键对齐`
        : "所有重名/多版本书目的标签已保持一致";
    const sampleText = samples.length ? `（示例：${samples.join("；")}）` : "";
    sumEl.textContent = `已识别 ${groups} 组（共 ${booksInGroups} 册）基本重名/多版本小说，${pendingText}${sampleText}`;
  }

  async function loadDuplicateTagSyncStatus() {
    try {
      const status = await apiRequest("/api/tags/duplicate-sync");
      renderDuplicateSyncSummary(status);
    } catch (_err) {
      // Non-critical status display
    }
  }

  function renderTagAliasesList() {
    const countEl = $("tag-aliases-count");
    const listEl = $("tag-aliases-list");
    if (!countEl || !listEl) return;

    countEl.textContent = `(${state.tagAliasTotal})`;
    if (!state.tagAliases.length) {
      listEl.innerHTML = state.tagAliasQuery.trim()
        ? '<span class="muted-text">未找到匹配的合并记录</span>'
        : '<span class="muted-text">暂无合并记录。合并标签后将自动记录在此处，防止重新扫描复原旧标签。</span>';
      return;
    }

    const originLabels = {
      merge: "手动合并",
      rename_merge: "改名合并",
    };

    listEl.innerHTML = state.tagAliases
      .map((a) => {
        const originLabel = originLabels[a.origin] || "合并映射";
        const dateStr = (a.created_at || "").slice(0, 10);
        const srcLabel = a.display_alias_name || a.alias_name;
        const tgtLabel = a.display_target_tag_name || a.target_tag_name;
        return `
        <div class="tag-alias-item">
          <div style="min-width:0;flex:1;">
            <div>
              <span style="text-decoration:line-through;color:var(--ui-text-secondary);">${escapeHtml(srcLabel)}</span>
              <span class="tag-alias-arrow">→</span>
              <strong>${escapeHtml(tgtLabel)}</strong>
              <span class="rule-type-badge" style="margin-left:4px;">${originLabel}</span>
            </div>
            <div class="tag-alias-meta">
              迁移书目 ${a.affected_books} 册${dateStr ? ` · ${dateStr}` : ""}
            </div>
          </div>
          <button type="button" class="btn btn-sm btn-danger-outline" data-delete-tag-alias="${a.id}" title="移除该别名映射规则（此后该旧标签可作为独立标签重新创建）">
            移除规则
          </button>
        </div>`;
      })
      .join("");
  }

  async function loadTagAliases() {
    try {
      const params = new URLSearchParams({
        q: state.tagAliasQuery.trim(),
        limit: "200",
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const data = await apiRequest(`/api/tags/aliases?${params.toString()}`);
      state.tagAliases = data.items || [];
      state.tagAliasTotal = data.total ?? state.tagAliases.length;
      renderTagAliasesList();
    } catch (_err) {
      // Non-critical list
    }
  }

  function resolveSimilarAnchorTagId(explicitAnchorId = 0) {
    if (explicitAnchorId > 0 && state.tagById.has(explicitAnchorId)) {
      return explicitAnchorId;
    }
    const targetSel = $("select-merge-target");
    const targetId = targetSel ? Number(targetSel.value) || 0 : 0;
    if (targetId > 0 && state.tagById.has(targetId)) {
      return targetId;
    }
    if (state.mergeSourceTagIds.size > 0) {
      const srcArr = Array.from(state.mergeSourceTagIds);
      const latestSrc = srcArr[srcArr.length - 1];
      if (state.tagById.has(latestSrc)) {
        return latestSrc;
      }
    }
    return 0;
  }

  function renderSimilarTagsBox() {
    const boxEl = $("tag-similar-box");
    const titleEl = $("tag-similar-title");
    const listEl = $("tag-similar-list");
    const selectAllBtn = $("btn-select-all-similar");
    const useAsTargetBtn = $("btn-use-anchor-as-target");
    if (!boxEl || !titleEl || !listEl || !selectAllBtn || !useAsTargetBtn) return;

    const anchorId = state.similarTagsAnchorId;
    if (!anchorId || !state.tagById.has(anchorId)) {
      boxEl.classList.add("hidden");
      listEl.innerHTML = "";
      return;
    }

    const anchorTag = state.tagById.get(anchorId);
    const anchorLabel = anchorTag.display_name || anchorTag.name;
    const selectedTarget = Number($("select-merge-target")?.value) || 0;
    const isTargetAnchor = selectedTarget === anchorId;

    useAsTargetBtn.classList.toggle("hidden", isTargetAnchor);
    if (!isTargetAnchor) {
      useAsTargetBtn.textContent = `将「${anchorLabel}」设为保留目标`;
    }

    boxEl.classList.remove("hidden");

    if (state.similarTagsLoading) {
      titleEl.textContent = `正在分析与「${anchorLabel}」相近的候选标签...`;
      selectAllBtn.classList.add("hidden");
      listEl.innerHTML = "";
      return;
    }

    const candidates = (state.similarTags || []).filter(
      (t) => t.id !== selectedTarget && t.id !== anchorId && state.tagById.has(t.id)
    );

    if (!candidates.length) {
      titleEl.textContent = `暂未发现与「${anchorLabel}」相近的其他标签`;
      selectAllBtn.classList.add("hidden");
      listEl.innerHTML = '<span class="muted-text" style="font-size:12px;">可直接在下方列表手动搜索勾选需要合并的源标签</span>';
      return;
    }

    titleEl.textContent = isTargetAnchor
      ? `与目标「${anchorLabel}」相近的标签（共 ${candidates.length} 个，点击勾选并入）：`
      : `与「${anchorLabel}」相近的标签（共 ${candidates.length} 个，点击一并勾选）：`;
    selectAllBtn.classList.remove("hidden");
    selectAllBtn.textContent = `全选推荐项 (${candidates.length})`;

    listEl.innerHTML = candidates
      .map((t) => {
        const checked = state.mergeSourceTagIds.has(t.id);
        const cls = checked ? "tag-chip state-include" : "tag-chip";
        const sym = checked ? "✓ " : "+ ";
        const reasonPart = t.similarity_reason ? ` · ${escapeHtml(t.similarity_reason)}` : "";
        const pct = Math.round((t.similarity_score || 0) * 100);
        return `<button type="button" class="${cls}" data-toggle-similar-src="${t.id}" title="相近度 ${pct}%（点击勾选或取消作为合并源标签）">
          ${formatTagChipHtml(t, sym)}
          <small class="tag-sim-reason">(${t.book_count ?? 0}册${reasonPart})</small>
        </button>`;
      })
      .join("");
  }

  async function loadSimilarTagsForMerge(explicitAnchorId = 0) {
    const anchorId = resolveSimilarAnchorTagId(explicitAnchorId);
    if (anchorId <= 0) {
      state.similarTagsAnchorId = 0;
      state.similarTags = [];
      state.similarTagsLoading = false;
      renderSimilarTagsBox();
      return;
    }

    if (
      anchorId === state.similarTagsAnchorId &&
      !explicitAnchorId &&
      !state.similarTagsLoading &&
      state.similarTags.length > 0
    ) {
      renderSimilarTagsBox();
      return;
    }

    state.similarTagsAnchorId = anchorId;
    state.similarTagsLoading = true;
    renderSimilarTagsBox();

    try {
      const params = new URLSearchParams({
        limit: "24",
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const data = await apiRequest(`/api/tags/${anchorId}/similar?${params.toString()}`);
      if (state.similarTagsAnchorId !== anchorId) return;
      state.similarTags = data.items || [];
    } catch (_err) {
      if (state.similarTagsAnchorId !== anchorId) return;
      state.similarTags = [];
    } finally {
      if (state.similarTagsAnchorId === anchorId) {
        state.similarTagsLoading = false;
        renderSimilarTagsBox();
      }
    }
  }

  function renderTagManagerModal() {
    const listEl = $("tag-manager-list");
    const summaryEl = $("tag-manager-summary");
    updateTagMergeControls();

    if (!state.tags.length) {
      if (summaryEl) summaryEl.textContent = "";
      listEl.innerHTML = '<p class="muted-text">当前尚无标签，可在上方输入框创建（大小写自动合并，如 题材:科幻）。</p>';
      return;
    }

    const filtered = getFilteredTagManagerItems();
    state.tagManagerFilteredTotal = filtered.length;
    const visible = filtered.slice(0, state.tagManagerLimit);
    const remaining = Math.max(0, filtered.length - visible.length);

    if (summaryEl) {
      const zeroTotal = state.tags.reduce((acc, t) => acc + ((t.book_count || 0) === 0 ? 1 : 0), 0);
      summaryEl.textContent = `当前匹配 ${filtered.length} 个（已渲染 ${visible.length} 个 / 全库共 ${state.tags.length} 个标签，其中 0 册空标签 ${zeroTotal} 个）`;
    }

    if (!visible.length) {
      listEl.innerHTML = '<p class="muted-text">未找到匹配的标签，请尝试更换搜索词或排序筛选条件。</p>';
      return;
    }

    const rowsHtml = visible
      .map((t) => {
        const checked = state.mergeSourceTagIds.has(t.id) ? "checked" : "";
        const label = t.display_name && t.display_name !== t.name ? `${t.name} (${t.display_name})` : t.name;
        return `
        <div class="tag-manager-item">
          <label class="tag-merge-check-wrap">
            <input type="checkbox" class="batch-checkbox" style="margin-top:0" data-merge-src-tag="${t.id}" ${checked} />
            <span>
              <strong>${escapeHtml(label)}</strong>
              <span class="muted-text">（关联 ${t.book_count ?? 0} 册）</span>
            </span>
          </label>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button type="button" class="btn btn-sm btn-surface" data-find-similar-tag="${t.id}" title="以该标签为目标查找所有相近标签">找相似</button>
            <button type="button" class="btn btn-sm btn-surface" data-rename-tag="${t.id}" data-tag-name="${escapeHtml(t.name)}">改名</button>
            <button type="button" class="btn btn-sm btn-danger-outline" data-delete-tag="${t.id}">删除</button>
          </div>
        </div>`;
      })
      .join("");

    const loadMoreHtml =
      remaining > 0
        ? `<button type="button" class="btn btn-surface btn-sm" data-tag-mgr-more="1" style="margin-top:4px;align-self:center;">
            加载更多标签（剩余 ${remaining} 个）
          </button>`
        : "";

    listEl.innerHTML = rowsHtml + loadMoreHtml;
  }

  function openEditBookModal(bookId) {
    const book = findKnownBookById(bookId);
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
    state.editTagQuery = "";
    state.editTagLimit = MODAL_TAG_DEFAULT_LIMIT;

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

    const normKw = normalizeTagSearchKw(state.editTagQuery);
    const selectedChips = [];
    const candidateTags = [];

    for (let i = 0; i < state.tags.length; i += 1) {
      const t = state.tags[i];
      if (state.editModalSelectedTags.has(t.id)) {
        selectedChips.push(
          `<button type="button" class="tag-chip state-include" data-edit-pick-tag="${t.id}">
            ${formatTagChipHtml(t, "✓ ")}
          </button>`
        );
      } else if (!normKw || tagMatchesQuery(t, normKw)) {
        candidateTags.push(t);
      }
    }

    const visibleCandidates = candidateTags.slice(0, state.editTagLimit);
    const remaining = Math.max(0, candidateTags.length - visibleCandidates.length);
    const candidateHtml = visibleCandidates.map(
      (t) =>
        `<button type="button" class="tag-chip" data-edit-pick-tag="${t.id}">
          ${formatTagChipHtml(t)}
        </button>`
    );

    if (remaining > 0) {
      candidateHtml.push(
        `<button type="button" class="tag-chip tag-chip-more" data-edit-tags-more="1">+ 更多 (${remaining})</button>`
      );
    }

    const combined = [...selectedChips, ...candidateHtml];
    wrap.innerHTML = combined.length
      ? combined.join("")
      : '<span class="muted-text">无匹配已有标签，点击右侧「+ 添加」可直接新建</span>';
  }

  function openBatchTagsModal() {
    if (state.selectedBookIds.size === 0) {
      showToast("请先勾选需要操作的书目");
      return;
    }
    state.batchTagOps.clear();
    state.batchTagQuery = "";
    state.batchTagLimit = MODAL_TAG_DEFAULT_LIMIT;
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

    const normKw = normalizeTagSearchKw(state.batchTagQuery);
    const activeChips = [];
    const candidateTags = [];

    for (let i = 0; i < state.tags.length; i += 1) {
      const t = state.tags[i];
      const op = state.batchTagOps.get(t.id);
      if (op) {
        const cls = op === "add" ? "tag-chip state-include" : "tag-chip state-exclude";
        const sym = op === "add" ? "+ " : "− ";
        activeChips.push(
          `<button type="button" class="${cls}" data-batch-op-tag="${t.id}">
            ${formatTagChipHtml(t, sym)}
          </button>`
        );
      } else if (!normKw || tagMatchesQuery(t, normKw)) {
        candidateTags.push(t);
      }
    }

    const visibleCandidates = candidateTags.slice(0, state.batchTagLimit);
    const remaining = Math.max(0, candidateTags.length - visibleCandidates.length);
    const candidateHtml = visibleCandidates.map(
      (t) =>
        `<button type="button" class="tag-chip" data-batch-op-tag="${t.id}">
          ${formatTagChipHtml(t)}
        </button>`
    );
    if (remaining > 0) {
      candidateHtml.push(
        `<button type="button" class="tag-chip tag-chip-more" data-batch-tags-more="1">+ 更多 (${remaining})</button>`
      );
    }

    const combined = [...activeChips, ...candidateHtml];
    wrap.innerHTML = combined.length
      ? combined.join("")
      : '<span class="muted-text">无匹配已有标签，点击右侧「+ 纳入添加」可直接创建</span>';
  }

  // =========================================================
  // Immersive Vertical Snap-Scroll Random Roam View
  // =========================================================
  function describeActiveFiltersSummary() {
    const f = state.filters;
    const parts = [];
    if (f.q.trim()) parts.push(`关键词「${f.q.trim()}」`);
    if (f.organized === "true") parts.push("已整理");
    if (f.organized === "false") parts.push("待整理");
    if (f.readingStatus !== "all") parts.push(STATUS_LABELS[f.readingStatus] || f.readingStatus);
    if (f.ext !== "all") parts.push(f.ext.toUpperCase().replace(".", ""));
    if (f.favorite) parts.push("仅收藏");
    if (f.untagged) parts.push("未打标");
    if (f.unauthored) parts.push("无作者");
    if (f.minRating > 0) parts.push(`${f.minRating}★+`);

    f.includeAuthors.forEach((norm) => {
      const a = state.authorByNorm.get(norm);
      parts.push(`+作者:${a ? a.display_name || a.name : norm}`);
    });
    f.excludeAuthors.forEach((norm) => {
      const a = state.authorByNorm.get(norm);
      parts.push(`−作者:${a ? a.display_name || a.name : norm}`);
    });

    const tagMap = new Map(state.tags.map((t) => [t.id, t.display_name || t.name]));
    f.includeTags.forEach((tid) => {
      if (tagMap.has(tid)) parts.push(`+${tagMap.get(tid)}`);
    });
    f.excludeTags.forEach((tid) => {
      if (tagMap.has(tid)) parts.push(`−${tagMap.get(tid)}`);
    });

    return parts.length
      ? `联动筛选：${parts.join(" · ")} · 上下滑动切换`
      : "全库随机漫游 · 手指上下滑动或方向键切换不同小说";
  }

  async function openRoamView() {
    state.roam.active = true;
    state.roam.items = [];
    state.roam.seenIds.clear();
    state.roam.currentIndex = 0;

    if (!window.history.state || window.history.state.novelReaderView !== "roam") {
      window.history.pushState({ novelReaderView: "roam" }, "", "#roam");
    }

    $("bookshelf-view").classList.add("hidden");
    $("reader-view").classList.add("hidden");
    $("roam-view").classList.remove("hidden");
    $("roam-filter-hint").textContent = describeActiveFiltersSummary();
    $("roam-feed").innerHTML = "";

    applyVisualPrefs();
    await fetchAndAppendRoamBatch(true);
  }

  function closeRoamToBookshelf() {
    if (!state.roam.active) return;
    state.roam.active = false;
    $("roam-view").classList.add("hidden");
    $("bookshelf-view").classList.remove("hidden");

    const cleanUrl = window.location.pathname + window.location.search;
    window.history.replaceState({ novelReaderView: "bookshelf" }, "", cleanUrl);

    applyVisualPrefs();
    refreshAllBookshelfData();
  }

  async function fetchAndAppendRoamBatch(resetFeed = false) {
    if (state.roam.loading) return;
    state.roam.loading = true;

    if (resetFeed) {
      state.roam.items = [];
      state.roam.seenIds.clear();
      state.roam.currentIndex = 0;
      state.roamExpandedTagBooks.clear();
      $("roam-feed").innerHTML = "";
    }

    const f = state.filters;
    const params = new URLSearchParams({
      q: f.q,
      organized: f.organized,
      reading_status: f.readingStatus,
      ext: f.ext,
      favorite: String(f.favorite),
      untagged: String(f.untagged),
      unauthored: String(f.unauthored),
      min_rating: String(f.minRating),
      include_authors: Array.from(f.includeAuthors).join("||"),
      exclude_authors: Array.from(f.excludeAuthors).join("||"),
      include_tags: Array.from(f.includeTags).join(","),
      exclude_tags: Array.from(f.excludeTags).join(","),
      exclude_ids: Array.from(state.roam.seenIds).slice(-240).join(","),
      limit: "6",
      preview_chars: "1800",
      simplified: String(isSimplifiedActive()),
      mode: activeOpenccMode(),
    });

    try {
      const data = await apiRequest(`/api/books/roam?${params.toString()}`);
      state.roam.poolTotal = data.pool_total || 0;
      $("roam-pool-badge").textContent = `漫游池 ${state.roam.poolTotal} 册`;
      $("roam-filter-hint").textContent = describeActiveFiltersSummary();

      const incoming = data.items || [];
      if (state.roam.poolTotal === 0 || (!incoming.length && !state.roam.items.length)) {
        $("roam-feed").classList.add("hidden");
        $("roam-empty-state").classList.remove("hidden");
        return;
      }

      $("roam-empty-state").classList.add("hidden");
      $("roam-feed").classList.remove("hidden");

      const feedEl = $("roam-feed");
      const startIndex = state.roam.items.length;
      incoming.forEach((item, offset) => {
        state.roam.items.push(item);
        state.roam.seenIds.add(item.id);
        const slideEl = document.createElement("section");
        slideEl.className = "roam-slide";
        slideEl.dataset.roamSlideIdx = String(startIndex + offset);
        slideEl.dataset.roamBookId = String(item.id);
        slideEl.innerHTML = buildRoamCardInnerHtml(item, startIndex + offset);
        feedEl.appendChild(slideEl);
      });

      if (resetFeed) {
        feedEl.scrollTop = 0;
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      state.roam.loading = false;
    }
  }

  function buildRoamCardInnerHtml(book, seqIdx) {
    const orgClass = book.organized ? "organized-switch-btn is-organized" : "organized-switch-btn";
    const orgText = book.organized ? "✓ 已整理" : "待整理";
    const authorText = book.display_author ? `作者：${escapeHtml(book.display_author)} · ` : "";
    const folderText = book.folder_rel ? `${escapeHtml(book.folder_rel)} · ` : "";
    const wordsText = formatWordEstimate(book.char_estimate);
    const chapText = book.chapter_count > 0 ? ` · ${book.chapter_count} 章` : "";

    const tagsExpanded = state.roamExpandedTagBooks.has(book.id);
    const allBookTags = book.tags || [];
    const visibleBookTags = tagsExpanded ? allBookTags : allBookTags.slice(0, 5);
    const hiddenBookTagCount = Math.max(0, allBookTags.length - visibleBookTags.length);
    const attachedIds = new Set(allBookTags.map((t) => t.id));
    const currentTagsHtml = visibleBookTags.length
      ? visibleBookTags
          .map(
            (t) =>
              `<button type="button" class="tag-chip state-include" data-roam-detach-tag="${t.id}" data-roam-book="${book.id}" title="点击移除该标签">
                ${formatTagChipHtml(t)} <span>×</span>
              </button>`
          )
          .join("") +
        (hiddenBookTagCount > 0
          ? `<button type="button" class="tag-chip tag-chip-more" data-roam-toggle-tagbox="${book.id}" title="展开查看全部标签">+${hiddenBookTagCount}</button>`
          : "")
      : '<span class="muted-text" style="font-size:12px;">暂未打标</span>';

    const candidateQuickTags = [];
    if (tagsExpanded) {
      for (let i = 0; i < state.tags.length && candidateQuickTags.length < 6; i += 1) {
        if (!attachedIds.has(state.tags[i].id)) {
          candidateQuickTags.push(state.tags[i]);
        }
      }
    }
    const quickPickHtml = candidateQuickTags
      .map(
        (t) =>
          `<button type="button" class="tag-chip" data-roam-attach-tag="${t.id}" data-roam-book="${book.id}" title="一键打标">
            ${formatTagChipHtml(t, "+ ")}
          </button>`
      )
      .join("");

    const expandedTagControlsHtml = tagsExpanded
      ? `<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;padding-top:4px;border-top:1px dashed var(--ui-border);">
          <div class="tag-capsule-wrap">${quickPickHtml || '<span class="muted-text" style="font-size:11.5px;">可在右侧输入新标签关联</span>'}</div>
          <form class="roam-tag-inline-form" data-roam-tag-form="${book.id}">
            <input type="text" class="input" maxlength="48" placeholder="快捷打 Tag（大小写归一）" />
            <button type="submit" class="btn btn-sm btn-surface">+ 打标</button>
          </form>
        </div>`
      : "";

    const previewParas = book.preview_paragraphs || [];
    const previewHtml = previewParas.length
      ? previewParas.map((p) => `<p>${escapeHtml(p)}</p>`).join("")
      : '<p class="muted-text">（暂无可预览正文段落，点击下方「开始阅读」直接打开全文）</p>';

    const readBtnLabel =
      book.progress && book.progress.overall_percent > 0
        ? `继续阅读 (${book.progress.overall_percent}%)`
        : "开始阅读";

    return `
      <article class="roam-card" data-roam-card="${book.id}">
        <div class="roam-card-header">
          <div style="min-width:0;flex:1;">
            <div class="roam-seq-line">
              <span class="roam-seq-pill">漫游 #${seqIdx + 1}</span>
              <span class="ext-badge">${escapeHtml(book.ext.replace(".", ""))}</span>
              <span>${folderText}${authorText}${wordsText ? `${wordsText} · ` : ""}${formatBytes(book.file_size)}${chapText}</span>
            </div>
            <h2 class="roam-book-title">${escapeHtml(book.display_title || book.title)}</h2>
          </div>

          <div class="roam-header-controls">
            <select class="status-badge-select" data-status-tone="${book.reading_status}" data-roam-status="${book.id}" aria-label="阅读状态">
              <option value="unread" ${book.reading_status === "unread" ? "selected" : ""}>未读</option>
              <option value="reading" ${book.reading_status === "reading" ? "selected" : ""}>在读</option>
              <option value="finished" ${book.reading_status === "finished" ? "selected" : ""}>已读</option>
              <option value="dropped" ${book.reading_status === "dropped" ? "selected" : ""}>弃读</option>
            </select>
            <button type="button" class="${orgClass}" data-roam-toggle-org="${book.id}">
              ${orgText}
            </button>
          </div>
        </div>

        <div class="roam-tags-panel">
          <div class="roam-tags-top">
            <div class="tag-capsule-wrap">${currentTagsHtml}</div>
            <button type="button" class="btn btn-sm btn-surface" data-roam-toggle-tagbox="${book.id}">
              ${tagsExpanded ? "收起打标 ▲" : "+ 快捷打标"}
            </button>
          </div>
          ${expandedTagControlsHtml}
        </div>

        <div class="roam-preview-box">
          ${previewHtml}
        </div>

        <div class="roam-card-footer">
          <button type="button" class="btn btn-primary roam-cta-read" data-roam-open-reader="${book.id}">
            ${readBtnLabel}
          </button>
          <div class="roam-secondary-btns">
            <button type="button" class="btn btn-surface btn-sm ${book.is_favorite ? "fav-active" : ""}" data-roam-toggle-fav="${book.id}">
              ${book.is_favorite ? "★ 已收藏" : "☆ 收藏"}
            </button>
            <button type="button" class="btn btn-surface btn-sm" data-roam-edit-book="${book.id}">
              编辑
            </button>
            <button type="button" class="btn btn-danger-outline btn-sm" data-roam-exclude-book="${book.id}">
              排除
            </button>
          </div>
        </div>
      </article>`;
  }

  function renderAllRoamSlides() {
    const feedEl = $("roam-feed");
    $("roam-pool-badge").textContent = `漫游池 ${state.roam.poolTotal} 册`;
    if (!state.roam.items.length) {
      feedEl.innerHTML = "";
      feedEl.classList.add("hidden");
      $("roam-empty-state").classList.remove("hidden");
      return;
    }
    $("roam-empty-state").classList.add("hidden");
    feedEl.classList.remove("hidden");
    feedEl.innerHTML = state.roam.items
      .map(
        (item, idx) =>
          `<section class="roam-slide" data-roam-slide-idx="${idx}" data-roam-book-id="${item.id}">${buildRoamCardInnerHtml(
            item,
            idx
          )}</section>`
      )
      .join("");
  }

  function refreshSingleRoamCardDom(bookId) {
    const feedEl = $("roam-feed");
    if (!feedEl) return;
    state.roam.items.forEach((item, idx) => {
      if (item.id === bookId) {
        const slide = feedEl.querySelector(`.roam-slide[data-roam-slide-idx="${idx}"]`);
        if (slide) {
          slide.innerHTML = buildRoamCardInnerHtml(item, idx);
        }
      }
    });
  }

  async function snapRoamDelta(delta) {
    if (!state.roam.active || !state.roam.items.length) return;
    const feedEl = $("roam-feed");
    const slideH = Math.max(1, feedEl.clientHeight);
    const currIdx = Math.round(feedEl.scrollTop / slideH);
    const targetIdx = Math.max(0, currIdx + delta);

    if (targetIdx >= state.roam.items.length - 1 && !state.roam.loading) {
      await fetchAndAppendRoamBatch(false);
    }

    const clampedIdx = Math.min(state.roam.items.length - 1, targetIdx);
    const targetSlide = feedEl.querySelector(`.roam-slide[data-roam-slide-idx="${clampedIdx}"]`);
    if (targetSlide) {
      targetSlide.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  // =========================================================
  // Mobile Eye-Care Reader, Continuous Cross-Chapter Scroll, In-App Back & Bookmark Toggle
  // =========================================================
  async function openBookInReader(bookId, openedFrom = "bookshelf") {
    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const tocData = await apiRequest(`/api/books/${bookId}/toc?${params.toString()}`);

      state.reader.active = true;
      state.reader.openedFrom = openedFrom;
      state.reader.book = tocData.book;
      state.reader.chapters = tocData.chapters || [];
      state.reader.bookmarks = tocData.bookmarks || [];
      state.reader.authorFilter = "";
      state.reader.menuOpen = false;
      state.reader.activePanel = null;
      if (!state.authors.length) {
        loadAuthors();
      }

      if (!window.history.state || window.history.state.novelReaderView !== "reader") {
        window.history.pushState({ novelReaderView: "reader", bookId, openedFrom }, "", "#reader");
      }

      $("bookshelf-view").classList.add("hidden");
      $("roam-view").classList.add("hidden");
      $("reader-view").classList.remove("hidden");
      $("btn-reader-back-roam").classList.toggle("hidden", openedFrom !== "roam");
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
    state.roam.active = false;
    closeReaderCalloutMenu();
    $("reader-view").classList.add("hidden");
    $("roam-view").classList.add("hidden");
    $("bookshelf-view").classList.remove("hidden");

    const cleanUrl = window.location.pathname + window.location.search;
    window.history.replaceState({ novelReaderView: "bookshelf" }, "", cleanUrl);

    applyVisualPrefs();
    refreshAllBookshelfData();
  }

  function closeReaderToRoam() {
    if (!state.reader.active) return;
    flushReadingProgressNow();
    state.reader.active = false;
    state.roam.active = true;
    closeReaderCalloutMenu();
    $("reader-view").classList.add("hidden");
    $("bookshelf-view").classList.add("hidden");
    $("roam-view").classList.remove("hidden");
    window.history.replaceState({ novelReaderView: "roam" }, "", "#roam");
    applyVisualPrefs();
  }

  function syncReaderModeContainers() {
    const isPaged = state.prefs.pageMode === "paginated";
    $("reader-scroll-container").classList.toggle("hidden", isPaged);
    $("reader-paged-container").classList.toggle("hidden", !isPaged);

    if (state.reader.active && state.reader.chapterData) {
      if (isPaged) {
        renderPagedChapterDom(state.reader.chapterData);
        requestAnimationFrame(() => {
          recalculatePagination(getCurrentPositionRatio());
        });
      } else {
        ensureReaderStreamObserver();
        updateReaderStatusStrip();
      }
    }
  }

  function formatReaderBookCaption() {
    if (!state.reader.book) return "";
    const title = state.reader.book.display_title || state.reader.book.title || "";
    const author = state.reader.book.display_author || state.reader.book.author || "";
    return author ? `${title} · ${author}` : title;
  }

  function refreshReaderBookHeaderCaptions() {
    if (!state.reader.book) return;
    const bookCaption = formatReaderBookCaption();
    $("callout-book-title").textContent = bookCaption;
    const scroller = $("reader-scroll-container");
    if (scroller) {
      scroller.querySelectorAll(".chapter-book-caption").forEach((el) => {
        el.textContent = bookCaption;
      });
    }
    if (state.reader.chapterData) {
      $("paged-top-caption").textContent = `${bookCaption} · ${state.reader.chapterData.title}`;
    }
  }

  function buildChapterBlockHtml(chData, isAppended = false, isPrepended = false) {
    const bookCaption = formatReaderBookCaption();
    const totalCh = Math.max(1, chData.chapter_count || state.reader.chapters.length);
    const paragraphsHtml = (chData.paragraphs || [])
      .map((p, idx) => `<p data-ch-idx="${chData.index}" data-p-idx="${idx}">${escapeHtml(p)}</p>`)
      .join("");

    let topMetaHtml = `<p class="chapter-book-caption">${escapeHtml(bookCaption)}</p>`;
    if (isAppended) {
      topMetaHtml = `<span class="chapter-divider-pill">连读下一章 · 第 ${chData.index + 1} / ${totalCh} 章</span>`;
    } else if (isPrepended) {
      topMetaHtml = `<span class="chapter-divider-pill">↑ 连读上一章 · 第 ${chData.index + 1} / ${totalCh} 章</span>`;
    }

    return `
      <section class="chapter-block" data-chapter-block="${chData.index}">
        <header class="chapter-header">
          ${topMetaHtml}
          <h2 class="chapter-heading">${escapeHtml(chData.title)}</h2>
        </header>
        <div class="chapter-content">
          ${paragraphsHtml || '<p class="muted-text">（本章无正文内容）</p>'}
        </div>
      </section>`;
  }

  function renderPagedChapterDom(chData) {
    const bookCaption = formatReaderBookCaption();
    const paragraphsHtml = (chData.paragraphs || [])
      .map((p, idx) => `<p data-ch-idx="${chData.index}" data-p-idx="${idx}">${escapeHtml(p)}</p>`)
      .join("");

    $("paged-top-caption").textContent = `${bookCaption} · ${chData.title}`;
    $("paged-columns").innerHTML =
      `<h2 class="paged-chapter-title">${escapeHtml(chData.title)}</h2>` +
      (paragraphsHtml || '<p class="muted-text">（本章无正文内容）</p>');
  }

  function updateScrollStreamControls() {
    const totalCh = Math.max(1, state.reader.chapters.length);
    const prevWrap = $("scroll-prev-loader");
    if (prevWrap) {
      prevWrap.classList.toggle("hidden", state.reader.minLoadedChapter <= 0);
    }
    const topHintEl = $("scroll-top-stream-hint");
    if (topHintEl && state.reader.minLoadedChapter > 0) {
      if (state.reader.loadingPrevChapter) {
        topHintEl.textContent = "正在自动加载上一章...";
      } else {
        topHintEl.textContent = `↑ 继续上滑自动连读第 ${state.reader.minLoadedChapter} / ${totalCh} 章`;
      }
    }
    const hintEl = $("scroll-stream-hint");
    if (hintEl) {
      if (state.reader.loadingNextChapter) {
        hintEl.textContent = "正在自动加载下一章...";
      } else if (state.reader.maxLoadedChapter >= totalCh - 1) {
        hintEl.textContent = "已加载至全书最后一章";
      } else {
        hintEl.textContent = `继续下滑自动连读第 ${state.reader.maxLoadedChapter + 2} / ${totalCh} 章`;
      }
    }
    $("btn-scroll-prev-chapter").disabled = state.reader.chapterIndex <= 0;
    $("btn-scroll-next-chapter").disabled = state.reader.chapterIndex >= totalCh - 1;
  }

  function ensureReaderStreamObserver() {
    if (state.reader.streamObserver || typeof IntersectionObserver === "undefined") return;
    const scroller = $("reader-scroll-container");
    const sentinel = $("scroll-bottom-sentinel");
    if (!scroller || !sentinel) return;

    state.reader.streamObserver = new IntersectionObserver(
      (entries) => {
        if (!state.reader.active || state.prefs.pageMode !== "scroll") return;
        for (const entry of entries) {
          if (entry.isIntersecting) {
            appendNextChapterInStream();
            break;
          }
        }
      },
      {
        root: scroller,
        rootMargin: "0px 0px 460px 0px",
      }
    );
    state.reader.streamObserver.observe(sentinel);
  }

  async function appendNextChapterInStream() {
    if (!state.reader.active || !state.reader.book || state.prefs.pageMode !== "scroll") return;
    if (state.reader.loadingNextChapter) return;

    const totalCh = Math.max(1, state.reader.chapters.length);
    const nextIdx = state.reader.maxLoadedChapter + 1;
    if (nextIdx >= totalCh) {
      updateScrollStreamControls();
      return;
    }

    const activeBookId = state.reader.book.id;
    state.reader.loadingNextChapter = true;
    updateScrollStreamControls();

    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const chData = await apiRequest(
        `/api/books/${activeBookId}/chapters/${nextIdx}?${params.toString()}`
      );
      if (!state.reader.active || !state.reader.book || state.reader.book.id !== activeBookId) return;
      if (state.reader.loadedChapters.has(chData.index)) return;

      const scroller = $("reader-scroll-container");
      const streamEl = $("reader-scroll-stream");
      streamEl.insertAdjacentHTML("beforeend", buildChapterBlockHtml(chData, true));
      state.reader.loadedChapters.set(chData.index, chData);
      state.reader.maxLoadedChapter = Math.max(state.reader.maxLoadedChapter, chData.index);

      // Trim oldest off-screen top chapters beyond MAX_STREAM_CHAPTERS to keep mobile DOM/RAM lightweight
      while (streamEl.children.length > MAX_STREAM_CHAPTERS) {
        const firstBlock = streamEl.firstElementChild;
        if (!firstBlock) break;
        const blockBottom = firstBlock.offsetTop + firstBlock.offsetHeight;
        if (blockBottom >= scroller.scrollTop - 260) {
          break;
        }
        const removedIdx = Number(firstBlock.dataset.chapterBlock);
        const beforeHeight = scroller.scrollHeight;
        firstBlock.remove();
        state.reader.loadedChapters.delete(removedIdx);
        const remainingFirst = streamEl.firstElementChild;
        if (remainingFirst) {
          state.reader.minLoadedChapter = Number(remainingFirst.dataset.chapterBlock);
        }
        const deltaH = beforeHeight - scroller.scrollHeight;
        if (deltaH > 0) {
          scroller.scrollTop = Math.max(0, scroller.scrollTop - deltaH);
        }
      }
    } catch (_err) {
      // Non-intrusive retry on next scroll
    } finally {
      state.reader.loadingNextChapter = false;
      updateScrollStreamControls();
    }
  }

  async function prependPrevChapterInStream(options = {}) {
    if (!state.reader.active || !state.reader.book || state.prefs.pageMode !== "scroll") return;
    if (state.reader.loadingPrevChapter || state.reader.minLoadedChapter <= 0) return;

    const nudgeUpPx = Number(options && options.nudgeUpPx) || 0;
    const prevIdx = state.reader.minLoadedChapter - 1;
    const activeBookId = state.reader.book.id;
    state.reader.loadingPrevChapter = true;
    updateScrollStreamControls();

    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const chData = await apiRequest(
        `/api/books/${activeBookId}/chapters/${prevIdx}?${params.toString()}`
      );
      if (!state.reader.active || !state.reader.book || state.reader.book.id !== activeBookId) return;
      if (state.reader.loadedChapters.has(chData.index)) return;

      const scroller = $("reader-scroll-container");
      const streamEl = $("reader-scroll-stream");
      const firstBlockBefore = streamEl.firstElementChild;
      const oldFirstOffset = firstBlockBefore ? firstBlockBefore.offsetTop : 0;
      const prevHeight = scroller.scrollHeight;
      const prevScrollTop = scroller.scrollTop;

      streamEl.insertAdjacentHTML("afterbegin", buildChapterBlockHtml(chData, false, true));
      state.reader.loadedChapters.set(chData.index, chData);
      state.reader.minLoadedChapter = chData.index;

      const deltaOffset = firstBlockBefore
        ? Math.max(0, firstBlockBefore.offsetTop - oldFirstOffset)
        : Math.max(0, scroller.scrollHeight - prevHeight);
      scroller.scrollTop = prevScrollTop + deltaOffset;

      // Trim off-screen bottom chapters beyond MAX_STREAM_CHAPTERS to keep mobile DOM lightweight
      while (streamEl.children.length > MAX_STREAM_CHAPTERS) {
        const lastBlock = streamEl.lastElementChild;
        if (!lastBlock) break;
        if (lastBlock.offsetTop <= scroller.scrollTop + scroller.clientHeight + 360) {
          break;
        }
        const removedIdx = Number(lastBlock.dataset.chapterBlock);
        lastBlock.remove();
        state.reader.loadedChapters.delete(removedIdx);
        const remainingLast = streamEl.lastElementChild;
        if (remainingLast) {
          state.reader.maxLoadedChapter = Number(remainingLast.dataset.chapterBlock);
        }
      }

      state.reader.lastPrependTime = Date.now();
      state.reader.lastKnownScrollTop = scroller.scrollTop;
      syncActiveChapterFromScroll();
      updateReaderStatusStrip();
      syncBookmarkToggleVisualState();

      if (nudgeUpPx > 0) {
        requestAnimationFrame(() => {
          if (!state.reader.active || state.prefs.pageMode !== "scroll") return;
          const targetTop = Math.max(0, scroller.scrollTop - nudgeUpPx);
          scroller.scrollTo({ top: targetTop, behavior: "smooth" });
        });
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      state.reader.loadingPrevChapter = false;
      updateScrollStreamControls();
    }
  }

  function getActiveScrollChapterBlock() {
    const scroller = $("reader-scroll-container");
    const streamEl = $("reader-scroll-stream");
    if (!scroller || !streamEl) return null;
    const blocks = streamEl.querySelectorAll(".chapter-block");
    if (!blocks.length) return null;

    const scrollerRect = scroller.getBoundingClientRect();
    const anchorY = scrollerRect.top + Math.min(140, scrollerRect.height * 0.28);
    let chosen = blocks[0];
    for (const blk of blocks) {
      const rect = blk.getBoundingClientRect();
      if (rect.top <= anchorY) {
        chosen = blk;
      } else {
        break;
      }
    }
    return chosen;
  }

  function syncActiveChapterFromScroll() {
    if (!state.reader.active || state.prefs.pageMode !== "scroll") return;
    const activeBlock = getActiveScrollChapterBlock();
    if (!activeBlock) return;

    const activeIdx = Number(activeBlock.dataset.chapterBlock);
    const chData = state.reader.loadedChapters.get(activeIdx);
    if (chData && activeIdx !== state.reader.chapterIndex) {
      state.reader.chapterIndex = activeIdx;
      state.reader.chapterData = chData;
      $("callout-book-title").textContent = formatReaderBookCaption();
      $("callout-chapter-title").textContent = chData.title;
      $("strip-chapter-name").textContent = chData.title;
      renderTocList();
      updateScrollStreamControls();
    }

    const scroller = $("reader-scroll-container");
    const distFromBottom = scroller.scrollHeight - (scroller.scrollTop + scroller.clientHeight);
    if (distFromBottom < 460) {
      appendNextChapterInStream();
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
      state.reader.loadedChapters.clear();
      state.reader.loadedChapters.set(chData.index, chData);
      state.reader.minLoadedChapter = chData.index;
      state.reader.maxLoadedChapter = chData.index;
      state.reader.loadingNextChapter = false;
      state.reader.loadingPrevChapter = false;

      $("reader-scroll-stream").innerHTML = buildChapterBlockHtml(chData, false);
      renderPagedChapterDom(chData);
      $("callout-book-title").textContent = formatReaderBookCaption();
      $("callout-chapter-title").textContent = chData.title;
      $("strip-chapter-name").textContent = chData.title;

      updateScrollStreamControls();
      renderTocList();
      updateCalloutProgressDock();
      ensureReaderStreamObserver();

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
          const blockEl = scroller.querySelector(`.chapter-block[data-chapter-block="${chData.index}"]`);
          if (typeof options.paragraphIndex === "number" && options.paragraphIndex > 0 && blockEl) {
            const pEl = blockEl.querySelector(`[data-p-idx="${options.paragraphIndex}"]`);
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
          state.reader.lastKnownScrollTop = scroller.scrollTop;
          updateReaderStatusStrip();
          syncBookmarkToggleVisualState();
          scheduleReadingProgressSave();

          if (scroller.scrollHeight - scroller.clientHeight < 420) {
            appendNextChapterInStream();
          }
        });
      }
    } catch (err) {
      showToast(err.message);
    }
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
    if (state.reader.loadedChapters.size <= 1) {
      const maxScroll = scroller.scrollHeight - scroller.clientHeight;
      if (maxScroll <= 0) return 0;
      return Math.max(0, Math.min(1, scroller.scrollTop / maxScroll));
    }

    const activeBlock =
      scroller.querySelector(`.chapter-block[data-chapter-block="${state.reader.chapterIndex}"]`) ||
      getActiveScrollChapterBlock();
    if (!activeBlock) return 0;

    const anchorOffset = Math.min(140, scroller.clientHeight * 0.28);
    const relScroll = scroller.scrollTop + anchorOffset - activeBlock.offsetTop;
    const blockH = Math.max(1, activeBlock.offsetHeight);
    return Math.max(0, Math.min(1, relScroll / blockH));
  }

  function getVisibleScrollParagraphRange() {
    const scroller = $("reader-scroll-container");
    const scrollerRect = scroller.getBoundingClientRect();
    const topEdge = scrollerRect.top + 28;
    const bottomEdge = scrollerRect.bottom - 36;
    const activeBlock =
      scroller.querySelector(`.chapter-block[data-chapter-block="${state.reader.chapterIndex}"]`) ||
      getActiveScrollChapterBlock();
    const scopeEl = activeBlock || scroller;
    const pNodes = scopeEl.querySelectorAll("[data-p-idx]");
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
    const activeBlock = scroller.querySelector(`.chapter-block[data-chapter-block="${chapIdx}"]`);
    if (activeBlock && activeBlock.offsetHeight <= scroller.clientHeight * 0.85 && state.reader.loadedChapters.size <= 1) {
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
      state.reader.authorFilter = "";
      state.reader.tagSearchQuery = "";
      if ($("input-reader-new-tag")) $("input-reader-new-tag").value = "";
      loadAuthors();
      renderReaderBookControls(true);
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

  function renderReaderAuthorControls(forceSyncInput = false) {
    const book = state.reader.book;
    if (!book) return;

    const authorInput = $("input-reader-author");
    const authorSelect = $("select-reader-author");
    const clearBtn = $("btn-reader-clear-author");
    const wrapEl = $("reader-existing-authors-wrap");
    const chipsEl = $("reader-existing-authors");
    if (!authorInput || !authorSelect || !clearBtn || !wrapEl || !chipsEl) return;

    const currentRawAuthor = (book.author || "").trim();
    const currentDisplayAuthor = (book.display_author || book.author || "").trim();
    const currentNorm = normalizeTagKeyClient(currentRawAuthor);

    if (forceSyncInput || document.activeElement !== authorInput) {
      authorInput.value = currentDisplayAuthor;
    }
    clearBtn.classList.toggle("hidden", !currentRawAuthor);

    const hasAuthors = state.authors.length > 0;
    authorSelect.classList.toggle("hidden", !hasAuthors);
    if (hasAuthors) {
      authorSelect.innerHTML =
        `<option value="">已有作者 (${state.authors.length})...</option>` +
        state.authors
          .map((a) => {
            const label = a.display_name || a.name;
            const isCurr =
              currentNorm !== "" &&
              (normalizeTagKeyClient(a.name) === currentNorm || normalizeTagKeyClient(label) === currentNorm);
            return `<option value="${escapeHtml(a.name)}" ${isCurr ? "selected" : ""}>${escapeHtml(label)} (${
              a.book_count
            })</option>`;
          })
          .join("");
    }

    if (!hasAuthors) {
      wrapEl.classList.add("hidden");
      chipsEl.innerHTML = "";
      return;
    }

    const filterKw = normalizeTagKeyClient(state.reader.authorFilter);
    const filteredAuthors = filterKw
      ? state.authors.filter(
          (a) =>
            normalizeTagKeyClient(a.name).includes(filterKw) ||
            normalizeTagKeyClient(a.display_name || "").includes(filterKw) ||
            (a.author_norm || "").includes(filterKw)
        )
      : state.authors;

    const visibleAuthors = filteredAuthors.slice(0, 16);
    if (!visibleAuthors.length) {
      wrapEl.classList.add("hidden");
      chipsEl.innerHTML = "";
      return;
    }

    wrapEl.classList.remove("hidden");
    chipsEl.innerHTML = visibleAuthors
      .map((a) => {
        const label = a.display_name || a.name;
        const isCurr =
          currentNorm !== "" &&
          (normalizeTagKeyClient(a.name) === currentNorm || normalizeTagKeyClient(label) === currentNorm);
        return `<button type="button" class="tag-chip ${isCurr ? "state-include" : ""}" data-pick-reader-author="${escapeHtml(
          a.name
        )}" title="点击将本书作者设为 ${escapeHtml(label)}">
          <span>${isCurr ? "✓ " : ""}${escapeHtml(label)}</span>
          <small style="opacity:0.68">(${a.book_count})</small>
        </button>`;
      })
      .join("");
  }

  async function saveReaderBookAuthor(nextAuthorRaw) {
    if (!state.reader.book) return;
    const cleaned = String(nextAuthorRaw ?? "").trim();
    try {
      const params = new URLSearchParams({
        simplified: String(isSimplifiedActive()),
        mode: activeOpenccMode(),
      });
      const res = await apiRequest(`/api/books/${state.reader.book.id}?${params.toString()}`, {
        method: "PATCH",
        body: { author: cleaned },
      });
      state.reader.authorFilter = "";
      syncUpdatedBookInState(res.book);
      refreshReaderBookHeaderCaptions();
      await loadAuthors();
      renderReaderAuthorControls(true);
      showToast(
        cleaned
          ? `作者已设为「${res.book.display_author || res.book.author}」`
          : "已清空当前书目作者"
      );
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderReaderQuickTagCandidates() {
    const book = state.reader.book;
    if (!book) return;
    const currentIds = new Set((book.tags || []).map((t) => t.id));
    const normKw = normalizeTagSearchKw(state.reader.tagSearchQuery);
    const labelEl = $("label-reader-recent-tags");
    if (labelEl) {
      labelEl.textContent = normKw ? "搜索匹配的已有标签（点击切换）：" : "常用 / 最近标签（点击切换）：";
    }

    const sourceList = normKw ? state.tags : state.recentSortedTags;
    const picked = [];
    const maxItems = normKw ? 28 : 20;
    for (let i = 0; i < sourceList.length && picked.length < maxItems; i += 1) {
      const t = sourceList[i];
      if (!normKw || tagMatchesQuery(t, normKw)) {
        picked.push(t);
      }
    }

    $("reader-recent-tags").innerHTML = picked.length
      ? picked
          .map((t) => {
            const attached = currentIds.has(t.id);
            return `<button type="button" class="tag-chip ${attached ? "state-include" : ""}" data-toggle-reader-tag="${t.id}">
              ${formatTagChipHtml(t, attached ? "✓ " : "+ ")}
            </button>`;
          })
          .join("")
      : normKw
        ? '<span class="c-label">未找到匹配已有标签，点击上方「+ 打标」可直接新建并关联</span>'
        : '<span class="c-label">暂无历史标签</span>';
  }

  function renderReaderBookControls(forceSyncAuthorInput = false) {
    const book = state.reader.book;
    if (!book) return;

    renderReaderAuthorControls(forceSyncAuthorInput);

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

    renderReaderQuickTagCandidates();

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
      loadAuthors();
    } else if (state.roam.active) {
      await Promise.all([loadTags(), loadAuthors()]);
      await fetchAndAppendRoamBatch(true);
    } else {
      await Promise.all([loadTags(), loadAuthors(), loadBooks()]);
    }
  }

  // =========================================================
  // Event Listeners Binding
  // =========================================================
  function bindEvents() {
    window.addEventListener("popstate", (e) => {
      const targetView = e.state && e.state.novelReaderView ? e.state.novelReaderView : "bookshelf";
      if (state.reader.active) {
        flushReadingProgressNow();
        state.reader.active = false;
        closeReaderCalloutMenu();
        $("reader-view").classList.add("hidden");
        if (targetView === "roam" && state.roam.items.length > 0) {
          state.roam.active = true;
          $("roam-view").classList.remove("hidden");
          applyVisualPrefs();
          return;
        }
        state.roam.active = false;
        $("roam-view").classList.add("hidden");
        $("bookshelf-view").classList.remove("hidden");
        applyVisualPrefs();
        refreshAllBookshelfData();
      } else if (state.roam.active && targetView !== "roam") {
        state.roam.active = false;
        $("roam-view").classList.add("hidden");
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
    $("btn-roam-simplified").addEventListener("click", toggleSimplifiedQuick);
    $("btn-callout-simplified").addEventListener("click", toggleSimplifiedQuick);

    // Random Roam View listeners
    $("btn-open-roam").addEventListener("click", openRoamView);
    $("btn-roam-back").addEventListener("click", closeRoamToBookshelf);
    $("btn-roam-empty-back").addEventListener("click", closeRoamToBookshelf);
    $("btn-roam-prev").addEventListener("click", () => snapRoamDelta(-1));
    $("btn-roam-next").addEventListener("click", () => snapRoamDelta(1));
    $("btn-roam-shuffle").addEventListener("click", () => fetchAndAppendRoamBatch(true));
    $("btn-roam-clear-filters").addEventListener("click", () => {
      $("btn-reset-filters").click();
      fetchAndAppendRoamBatch(true);
    });

    $("roam-feed").addEventListener(
      "scroll",
      () => {
        if (!state.roam.active || state.roam.loading || !state.roam.items.length) return;
        const feedEl = $("roam-feed");
        const slideH = Math.max(1, feedEl.clientHeight);
        const idx = Math.round(feedEl.scrollTop / slideH);
        state.roam.currentIndex = idx;
        if (idx >= state.roam.items.length - 2) {
          fetchAndAppendRoamBatch(false);
        }
      },
      { passive: true }
    );

    $("roam-feed").addEventListener("click", async (e) => {
      const readBtn = e.target.closest("[data-roam-open-reader]");
      if (readBtn) {
        openBookInReader(Number(readBtn.dataset.roamOpenReader), "roam");
        return;
      }

      const orgBtn = e.target.closest("[data-roam-toggle-org]");
      if (orgBtn) {
        toggleBookOrganized(Number(orgBtn.dataset.roamToggleOrg));
        return;
      }

      const favBtn = e.target.closest("[data-roam-toggle-fav]");
      if (favBtn) {
        toggleBookFavorite(Number(favBtn.dataset.roamToggleFav));
        return;
      }

      const editBtn = e.target.closest("[data-roam-edit-book]");
      if (editBtn) {
        openEditBookModal(Number(editBtn.dataset.roamEditBook));
        return;
      }

      const exclBtn = e.target.closest("[data-roam-exclude-book]");
      if (exclBtn) {
        openQuickExcludeModal(Number(exclBtn.dataset.roamExcludeBook));
        return;
      }

      const toggleTagBoxBtn = e.target.closest("[data-roam-toggle-tagbox]");
      if (toggleTagBoxBtn) {
        const bid = Number(toggleTagBoxBtn.dataset.roamToggleTagbox);
        const willExpand = !state.roamExpandedTagBooks.has(bid);
        if (willExpand) state.roamExpandedTagBooks.add(bid);
        else state.roamExpandedTagBooks.delete(bid);
        refreshSingleRoamCardDom(bid);
        if (willExpand) {
          const cardEl = $("roam-feed").querySelector(`.roam-card[data-roam-card="${bid}"]`);
          const inputEl = cardEl ? cardEl.querySelector(".roam-tag-inline-form input") : null;
          if (inputEl) inputEl.focus();
        }
        return;
      }

      const attachChip = e.target.closest("[data-roam-attach-tag]");
      if (attachChip) {
        const bid = Number(attachChip.dataset.roamBook);
        const tid = Number(attachChip.dataset.roamAttachTag);
        try {
          const res = await apiRequest(`/api/books/${bid}/tags`, {
            method: "POST",
            body: { tag_id: tid },
          });
          syncUpdatedBookInState(res.book);
          await loadTags();
          refreshSingleRoamCardDom(bid);
          showToast("标签已关联");
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      const detachChip = e.target.closest("[data-roam-detach-tag]");
      if (detachChip) {
        const bid = Number(detachChip.dataset.roamBook);
        const tid = Number(detachChip.dataset.roamDetachTag);
        try {
          const res = await apiRequest(`/api/books/${bid}/tags/${tid}`, {
            method: "DELETE",
          });
          syncUpdatedBookInState(res.book);
          await loadTags();
          refreshSingleRoamCardDom(bid);
        } catch (err) {
          showToast(err.message);
        }
      }
    });

    $("roam-feed").addEventListener("change", (e) => {
      const statusSel = e.target.closest("[data-roam-status]");
      if (statusSel) {
        statusSel.setAttribute("data-status-tone", statusSel.value);
        changeBookStatus(Number(statusSel.dataset.roamStatus), statusSel.value);
      }
    });

    $("roam-feed").addEventListener("submit", async (e) => {
      const form = e.target.closest("[data-roam-tag-form]");
      if (!form) return;
      e.preventDefault();
      const bid = Number(form.dataset.roamTagForm);
      const input = form.querySelector("input");
      const name = input ? input.value.trim() : "";
      if (!name || !bid) return;
      try {
        const res = await apiRequest(`/api/books/${bid}/tags`, {
          method: "POST",
          body: { name },
        });
        if (input) input.value = "";
        await loadTags();
        syncUpdatedBookInState(res.book);
        refreshSingleRoamCardDom(bid);
        showToast("标签已关联");
      } catch (err) {
        showToast(err.message);
      }
    });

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

    $("filter-unauthored-btn").addEventListener("click", () => {
      state.filters.unauthored = !state.filters.unauthored;
      if (state.filters.unauthored && state.filters.includeAuthors.size > 0) {
        state.filters.includeAuthors.clear();
        renderAuthorFilterBar();
      }
      $("filter-unauthored-btn").classList.toggle("active", state.filters.unauthored);
      state.page = 1;
      loadBooks();
    });

    $("filter-rating-select").addEventListener("change", (e) => {
      state.filters.minRating = Number(e.target.value) || 0;
      state.page = 1;
      loadBooks();
    });

    // Bookshelf inline Author Search & Windowed Author Filter List
    $("author-filter-search-input").addEventListener("input", (e) => {
      state.authorFilterQuery = e.target.value;
      state.authorBarLimit = AUTHOR_BAR_DEFAULT_LIMIT;
      renderAuthorFilterBar();
    });

    $("author-filter-search-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        const normKw = normalizeTagSearchKw(state.authorFilterQuery);
        if (!normKw) return;
        const { rest } = getFilteredBookshelfAuthors(normKw);
        if (rest.length > 0) {
          const topAuthor = rest[0];
          state.filters.excludeAuthors.delete(topAuthor.author_norm);
          state.filters.includeAuthors.add(topAuthor.author_norm);
          if (state.filters.unauthored) {
            state.filters.unauthored = false;
            $("filter-unauthored-btn").classList.remove("active");
          }
          state.authorFilterQuery = "";
          $("author-filter-search-input").value = "";
          renderAuthorFilterBar();
          state.page = 1;
          loadBooks();
        }
      }
    });

    $("author-filter-list").addEventListener("click", (e) => {
      const moreBtn = e.target.closest("[data-author-bar-more]");
      if (moreBtn) {
        state.authorBarLimit += AUTHOR_BAR_STEP;
        renderAuthorFilterBar();
        return;
      }
      const collapseBtn = e.target.closest("[data-author-bar-collapse]");
      if (collapseBtn) {
        state.authorBarLimit = AUTHOR_BAR_DEFAULT_LIMIT;
        renderAuthorFilterBar();
        return;
      }
      const chip = e.target.closest("[data-filter-author-norm]");
      if (!chip) return;
      const norm = chip.dataset.filterAuthorNorm;
      if (!norm) return;
      if (state.filters.includeAuthors.has(norm)) {
        state.filters.includeAuthors.delete(norm);
        state.filters.excludeAuthors.add(norm);
      } else if (state.filters.excludeAuthors.has(norm)) {
        state.filters.excludeAuthors.delete(norm);
      } else {
        state.filters.includeAuthors.add(norm);
        if (state.filters.unauthored) {
          state.filters.unauthored = false;
          $("filter-unauthored-btn").classList.remove("active");
        }
      }
      renderAuthorFilterBar();
      state.page = 1;
      loadBooks();
    });

    // Bookshelf inline Tag Search & Windowed Tag Filter List
    $("tag-filter-search-input").addEventListener("input", (e) => {
      state.tagFilterQuery = e.target.value;
      state.tagBarLimit = TAG_BAR_DEFAULT_LIMIT;
      renderTagFilterBar();
    });

    $("tag-filter-search-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        const normKw = normalizeTagSearchKw(state.tagFilterQuery);
        if (!normKw) return;
        const { rest } = getFilteredBookshelfTags(normKw);
        if (rest.length > 0) {
          const topTag = rest[0];
          state.filters.excludeTags.delete(topTag.id);
          state.filters.includeTags.add(topTag.id);
          state.tagFilterQuery = "";
          $("tag-filter-search-input").value = "";
          renderTagFilterBar();
          state.page = 1;
          loadBooks();
        }
      }
    });

    $("tag-filter-list").addEventListener("click", (e) => {
      const moreBtn = e.target.closest("[data-tag-bar-more]");
      if (moreBtn) {
        state.tagBarLimit += TAG_BAR_STEP;
        renderTagFilterBar();
        return;
      }
      const collapseBtn = e.target.closest("[data-tag-bar-collapse]");
      if (collapseBtn) {
        state.tagBarLimit = TAG_BAR_DEFAULT_LIMIT;
        renderTagFilterBar();
        return;
      }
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
      state.filters.unauthored = false;
      state.filters.minRating = 0;
      state.filters.includeAuthors.clear();
      state.filters.excludeAuthors.clear();
      state.authorFilterQuery = "";
      state.authorBarLimit = AUTHOR_BAR_DEFAULT_LIMIT;
      state.filters.includeTags.clear();
      state.filters.excludeTags.clear();
      state.tagFilterQuery = "";
      state.tagBarLimit = TAG_BAR_DEFAULT_LIMIT;

      $("search-input").value = "";
      $("author-filter-search-input").value = "";
      $("tag-filter-search-input").value = "";
      $("btn-clear-search").classList.add("hidden");
      $("filter-rating-select").value = "0";
      $("filter-favorite-btn").classList.remove("active");
      $("filter-untagged-btn").classList.remove("active");
      $("filter-unauthored-btn").classList.remove("active");
      document.querySelectorAll("#filter-organized-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el.dataset.organized === "all");
      });
      document.querySelectorAll("#filter-status-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el.dataset.status === "all");
      });
      document.querySelectorAll("#filter-ext-group .filter-pill").forEach((el) => {
        el.classList.toggle("active", el.dataset.ext === "all");
      });
      renderAuthorFilterBar();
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
        return;
      }

      const authorBtn = e.target.closest("[data-quick-filter-author]");
      if (authorBtn) {
        const authorLabel = (authorBtn.dataset.quickFilterAuthor || "").trim();
        const authorNorm = (authorBtn.dataset.quickFilterAuthorNorm || normalizeTagKeyClient(authorLabel)).trim();
        if (!authorNorm) return;
        state.filters.excludeAuthors.delete(authorNorm);
        state.filters.includeAuthors.add(authorNorm);
        if (state.filters.unauthored) {
          state.filters.unauthored = false;
          $("filter-unauthored-btn").classList.remove("active");
        }
        renderAuthorFilterBar();
        state.page = 1;
        loadBooks();
        showToast(`已按作者「${authorLabel || authorNorm}」筛选`);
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

    $("batch-new-tag-input").addEventListener("input", (e) => {
      state.batchTagQuery = e.target.value;
      state.batchTagLimit = MODAL_TAG_DEFAULT_LIMIT;
      renderBatchTagsPicker();
    });

    $("btn-batch-create-tag").addEventListener("click", async () => {
      const input = $("batch-new-tag-input");
      const name = input.value.trim();
      if (!name) return;
      try {
        const res = await apiRequest("/api/tags", { method: "POST", body: { name } });
        input.value = "";
        state.batchTagQuery = "";
        await loadTags();
        state.batchTagOps.set(res.tag.id, "add");
        renderBatchTagsPicker();
      } catch (err) {
        showToast(err.message);
      }
    });

    $("batch-tags-picker").addEventListener("click", (e) => {
      if (e.target.closest("[data-batch-tags-more]")) {
        state.batchTagLimit += MODAL_TAG_STEP;
        renderBatchTagsPicker();
        return;
      }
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

    // Tag Manager Modal (with Tag Search, Windowed Infinite Scroll, Duplicate Sync, Merge Target Filter & Unused Cleanup)
    $("btn-open-tag-manager").addEventListener("click", () => {
      state.mergeSourceTagIds.clear();
      state.similarTagsAnchorId = 0;
      state.similarTags = [];
      state.similarTagsLoading = false;
      state.tagManagerQuery = "";
      state.tagManagerSort = "popular";
      state.tagManagerLimit = TAG_MANAGER_STEP;
      state.mergeTargetQuery = "";
      state.tagAliasQuery = "";
      $("input-tag-manager-search").value = "";
      $("select-tag-manager-sort").value = "popular";
      $("input-merge-target-filter").value = "";
      if ($("input-alias-search")) $("input-alias-search").value = "";
      renderTagManagerModal();
      renderSimilarTagsBox();
      openModal("modal-tag-manager");
      loadDuplicateTagSyncStatus();
      loadTagAliases();
    });

    $("checkbox-dup-tag-sync").addEventListener("change", async (e) => {
      const nextEnabled = e.target.checked;
      try {
        const res = await apiRequest("/api/tags/duplicate-sync", {
          method: "POST",
          body: { enabled: nextEnabled, run_now: nextEnabled },
        });
        await loadDuplicateTagSyncStatus();
        if (nextEnabled && res.sync && res.sync.synced_books > 0) {
          await refreshAllBookshelfData();
          renderTagManagerModal();
          showToast(`已开启重名自动同步，并对齐了 ${res.sync.synced_books} 册变体书目标签`);
        } else {
          showToast(nextEnabled ? "已开启基本重名小说自动同步标签" : "已暂停基本重名小说自动同步标签");
        }
      } catch (err) {
        showToast(err.message);
      }
    });

    $("btn-run-dup-tag-sync").addEventListener("click", async () => {
      try {
        const res = await apiRequest("/api/tags/duplicate-sync", {
          method: "POST",
          body: { run_now: true },
        });
        const s = res.sync || {};
        await Promise.all([refreshAllBookshelfData(), loadDuplicateTagSyncStatus()]);
        renderTagManagerModal();
        if ((s.synced_books || 0) > 0) {
          showToast(
            `已同步 ${s.synced_books} 册重名/多版本小说（补齐标签 ${s.added_tag_links || 0} 条${
              s.filled_authors ? `，补齐作者 ${s.filled_authors} 册` : ""
            }）`,
            3200
          );
        } else {
          showToast(`已检查 ${s.duplicate_groups || 0} 组重名书目，标签均已对齐`);
        }
      } catch (err) {
        showToast(err.message);
      }
    });

    $("input-tag-manager-search").addEventListener("input", (e) => {
      state.tagManagerQuery = e.target.value;
      state.tagManagerLimit = TAG_MANAGER_STEP;
      renderTagManagerModal();
    });

    $("select-tag-manager-sort").addEventListener("change", (e) => {
      state.tagManagerSort = e.target.value;
      state.tagManagerLimit = TAG_MANAGER_STEP;
      renderTagManagerModal();
    });

    $("input-merge-target-filter").addEventListener("input", (e) => {
      state.mergeTargetQuery = e.target.value;
      updateTagMergeControls();
      loadSimilarTagsForMerge();
    });

    $("btn-clear-merge-sources").addEventListener("click", () => {
      state.mergeSourceTagIds.clear();
      renderTagManagerModal();
      loadSimilarTagsForMerge();
    });

    $("btn-select-visible-tags").addEventListener("click", () => {
      const filtered = getFilteredTagManagerItems();
      const targetId = Number($("select-merge-target").value) || 0;
      let addedCount = 0;
      for (let i = 0; i < filtered.length && addedCount < 50; i += 1) {
        if (filtered[i].id !== targetId) {
          state.mergeSourceTagIds.add(filtered[i].id);
          addedCount += 1;
        }
      }
      renderTagManagerModal();
      if (addedCount > 0) {
        showToast(`已勾选当前列表前 ${addedCount} 个标签作为合并源`);
      }
    });

    $("btn-purge-unused-tags").addEventListener("click", async () => {
      const zeroCount = state.tags.reduce((acc, t) => acc + ((t.book_count || 0) === 0 ? 1 : 0), 0);
      if (zeroCount === 0) {
        showToast("当前没有关联 0 册书目的空标签");
        return;
      }
      if (!window.confirm(`确定清理全部 ${zeroCount} 个未关联任何有效书目的空标签吗？（不影响原始小说文件）`)) {
        return;
      }
      try {
        const res = await apiRequest("/api/tags/unused", { method: "DELETE" });
        state.mergeSourceTagIds.clear();
        applyStatsToDom(res.stats);
        await Promise.all([loadTags(), loadBooks()]);
        renderTagManagerModal();
        showToast(`已清理 ${res.removed} 个空标签`);
      } catch (err) {
        showToast(err.message);
      }
    });

    $("tag-manager-list").addEventListener(
      "scroll",
      () => {
        const listEl = $("tag-manager-list");
        if (state.tagManagerLimit >= state.tagManagerFilteredTotal) return;
        if (listEl.scrollHeight - (listEl.scrollTop + listEl.clientHeight) < 160) {
          state.tagManagerLimit += TAG_MANAGER_STEP;
          renderTagManagerModal();
        }
      },
      { passive: true }
    );

    $("select-merge-target").addEventListener("change", () => {
      const targetId = Number($("select-merge-target").value) || 0;
      if (targetId > 0 && state.mergeSourceTagIds.has(targetId)) {
        state.mergeSourceTagIds.delete(targetId);
        renderTagManagerModal();
      } else {
        updateTagMergeControls();
      }
      loadSimilarTagsForMerge(targetId);
    });

    $("btn-use-anchor-as-target").addEventListener("click", () => {
      const anchorId = state.similarTagsAnchorId;
      if (!anchorId || !state.tagById.has(anchorId)) return;
      state.mergeSourceTagIds.delete(anchorId);
      state.mergeTargetQuery = "";
      $("input-merge-target-filter").value = "";
      renderTagManagerModal();
      $("select-merge-target").value = String(anchorId);
      updateTagMergeControls();
      renderSimilarTagsBox();
    });

    $("btn-select-all-similar").addEventListener("click", () => {
      const targetId = Number($("select-merge-target").value) || 0;
      const anchorId = state.similarTagsAnchorId;
      let added = 0;
      (state.similarTags || []).forEach((t) => {
        if (t.id !== targetId && t.id !== anchorId && state.tagById.has(t.id)) {
          if (!state.mergeSourceTagIds.has(t.id)) {
            state.mergeSourceTagIds.add(t.id);
            added += 1;
          }
        }
      });
      renderTagManagerModal();
      if (targetId > 0) {
        $("select-merge-target").value = String(targetId);
        updateTagMergeControls();
      }
      renderSimilarTagsBox();
      if (added > 0) {
        showToast(`已勾选 ${added} 个相近候选标签`);
      }
    });

    $("tag-similar-list").addEventListener("click", (e) => {
      const chip = e.target.closest("[data-toggle-similar-src]");
      if (!chip) return;
      const tid = Number(chip.dataset.toggleSimilarSrc);
      const prevTarget = Number($("select-merge-target").value) || 0;
      if (state.mergeSourceTagIds.has(tid)) {
        state.mergeSourceTagIds.delete(tid);
      } else {
        state.mergeSourceTagIds.add(tid);
      }
      renderTagManagerModal();
      if (prevTarget > 0 && prevTarget !== tid) {
        $("select-merge-target").value = String(prevTarget);
        updateTagMergeControls();
      }
      renderSimilarTagsBox();
    });

    $("btn-merge-tags").addEventListener("click", async () => {
      const sourceIds = Array.from(state.mergeSourceTagIds);
      const targetId = Number($("select-merge-target").value) || 0;
      if (!sourceIds.length || targetId <= 0) return;

      const targetTag = state.tagById.get(targetId);
      const targetName = targetTag ? targetTag.name : `#${targetId}`;
      if (
        !window.confirm(
          `确定将已选的 ${sourceIds.length} 个源标签合并到「${targetName}」吗？（所有关联书目将无损迁移并自动去重，同时保留合并映射记录，后续重新扫描不会再复原旧标签）`
        )
      ) {
        return;
      }

      try {
        const res = await apiRequest("/api/tags/merge", {
          method: "POST",
          body: {
            source_tag_ids: sourceIds,
            target_tag_id: targetId,
          },
        });
        sourceIds.forEach((sid) => {
          if (state.filters.includeTags.has(sid)) {
            state.filters.includeTags.delete(sid);
            state.filters.includeTags.add(targetId);
          }
          if (state.filters.excludeTags.has(sid)) {
            state.filters.excludeTags.delete(sid);
            if (!state.filters.includeTags.has(targetId)) {
              state.filters.excludeTags.add(targetId);
            }
          }
        });
        state.mergeSourceTagIds.clear();
        state.similarTagsAnchorId = 0;
        state.similarTags = [];
        await Promise.all([refreshAllBookshelfData(), loadTagAliases()]);
        renderTagManagerModal();
        renderSimilarTagsBox();
        showToast(
          `已合并 ${res.merged_source_ids.length} 个标签至「${res.target_tag.name}」（覆盖 ${res.affected_books} 册，已记录映射防复原）`
        );
      } catch (err) {
        showToast(err.message);
      }
    });

    let aliasSearchTimer = null;
    if ($("input-alias-search")) {
      $("input-alias-search").addEventListener("input", (e) => {
        state.tagAliasQuery = e.target.value;
        clearTimeout(aliasSearchTimer);
        aliasSearchTimer = setTimeout(() => {
          loadTagAliases();
        }, 180);
      });
    }

    if ($("tag-aliases-list")) {
      $("tag-aliases-list").addEventListener("click", async (e) => {
        const delBtn = e.target.closest("[data-delete-tag-alias]");
        if (!delBtn) return;
        const aliasId = Number(delBtn.dataset.deleteTagAlias);
        if (!window.confirm("确定移除该合并映射规则吗？（移除后，若后续扫描或手动输入该旧标签名，将允许其作为独立标签重新创建）")) {
          return;
        }
        try {
          await apiRequest(`/api/tags/aliases/${aliasId}`, { method: "DELETE" });
          await loadTagAliases();
          showToast("已移除该合并映射规则");
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    $("tag-manager-list").addEventListener("change", (e) => {
      const cb = e.target.closest("[data-merge-src-tag]");
      if (!cb) return;
      const tid = Number(cb.dataset.mergeSrcTag);
      if (cb.checked) state.mergeSourceTagIds.add(tid);
      else state.mergeSourceTagIds.delete(tid);
      updateTagMergeControls();
      const currTarget = Number($("select-merge-target").value) || 0;
      if (currTarget > 0) {
        renderSimilarTagsBox();
      } else {
        loadSimilarTagsForMerge(cb.checked ? tid : 0);
      }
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
        if (res.redirected_from) {
          showToast(`「${res.redirected_from}」已按合并记录映射至「${res.tag.name}」`);
        } else {
          showToast(existedBefore ? `已归一化匹配现有标签「${res.tag.name}」` : `标签「${res.tag.name}」已创建`);
        }
      } catch (err) {
        showToast(err.message);
      }
    });

    $("tag-manager-list").addEventListener("click", async (e) => {
      if (e.target.closest("[data-tag-mgr-more]")) {
        state.tagManagerLimit += TAG_MANAGER_STEP;
        renderTagManagerModal();
        return;
      }
      const simBtn = e.target.closest("[data-find-similar-tag]");
      if (simBtn) {
        const tid = Number(simBtn.dataset.findSimilarTag);
        if (!tid || !state.tagById.has(tid)) return;
        state.mergeSourceTagIds.delete(tid);
        state.mergeTargetQuery = "";
        $("input-merge-target-filter").value = "";
        renderTagManagerModal();
        $("select-merge-target").value = String(tid);
        updateTagMergeControls();
        await loadSimilarTagsForMerge(tid);
        const panelEl = $("tag-merge-panel");
        if (panelEl) {
          panelEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
        return;
      }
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
          await Promise.all([refreshAllBookshelfData(), loadTagAliases()]);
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
          state.mergeSourceTagIds.delete(tid);
          await refreshAllBookshelfData();
          renderTagManagerModal();
          showToast("标签已删除");
        } catch (err) {
          showToast(err.message);
        }
      }
    });

    // Edit Book Modal
    $("edit-book-quick-tag").addEventListener("input", (e) => {
      state.editTagQuery = e.target.value;
      state.editTagLimit = MODAL_TAG_DEFAULT_LIMIT;
      renderEditBookTagsPicker();
    });

    $("edit-book-tags-picker").addEventListener("click", (e) => {
      if (e.target.closest("[data-edit-tags-more]")) {
        state.editTagLimit += MODAL_TAG_STEP;
        renderEditBookTagsPicker();
        return;
      }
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
        state.editTagQuery = "";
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
        const refreshed = await apiRequest(
          `/api/books/${bookId}?simplified=${isSimplifiedActive()}&mode=${activeOpenccMode()}`
        );
        syncUpdatedBookInState(refreshed.book);
        await refreshAllBookshelfData();
        showToast("书目信息已保存");
      } catch (err) {
        showToast(err.message);
      }
    });

    // =========================================================
    // Reader Interactions: In-App Back, Continuous Scroll, Center-Tap, Bottom Drawer & Bookmark Toggle
    // =========================================================
    $("btn-reader-back").addEventListener("click", closeReaderToBookshelf);
    $("btn-reader-back-roam").addEventListener("click", closeReaderToRoam);
    $("btn-footer-back-shelf").addEventListener("click", closeReaderToBookshelf);
    $("btn-scroll-load-prev").addEventListener("click", () => prependPrevChapterInStream({ nudgeUpPx: 180 }));
    $("callout-dismiss-zone").addEventListener("click", closeReaderCalloutMenu);

    let lastScrollTime = 0;
    let scrollTouchOrigin = null;
    let scrollTouchMoved = false;
    let topPullAnchor = null;
    let topPullFired = false;

    const scrollerEl = $("reader-scroll-container");
    const canAutoPrependPrevChapter = () =>
      state.reader.active &&
      state.prefs.pageMode === "scroll" &&
      !state.reader.menuOpen &&
      state.reader.minLoadedChapter > 0 &&
      !state.reader.loadingPrevChapter &&
      Date.now() - (state.reader.lastPrependTime || 0) > 380;

    scrollerEl.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches && e.touches.length === 1) {
          const t = e.touches[0];
          scrollTouchOrigin = { x: t.clientX, y: t.clientY };
          scrollTouchMoved = false;
          topPullFired = false;
          topPullAnchor = scrollerEl.scrollTop <= 24 ? { x: t.clientX, y: t.clientY } : null;
        }
      },
      { passive: true }
    );

    scrollerEl.addEventListener(
      "touchmove",
      (e) => {
        if (!scrollTouchOrigin || !e.touches || !e.touches.length) return;
        const t = e.touches[0];
        const dx = Math.abs(t.clientX - scrollTouchOrigin.x);
        const dy = Math.abs(t.clientY - scrollTouchOrigin.y);
        if (dx > 14 || dy > 14) {
          scrollTouchMoved = true;
        }
        if (!topPullAnchor && scrollerEl.scrollTop <= 6) {
          topPullAnchor = { x: t.clientX, y: t.clientY };
        }
        if (topPullAnchor && !topPullFired && scrollerEl.scrollTop <= 24 && canAutoPrependPrevChapter()) {
          const pullDy = t.clientY - topPullAnchor.y;
          const pullDx = Math.abs(t.clientX - topPullAnchor.x);
          if (pullDy >= 42 && pullDy > pullDx * 1.15) {
            topPullFired = true;
            scrollTouchMoved = true;
            prependPrevChapterInStream({ nudgeUpPx: 180 });
          }
        }
      },
      { passive: true }
    );

    const clearTopPullGesture = () => {
      topPullAnchor = null;
      topPullFired = false;
    };
    scrollerEl.addEventListener("touchend", clearTopPullGesture, { passive: true });
    scrollerEl.addEventListener("touchcancel", clearTopPullGesture, { passive: true });

    scrollerEl.addEventListener(
      "wheel",
      (e) => {
        if (e.deltaY < -8 && scrollerEl.scrollTop <= 24 && canAutoPrependPrevChapter()) {
          prependPrevChapterInStream({ nudgeUpPx: 170 });
        }
      },
      { passive: true }
    );

    scrollerEl.addEventListener(
      "scroll",
      () => {
        lastScrollTime = Date.now();
        if (!state.reader.active || state.prefs.pageMode !== "scroll") return;
        const currTop = scrollerEl.scrollTop;
        const prevTop = state.reader.lastKnownScrollTop || 0;
        state.reader.lastKnownScrollTop = currTop;
        if (currTop < prevTop && currTop <= 140 && canAutoPrependPrevChapter()) {
          prependPrevChapterInStream({ nudgeUpPx: currTop <= 8 ? 120 : 0 });
        }
        syncActiveChapterFromScroll();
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
      if (e.target && ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;

      if (state.roam.active && !state.reader.active) {
        if (e.key === "ArrowDown" || e.key === "PageDown" || e.key === "j") {
          e.preventDefault();
          snapRoamDelta(1);
        } else if (e.key === "ArrowUp" || e.key === "PageUp" || e.key === "k") {
          e.preventDefault();
          snapRoamDelta(-1);
        } else if (e.key === "Escape") {
          closeRoamToBookshelf();
        }
        return;
      }

      if (!state.reader.active) return;

      if (e.key === "Escape") {
        if (state.reader.menuOpen) {
          closeReaderCalloutMenu();
          return;
        }
      }

      if (state.prefs.pageMode === "scroll" && !state.reader.menuOpen) {
        if ((e.key === "ArrowUp" || e.key === "PageUp") && scrollerEl.scrollTop <= 16 && canAutoPrependPrevChapter()) {
          e.preventDefault();
          prependPrevChapterInStream({ nudgeUpPx: 180 });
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

    $("form-reader-author").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.reader.book) return;
      await saveReaderBookAuthor($("input-reader-author").value);
    });

    $("input-reader-author").addEventListener("input", (e) => {
      state.reader.authorFilter = e.target.value;
      renderReaderAuthorControls(false);
    });

    $("select-reader-author").addEventListener("change", async (e) => {
      const picked = e.target.value;
      if (!picked || !state.reader.book) return;
      await saveReaderBookAuthor(picked);
    });

    $("btn-reader-clear-author").addEventListener("click", async () => {
      if (!state.reader.book) return;
      await saveReaderBookAuthor("");
    });

    $("reader-existing-authors").addEventListener("click", async (e) => {
      const chip = e.target.closest("[data-pick-reader-author]");
      if (!chip || !state.reader.book) return;
      await saveReaderBookAuthor(chip.dataset.pickReaderAuthor || "");
    });

    $("input-reader-new-tag").addEventListener("input", (e) => {
      state.reader.tagSearchQuery = e.target.value;
      renderReaderQuickTagCandidates();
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
        state.reader.tagSearchQuery = "";
        syncUpdatedBookInState(res.book);
        await loadTags();
        renderReaderBookControls();
        showToast(
          res.redirected_from ? `「${res.redirected_from}」已按合并记录映射关联` : "标签已关联"
        );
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
