"""FastAPI application entry point for novel_reader with non-blocking startup and exclusion rules."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import Settings, load_settings
from app.converter import to_simplified
from app.db import Database
from app.parser import BookParserService
from app.repository import BookRepository
from app.scanner import LibraryScanner


STATIC_DIR = Path(__file__).resolve().parent / "static"


class TagCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=48)
    color: str = Field(default="", max_length=24)


class TagUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=48)
    color: str | None = Field(default=None, max_length=24)


class TagMergeRequest(BaseModel):
    source_tag_ids: list[int] = Field(..., min_length=1)
    target_tag_id: int = Field(..., gt=0)


class DuplicateTagSyncRequest(BaseModel):
    enabled: bool | None = None
    run_now: bool = Field(default=True)


class ExcludeRuleCreateRequest(BaseModel):
    pattern: str = Field(..., min_length=1, max_length=200)
    rule_type: str = Field(default="auto", max_length=16)
    note: str = Field(default="", max_length=120)
    apply_now: bool = Field(default=True)
    purge: bool = Field(default=False)


class ExcludeRuleUpdateRequest(BaseModel):
    pattern: str | None = Field(default=None, max_length=200)
    rule_type: str | None = Field(default=None, max_length=16)
    note: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    apply_now: bool = Field(default=True)


class BookUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    author: str | None = Field(default=None, max_length=100)
    organized: bool | None = None
    reading_status: str | None = None
    rating: int | None = Field(default=None, ge=0, le=5)
    is_favorite: bool | None = None
    tag_ids: list[int] | None = None


class BookAttachTagRequest(BaseModel):
    tag_id: int | None = None
    name: str | None = Field(default=None, max_length=48)
    color: str = Field(default="", max_length=24)


class BatchBooksUpdateRequest(BaseModel):
    book_ids: list[int] = Field(..., min_length=1)
    organized: bool | None = None
    reading_status: str | None = None
    is_favorite: bool | None = None
    rating: int | None = Field(default=None, ge=0, le=5)
    add_tag_ids: list[int] | None = None
    remove_tag_ids: list[int] | None = None
    add_tag_names: list[str] | None = None
    remove_tag_names: list[str] | None = None


class ReadingProgressRequest(BaseModel):
    chapter_index: int = Field(default=0, ge=0)
    chapter_title: str = Field(default="", max_length=160)
    position_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    paragraph_index: int = Field(default=0, ge=0)
    overall_percent: float = Field(default=0.0, ge=0.0, le=100.0)


class BookmarkCreateRequest(BaseModel):
    chapter_index: int = Field(..., ge=0)
    chapter_title: str = Field(default="", max_length=160)
    paragraph_index: int = Field(default=0, ge=0)
    position_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    excerpt: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=200)


class BookmarkNoteUpdateRequest(BaseModel):
    note: str = Field(default="", max_length=200)


def _parse_csv_strs(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    return [p.strip() for p in raw.split(",") if p.strip()]


def _parse_author_list_strs(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    delim = "||" if "||" in raw else ","
    return [p.strip() for p in raw.split(delim) if p.strip()]


def _parse_csv_ints(raw: str) -> list[int]:
    if not raw or not raw.strip():
        return []
    out: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            val = int(part)
            if val > 0:
                out.append(val)
        except ValueError:
            continue
    return out


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    settings = custom_settings or load_settings()
    settings.novels_dir.mkdir(parents=True, exist_ok=True)
    settings.app_dir.mkdir(parents=True, exist_ok=True)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)

    db = Database(settings.db_path)
    repo = BookRepository(db)
    parser = BookParserService(
        db=db,
        novels_dir=settings.novels_dir,
        cache_dir=settings.cache_dir,
        filter_forum_lines=settings.filter_forum_lines,
    )
    scanner = LibraryScanner(db=db, novels_dir=settings.novels_dir, parser=parser)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_schema()
        if settings.scan_on_startup == "always":
            scanner.start_async_scan(force=False)
        elif settings.scan_on_startup == "auto" and repo.count_books() == 0:
            scanner.start_async_scan(force=False)
        elif settings.scan_on_startup == "sync":
            scanner.scan(force=False)
        yield

    application = FastAPI(
        title="novel_reader",
        description="轻量级本地小说/文档库管理与移动端护眼阅读器",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
    )

    application.state.settings = settings
    application.state.db = db
    application.state.repo = repo
    application.state.scanner = scanner
    application.state.parser = parser

    # --- API Routes ---

    @application.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": settings.app_version,
            "book_count": repo.count_books(),
            "scan_running": scanner.get_status()["running"],
        }

    @application.get("/api/library/stats")
    def library_stats() -> dict[str, Any]:
        return {
            "version": settings.app_version,
            **repo.get_library_stats(),
            "scan_status": scanner.get_status(),
        }

    @application.get("/api/library/folders")
    def library_folders() -> dict[str, Any]:
        return {"items": repo.list_library_folders(settings.novels_dir)}

    @application.get("/api/library/scan/status")
    def scan_status() -> dict[str, Any]:
        return {
            "scan_status": scanner.get_status(),
            "stats": repo.get_library_stats(),
        }

    @application.post("/api/library/scan")
    def scan_library(
        force: bool = Query(default=False),
        background: bool = Query(default=False),
    ) -> dict[str, Any]:
        if background:
            status_snapshot = scanner.start_async_scan(force=force)
            return {
                "accepted": True,
                "scan_status": status_snapshot,
                "stats": repo.get_library_stats(),
            }
        scan_result = scanner.scan(force=force)
        return {
            "accepted": False,
            "scan": scan_result,
            "scan_status": scanner.get_status(),
            "stats": repo.get_library_stats(),
        }

    @application.delete("/api/library/missing")
    def purge_missing() -> dict[str, Any]:
        removed = repo.purge_missing_books(cache_dir=settings.cache_dir)
        return {"removed": removed, "stats": repo.get_library_stats()}

    @application.delete("/api/library/empty")
    def purge_empty() -> dict[str, Any]:
        removed = repo.purge_empty_books(cache_dir=settings.cache_dir)
        return {"removed": removed, "stats": repo.get_library_stats()}

    # --- Selective Folder / File Exclusion Rule Routes ---

    @application.get("/api/exclusions")
    def list_exclusions() -> dict[str, Any]:
        return repo.list_exclude_rules()

    @application.post("/api/exclusions", status_code=201)
    def create_exclusion(req: ExcludeRuleCreateRequest) -> dict[str, Any]:
        try:
            result = repo.create_exclude_rule(
                pattern=req.pattern,
                rule_type=req.rule_type,
                note=req.note,
                apply_now=req.apply_now,
                purge=req.purge,
                cache_dir=settings.cache_dir,
            )
            return {**result, "stats": repo.get_library_stats()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.patch("/api/exclusions/{rule_id}")
    def update_exclusion(rule_id: int, req: ExcludeRuleUpdateRequest) -> dict[str, Any]:
        try:
            result = repo.update_exclude_rule(
                rule_id,
                pattern=req.pattern,
                rule_type=req.rule_type,
                note=req.note,
                enabled=req.enabled,
                apply_now=req.apply_now,
                cache_dir=settings.cache_dir,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if result is None:
            raise HTTPException(status_code=404, detail="排除规则不存在。")
        return {**result, "stats": repo.get_library_stats()}

    @application.delete("/api/exclusions/{rule_id}")
    def delete_exclusion(rule_id: int) -> dict[str, Any]:
        result = repo.delete_exclude_rule(rule_id, apply_now=True, cache_dir=settings.cache_dir)
        if result is None:
            raise HTTPException(status_code=404, detail="排除规则不存在。")
        return {**result, "stats": repo.get_library_stats()}

    @application.post("/api/exclusions/apply")
    def apply_exclusions(purge: bool = Query(default=False)) -> dict[str, Any]:
        applied = repo.apply_exclude_rules(purge=purge, cache_dir=settings.cache_dir)
        return {"applied": applied, "stats": repo.get_library_stats()}

    # --- Authors, Tags & Books Routes ---

    @application.get("/api/authors")
    def list_authors(
        q: str = Query(default=""),
        limit: int = Query(default=0, ge=0, le=5000),
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        items = repo.list_authors(q=q, simplified=simplified, opencc_mode=mode, limit=limit)
        return {"items": items, "total": len(items)}

    @application.get("/api/tags")
    def list_tags(
        q: str = Query(default=""),
        sort: str = Query(default="popular", pattern="^(popular|category|recent|name)$"),
        limit: int = Query(default=0, ge=0, le=5000),
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        items = repo.list_tags(q=q, simplified=simplified, opencc_mode=mode, sort=sort, limit=limit)
        return {"items": items, "total": len(items)}

    @application.delete("/api/tags/unused")
    def delete_unused_tags() -> dict[str, Any]:
        removed = repo.purge_unused_tags()
        return {"removed": removed, "stats": repo.get_library_stats()}

    @application.get("/api/tags/duplicate-sync")
    def get_duplicate_tag_sync_status() -> dict[str, Any]:
        return repo.get_duplicate_tag_sync_status()

    @application.post("/api/tags/duplicate-sync")
    def update_or_run_duplicate_tag_sync(req: DuplicateTagSyncRequest) -> dict[str, Any]:
        if not req.run_now and req.enabled is not None:
            new_enabled = repo.set_duplicate_tag_sync_enabled(req.enabled)
            status = repo.get_duplicate_tag_sync_status()
            return {"enabled": new_enabled, "sync": None, "status": status, "stats": repo.get_library_stats()}

        result = repo.run_duplicate_tag_sync(enabled=req.enabled)
        return {**result, "stats": repo.get_library_stats()}

    @application.get("/api/tags/aliases")
    def list_tag_aliases(
        q: str = Query(default=""),
        limit: int = Query(default=200, ge=1, le=500),
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        return repo.list_tag_aliases(q=q, limit=limit, simplified=simplified, opencc_mode=mode)

    @application.delete("/api/tags/aliases/{alias_id}")
    def delete_tag_alias(alias_id: int) -> dict[str, Any]:
        ok = repo.delete_tag_alias(alias_id)
        if not ok:
            raise HTTPException(status_code=404, detail="合并记录不存在。")
        return {"deleted": True, "stats": repo.get_library_stats()}

    @application.post("/api/tags", status_code=201)
    def create_tag(req: TagCreateRequest) -> dict[str, Any]:
        try:
            tag, redirected_from = repo.create_or_get_tag_with_meta(req.name, color=req.color)
            return {"tag": tag, "redirected_from": redirected_from}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/tags/merge")
    def merge_tags(req: TagMergeRequest) -> dict[str, Any]:
        try:
            result = repo.merge_tags(req.source_tag_ids, req.target_tag_id)
            return {**result, "stats": repo.get_library_stats()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.get("/api/tags/{tag_id}/similar")
    def get_similar_tags(
        tag_id: int,
        limit: int = Query(default=24, ge=1, le=80),
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        res = repo.find_similar_tags(tag_id, limit=limit, simplified=simplified, opencc_mode=mode)
        if res is None:
            raise HTTPException(status_code=404, detail="Tag 不存在。")
        return res

    @application.patch("/api/tags/{tag_id}")
    def update_tag(tag_id: int, req: TagUpdateRequest) -> dict[str, Any]:
        try:
            updated = repo.update_tag(tag_id, name=req.name, color=req.color)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Tag 不存在。")
        return {"tag": updated}

    @application.delete("/api/tags/{tag_id}")
    def delete_tag(tag_id: int) -> dict[str, Any]:
        ok = repo.delete_tag(tag_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Tag 不存在。")
        return {"deleted": True}

    @application.get("/api/books")
    def list_books(
        q: str = Query(default=""),
        organized: str = Query(default="all", pattern="^(all|true|false)$"),
        reading_status: str = Query(default="all", pattern="^(all|unread|reading|finished|dropped)$"),
        ext: str = Query(default="all"),
        favorite: bool = Query(default=False),
        untagged: bool = Query(default=False),
        unauthored: bool = Query(default=False),
        min_rating: int = Query(default=0, ge=0, le=5),
        include_authors: str = Query(default=""),
        exclude_authors: str = Query(default=""),
        include_tags: str = Query(default=""),
        exclude_tags: str = Query(default=""),
        include_tag_names: str = Query(default=""),
        exclude_tag_names: str = Query(default=""),
        include_missing: bool = Query(default=False),
        include_excluded: bool = Query(default=False),
        sort: str = Query(default="recent_read"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=48, ge=1, le=200),
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        return repo.query_books(
            q=q,
            organized=organized,
            reading_status=reading_status,
            ext=ext,
            favorite=favorite,
            untagged=untagged,
            unauthored=unauthored,
            min_rating=min_rating,
            include_authors=_parse_author_list_strs(include_authors),
            exclude_authors=_parse_author_list_strs(exclude_authors),
            include_tag_ids=_parse_csv_ints(include_tags),
            exclude_tag_ids=_parse_csv_ints(exclude_tags),
            include_tag_names=_parse_csv_strs(include_tag_names),
            exclude_tag_names=_parse_csv_strs(exclude_tag_names),
            include_missing=include_missing,
            include_excluded=include_excluded,
            sort=sort,
            page=page,
            page_size=page_size,
            simplified=simplified,
            opencc_mode=mode,
        )

    @application.post("/api/books/batch")
    def batch_update_books(req: BatchBooksUpdateRequest) -> dict[str, Any]:
        try:
            updated_count = repo.batch_update_books(req.book_ids, req.model_dump(exclude={"book_ids"}))
            return {"updated_count": updated_count, "stats": repo.get_library_stats()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.get("/api/books/roam")
    def roam_books(
        q: str = Query(default=""),
        organized: str = Query(default="all", pattern="^(all|true|false)$"),
        reading_status: str = Query(default="all", pattern="^(all|unread|reading|finished|dropped)$"),
        ext: str = Query(default="all"),
        favorite: bool = Query(default=False),
        untagged: bool = Query(default=False),
        unauthored: bool = Query(default=False),
        min_rating: int = Query(default=0, ge=0, le=5),
        include_authors: str = Query(default=""),
        exclude_authors: str = Query(default=""),
        include_tags: str = Query(default=""),
        exclude_tags: str = Query(default=""),
        include_tag_names: str = Query(default=""),
        exclude_tag_names: str = Query(default=""),
        exclude_ids: str = Query(default=""),
        limit: int = Query(default=6, ge=1, le=20),
        preview_chars: int = Query(default=1800, ge=120, le=4000),
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        roam_data = repo.roam_books(
            q=q,
            organized=organized,
            reading_status=reading_status,
            ext=ext,
            favorite=favorite,
            untagged=untagged,
            unauthored=unauthored,
            min_rating=min_rating,
            include_authors=_parse_author_list_strs(include_authors),
            exclude_authors=_parse_author_list_strs(exclude_authors),
            include_tag_ids=_parse_csv_ints(include_tags),
            exclude_tag_ids=_parse_csv_ints(exclude_tags),
            include_tag_names=_parse_csv_strs(include_tag_names),
            exclude_tag_names=_parse_csv_strs(exclude_tag_names),
            exclude_book_ids=_parse_csv_ints(exclude_ids),
            limit=limit,
            simplified=simplified,
            opencc_mode=mode,
        )

        enriched_items: list[dict[str, Any]] = []
        for item in roam_data["items"]:
            preview_info = parser.read_book_preview(
                int(item["id"]),
                str(item["rel_path"]),
                max_chars=preview_chars,
            )
            raw_paras = preview_info.get("paragraphs") or []
            preview_paras = [to_simplified(p, mode) for p in raw_paras] if simplified else raw_paras
            enriched_items.append(
                {
                    **item,
                    "preview_paragraphs": preview_paras,
                    "preview_text": "\n".join(preview_paras),
                    "char_estimate": int(preview_info.get("char_estimate") or 0),
                }
            )

        return {
            "pool_total": roam_data["pool_total"],
            "items": enriched_items,
        }

    @application.get("/api/books/{book_id}")
    def get_book(
        book_id: int,
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        book = repo.get_book(book_id, simplified=simplified, opencc_mode=mode)
        if not book:
            raise HTTPException(status_code=404, detail="书目不存在。")
        return {"book": book}

    @application.patch("/api/books/{book_id}")
    def patch_book(
        book_id: int,
        req: BookUpdateRequest,
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        payload = req.model_dump(exclude_unset=True)
        try:
            updated = repo.update_book(book_id, payload, simplified=simplified, opencc_mode=mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="书目不存在。")
        return {"book": updated}

    @application.post("/api/books/{book_id}/tags")
    def attach_book_tag(book_id: int, req: BookAttachTagRequest) -> dict[str, Any]:
        try:
            updated, redirected_from = repo.attach_tag_to_book_with_meta(
                book_id,
                tag_id=req.tag_id,
                tag_name=req.name,
                color=req.color,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="书目不存在。")
        return {"book": updated, "redirected_from": redirected_from}

    @application.delete("/api/books/{book_id}/tags/{tag_id}")
    def detach_book_tag(book_id: int, tag_id: int) -> dict[str, Any]:
        updated = repo.detach_tag_from_book(book_id, tag_id)
        if not updated:
            raise HTTPException(status_code=404, detail="书目不存在。")
        return {"book": updated}

    @application.get("/api/books/{book_id}/toc")
    def get_book_toc(
        book_id: int,
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        book = repo.get_book(book_id, simplified=simplified, opencc_mode=mode)
        if not book:
            raise HTTPException(status_code=404, detail="书目不存在。")

        try:
            index_data = parser.get_or_build_index(book_id, book["rel_path"])
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="源文件不存在，请重新扫描书库。") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        chapter_count = int(index_data["chapter_count"])
        book["chapter_count"] = chapter_count

        chapters = [
            {
                "index": int(ch["index"]),
                "title": to_simplified(ch["title"], mode) if simplified else ch["title"],
                "raw_title": ch["title"],
                "char_estimate": int(ch.get("char_estimate", 0)),
            }
            for ch in index_data["chapters"]
        ]
        bookmarks = repo.list_bookmarks(book_id, simplified=simplified, opencc_mode=mode)

        return {
            "book": book,
            "chapter_count": chapter_count,
            "encoding": index_data.get("encoding", "utf-8"),
            "chapters": chapters,
            "bookmarks": bookmarks,
        }

    @application.get("/api/books/{book_id}/chapters/{chapter_index}")
    def get_book_chapter(
        book_id: int,
        chapter_index: int,
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        book = repo.get_book(book_id, simplified=simplified, opencc_mode=mode)
        if not book:
            raise HTTPException(status_code=404, detail="书目不存在。")

        try:
            meta, paragraphs = parser.read_chapter_paragraphs(book_id, book["rel_path"], chapter_index)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="源文件不存在，请重新扫描书库。") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        title = to_simplified(meta["title"], mode) if simplified else meta["title"]
        converted_paragraphs = [to_simplified(p, mode) for p in paragraphs] if simplified else paragraphs

        return {
            "book_id": book_id,
            "index": meta["index"],
            "raw_title": meta["title"],
            "title": title,
            "chapter_count": meta["chapter_count"],
            "simplified": simplified,
            "paragraphs": converted_paragraphs,
        }

    @application.put("/api/books/{book_id}/progress")
    def put_reading_progress(book_id: int, req: ReadingProgressRequest) -> dict[str, Any]:
        saved = repo.save_reading_progress(
            book_id,
            chapter_index=req.chapter_index,
            chapter_title=req.chapter_title,
            position_ratio=req.position_ratio,
            paragraph_index=req.paragraph_index,
            overall_percent=req.overall_percent,
        )
        if not saved:
            raise HTTPException(status_code=404, detail="书目不存在。")
        return {"progress": saved}

    @application.get("/api/books/{book_id}/bookmarks")
    def get_bookmarks(
        book_id: int,
        simplified: bool = Query(default=False),
        mode: str = Query(default=settings.opencc_mode),
    ) -> dict[str, Any]:
        return {"items": repo.list_bookmarks(book_id, simplified=simplified, opencc_mode=mode)}

    @application.post("/api/books/{book_id}/bookmarks", status_code=201)
    def add_bookmark(book_id: int, req: BookmarkCreateRequest) -> dict[str, Any]:
        bm = repo.create_bookmark(
            book_id,
            chapter_index=req.chapter_index,
            chapter_title=req.chapter_title,
            paragraph_index=req.paragraph_index,
            position_ratio=req.position_ratio,
            excerpt=req.excerpt,
            note=req.note,
        )
        if not bm:
            raise HTTPException(status_code=404, detail="书目不存在。")
        return {"bookmark": bm}

    @application.patch("/api/books/{book_id}/bookmarks/{bookmark_id}")
    def edit_bookmark(book_id: int, bookmark_id: int, req: BookmarkNoteUpdateRequest) -> dict[str, Any]:
        bm = repo.update_bookmark_note(book_id, bookmark_id, req.note)
        if not bm:
            raise HTTPException(status_code=404, detail="书签不存在。")
        return {"bookmark": bm}

    @application.delete("/api/books/{book_id}/bookmarks/{bookmark_id}")
    def remove_bookmark(book_id: int, bookmark_id: int) -> dict[str, Any]:
        ok = repo.delete_bookmark(book_id, bookmark_id)
        if not ok:
            raise HTTPException(status_code=404, detail="书签不存在。")
        return {"deleted": True}

    # --- Local Zero-CDN PWA & Static Assets ---

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/manifest.json", include_in_schema=False)
    def pwa_manifest() -> FileResponse:
        return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")

    @application.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @application.get("/", include_in_schema=False)
    def index_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")

    return application


app = create_app()
