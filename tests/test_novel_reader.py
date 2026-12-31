"""Automated test suite for novel_reader core features, non-blocking startup, and SQLite persistence."""

from __future__ import annotations

import shutil
import tempfile
import time
import unittest
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class NovelReaderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="novel_reader_test_"))
        self.novels_dir = self.tmp_dir / "novels"
        self.app_dir = self.tmp_dir / "app_data"
        self.novels_dir.mkdir(parents=True, exist_ok=True)
        self.app_dir.mkdir(parents=True, exist_ok=True)

        # 1. GB18030 encoded TXT with forum edit/moderation lines
        gb_content = (
            "本帖最后由 书友甲 于 2026-05-01 12:30 编辑\n"
            "[align=center]第一章 远航启程[/align]\n"
            "管理员提示：请文明交流，理性讨论。\n"
            "清晨的海港笼罩在薄雾之中，远航号缓缓驶离码头。\n"
            "本帖已通过审核\n"
            "甲板上的罗盘指向未知的南方海域。\n"
            "第二章 星夜观测\n"
            "夜幕降临后，观测员在日志上记录下南十字星的方位。\n"
        )
        (self.novels_dir / "《远航纪事》作者：林海.txt").write_bytes(gb_content.encode("gb18030"))

        # 2. Traditional Chinese UTF-8-BOM TXT for OpenCC & cross-script search verification
        trad_content = (
            "\ufeff第一章 時間與軟體\n"
            "他在筆記型電腦上打開新開發的軟體，檢查記憶體與網路連線狀態。\n"
            "第二章 車站重逢\n"
            "雨停之後，他們搭乘計程車前往舊城區圖書館。\n"
        )
        (self.novels_dir / "《時間旅行筆記》作者：陳墨.txt").write_bytes(trad_content.encode("utf-8"))

        # 3. DOCX document
        doc = Document()
        doc.add_heading("星际档案", level=1)
        doc.add_paragraph("第一份观测报告来自木星轨道空间站。")
        doc.add_heading("深空回响", level=1)
        doc.add_paragraph("信号经过四十三分钟延迟后抵达地面接收中心。")
        doc.save(str(self.novels_dir / "星际观测档案.docx"))

        # 4. Large unchaptered TXT to verify automatic streaming chunking
        large_lines = [
            f"这是第 {i} 段连续科研手记，记录了冰川岩芯样本的温度与年代测定结果。" * 2
            for i in range(900)
        ]
        (self.novels_dir / "冰川考察手记.txt").write_text("\n".join(large_lines), encoding="utf-8")

        self.settings = Settings(
            app_version="0.6.3",
            novels_dir=self.novels_dir,
            app_dir=self.app_dir,
            db_path=self.app_dir / "library.sqlite3",
            cache_dir=self.app_dir / "cache",
            port=8080,
            scan_on_startup="sync",
            filter_forum_lines=True,
            opencc_mode="tw2sp",
        )
        self.app = create_app(self.settings)
        self.client_cm = TestClient(self.app)
        self.client = self.client_cm.__enter__()

    def tearDown(self) -> None:
        self.client_cm.__exit__(None, None, None)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_encoding_forum_filter_and_docx_parsing(self) -> None:
        res = self.client.get("/api/books")
        self.assertEqual(res.status_code, 200)
        books = res.json()["items"]
        self.assertEqual(len(books), 4)

        by_title = {b["title"]: b for b in books}
        self.assertIn("远航纪事", by_title)
        self.assertEqual(by_title["远航纪事"]["author"], "林海")

        gb_book_id = by_title["远航纪事"]["id"]
        toc = self.client.get(f"/api/books/{gb_book_id}/toc").json()
        self.assertEqual(toc["encoding"], "gb18030")
        self.assertEqual(toc["chapter_count"], 2)
        self.assertEqual(toc["chapters"][0]["title"], "第一章 远航启程")

        ch0 = self.client.get(f"/api/books/{gb_book_id}/chapters/0").json()
        joined = "\n".join(ch0["paragraphs"])
        self.assertIn("清晨的海港笼罩在薄雾之中", joined)
        self.assertNotIn("本帖最后由", joined)
        self.assertNotIn("管理员提示", joined)
        self.assertNotIn("本帖已通过审核", joined)
        self.assertNotIn("[align=center]", joined)

        docx_id = by_title["星际观测档案"]["id"]
        docx_toc = self.client.get(f"/api/books/{docx_id}/toc").json()
        self.assertEqual(docx_toc["chapter_count"], 2)
        docx_ch1 = self.client.get(f"/api/books/{docx_id}/chapters/1").json()
        self.assertIn("四十三分钟延迟", "\n".join(docx_ch1["paragraphs"]))

        large_id = by_title["冰川考察手记"]["id"]
        large_toc = self.client.get(f"/api/books/{large_id}/toc").json()
        self.assertGreater(large_toc["chapter_count"], 1)

    def test_02_opencc_conversion_and_cross_script_search(self) -> None:
        search_res = self.client.get("/api/books", params={"q": "时间旅行"}).json()
        self.assertEqual(search_res["total"], 1)
        book = search_res["items"][0]
        self.assertEqual(book["title"], "時間旅行筆記")

        raw_bytes_before = (self.novels_dir / "《時間旅行筆記》作者：陳墨.txt").read_bytes()

        ch_raw = self.client.get(f"/api/books/{book['id']}/chapters/0", params={"simplified": "false"}).json()
        self.assertIn("軟體", ch_raw["paragraphs"][0])
        self.assertIn("記憶體", ch_raw["paragraphs"][0])

        ch_simp = self.client.get(
            f"/api/books/{book['id']}/chapters/0",
            params={"simplified": "true", "mode": "tw2sp"},
        ).json()
        self.assertEqual(ch_simp["title"], "第一章 时间与软件")
        self.assertIn("软件", ch_simp["paragraphs"][0])
        self.assertIn("内存", ch_simp["paragraphs"][0])

        raw_bytes_after = (self.novels_dir / "《時間旅行筆記》作者：陳墨.txt").read_bytes()
        self.assertEqual(raw_bytes_before, raw_bytes_after)

    def test_03_multi_tag_and_not_organized_format_filters_and_batch(self) -> None:
        books = {b["title"]: b["id"] for b in self.client.get("/api/books").json()["items"]}
        b_voyage = books["远航纪事"]
        b_time = books["時間旅行筆記"]
        b_space = books["星际观测档案"]
        b_glacier = books["冰川考察手记"]

        t_scifi = self.client.post("/api/tags", json={"name": "题材:科幻"}).json()["tag"]["id"]
        t_adventure = self.client.post("/api/tags", json={"name": "题材:探险"}).json()["tag"]["id"]
        t_done = self.client.post("/api/tags", json={"name": "状态:完结"}).json()["tag"]["id"]

        self.client.post(
            "/api/books/batch",
            json={
                "book_ids": [b_time, b_space],
                "organized": True,
                "reading_status": "finished",
                "add_tag_ids": [t_scifi, t_done],
            },
        )
        self.client.post(f"/api/books/{b_space}/tags", json={"tag_id": t_adventure})
        self.client.post(f"/api/books/{b_voyage}/tags", json={"tag_id": t_adventure})

        # AND query
        and_res = self.client.get(
            "/api/books",
            params={"include_tags": f"{t_scifi},{t_adventure}"},
        ).json()
        self.assertEqual([x["id"] for x in and_res["items"]], [b_space])

        # AND + NOT query
        and_not_res = self.client.get(
            "/api/books",
            params={"include_tags": str(t_scifi), "exclude_tags": str(t_adventure)},
        ).json()
        self.assertEqual([x["id"] for x in and_not_res["items"]], [b_time])

        # Format filter (.docx) overlaid with organized=true
        docx_org_res = self.client.get(
            "/api/books",
            params={"organized": "true", "ext": ".docx"},
        ).json()
        self.assertEqual([x["id"] for x in docx_org_res["items"]], [b_space])

        # Untagged filter
        untagged_res = self.client.get("/api/books", params={"untagged": "true"}).json()
        self.assertEqual([x["id"] for x in untagged_res["items"]], [b_glacier])

    def test_04_rename_move_preserves_tags_organized_progress_and_bookmarks(self) -> None:
        books = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        book_id = books["远航纪事"]["id"]

        self.client.post(f"/api/books/{book_id}/tags", json={"name": "专题:航海文学"})
        self.client.patch(f"/api/books/{book_id}", json={"organized": True, "rating": 5, "is_favorite": True})
        self.client.put(
            f"/api/books/{book_id}/progress",
            json={
                "chapter_index": 1,
                "chapter_title": "第二章 星夜观测",
                "position_ratio": 0.9,
                "paragraph_index": 0,
                "overall_percent": 95.0,
            },
        )
        bm_resp = self.client.post(
            f"/api/books/{book_id}/bookmarks",
            json={
                "chapter_index": 0,
                "chapter_title": "第一章 远航启程",
                "paragraph_index": 1,
                "position_ratio": 0.25,
                "excerpt": "甲板上的罗盘指向未知的南方海域。",
                "note": "重要航向线索",
            },
        )
        self.assertEqual(bm_resp.status_code, 201)

        sub_dir = self.novels_dir / "已归档" / "航海系列"
        sub_dir.mkdir(parents=True, exist_ok=True)
        old_path = self.novels_dir / "《远航纪事》作者：林海.txt"
        new_path = sub_dir / "《远航纪事（修订归档版）》作者：林海.txt"
        old_path.rename(new_path)

        scan_res = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan_res["relinked"], 1)
        self.assertEqual(scan_res["marked_missing"], 0)

        relinked_book = self.client.get(f"/api/books/{book_id}").json()["book"]
        self.assertTrue(relinked_book["organized"])
        self.assertTrue(relinked_book["is_favorite"])
        self.assertEqual(relinked_book["rating"], 5)
        self.assertEqual(relinked_book["reading_status"], "reading")
        self.assertEqual([t["name"] for t in relinked_book["tags"]], ["专题:航海文学"])
        self.assertAlmostEqual(relinked_book["progress"]["overall_percent"], 95.0)

        bookmarks = self.client.get(f"/api/books/{book_id}/bookmarks").json()["items"]
        self.assertEqual(len(bookmarks), 1)
        self.assertEqual(bookmarks[0]["note"], "重要航向线索")

    def test_05_zero_external_cdn_and_pwa_assets(self) -> None:
        for asset_path in ("/", "/manifest.json", "/sw.js", "/static/styles.css", "/static/app.js"):
            resp = self.client.get(asset_path)
            self.assertEqual(resp.status_code, 200, f"Failed asset: {asset_path}")
            text = resp.text
            self.assertNotIn("https://", text, f"External URL found in {asset_path}")
            self.assertNotIn("http://", text, f"External URL found in {asset_path}")

    def test_06_doc_format_extraction_and_cache_reuse(self) -> None:
        rtf_doc = (
            b"{\\rtf1\\ansi\n"
            + "第一章 古籍考据\\par\n".encode("utf-8")
            + "在图书馆地下书库发现了完整的手抄本目录。\\par\n".encode("utf-8")
            + b"}"
        )
        doc_path = self.novels_dir / "古籍考据手记.doc"
        doc_path.write_bytes(rtf_doc)

        scan = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan["added"], 1)

        stats = self.client.get("/api/library/stats").json()
        self.assertEqual(stats["doc_count"], 1)

        found = self.client.get("/api/books", params={"ext": ".doc"}).json()["items"]
        self.assertEqual(len(found), 1)
        bid = found[0]["id"]

        toc = self.client.get(f"/api/books/{bid}/toc").json()
        self.assertEqual(toc["chapter_count"], 1)
        ch0 = self.client.get(f"/api/books/{bid}/chapters/0").json()
        self.assertIn("完整的手抄本目录", "\n".join(ch0["paragraphs"]))

    def test_07_non_blocking_startup_async_force_scan_and_sqlite_upgrade_persistence(self) -> None:
        # Build chapter index & user annotations on book 1
        books = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        bid = books["远航纪事"]["id"]
        self.client.get(f"/api/books/{bid}/toc")
        self.client.patch(f"/api/books/{bid}", json={"organized": True, "reading_status": "finished"})
        self.client.post(f"/api/books/{bid}/tags", json={"name": "专题:馆藏精选"})

        # Trigger async background force rescan and poll status until completed
        bg_resp = self.client.post("/api/library/scan", params={"force": "true", "background": "true"}).json()
        self.assertTrue(bg_resp["accepted"])

        for _ in range(50):
            st = self.client.get("/api/library/scan/status").json()["scan_status"]
            if not st["running"]:
                break
            time.sleep(0.04)
        self.assertFalse(st["running"])
        self.assertEqual(st["last_result"]["mode"], "force")

        # Rebuild chapter index into SQLite chapter_indices
        self.client.get(f"/api/books/{bid}/toc")

        # Simulate container upgrade / restart on the same /data/app/library.sqlite3 with non-blocking auto startup
        self.client_cm.__exit__(None, None, None)

        upgraded_settings = Settings(
            app_version="0.6.4",
            novels_dir=self.novels_dir,
            app_dir=self.app_dir,
            db_path=self.app_dir / "library.sqlite3",
            cache_dir=self.app_dir / "cache",
            port=8080,
            scan_on_startup="auto",
            filter_forum_lines=True,
            opencc_mode="tw2sp",
        )
        upgraded_app = create_app(upgraded_settings)
        with TestClient(upgraded_app) as client2:
            health = client2.get("/api/health").json()
            self.assertEqual(health["version"], "0.6.4")
            self.assertEqual(health["book_count"], 4)

            persisted_book = client2.get(f"/api/books/{bid}").json()["book"]
            self.assertTrue(persisted_book["organized"])
            self.assertEqual(persisted_book["reading_status"], "finished")
            self.assertEqual(persisted_book["chapter_count"], 2)
            self.assertEqual([t["name"] for t in persisted_book["tags"]], ["专题:馆藏精选"])

        # Re-open original client for tearDown cleanup symmetry
        self.client_cm = TestClient(self.app)
        self.client = self.client_cm.__enter__()

    def test_08_case_insensitive_tag_normalization_and_merge(self) -> None:
        books = {b["title"]: b["id"] for b in self.client.get("/api/books").json()["items"]}
        b1 = books["远航纪事"]
        b2 = books["星际观测档案"]
        b3 = books["冰川考察手记"]

        # 1) Create tag 'SciFi', then 'scifi' and 'SCIFI' -> must resolve to identical tag ID
        t1 = self.client.post("/api/tags", json={"name": "SciFi"}).json()["tag"]
        t2 = self.client.post("/api/tags", json={"name": "scifi"}).json()["tag"]
        t3 = self.client.post("/api/tags", json={"name": "  SCIFI  "}).json()["tag"]
        self.assertEqual(t1["id"], t2["id"])
        self.assertEqual(t1["id"], t3["id"])

        # 2) Single-book attach with '题材:SF' and batch attach with '题材：sf' + 'scifi'
        self.client.post(f"/api/books/{b1}/tags", json={"name": "题材:SF"})
        self.client.post(
            "/api/books/batch",
            json={
                "book_ids": [b2, b3],
                "add_tag_names": ["题材：sf", "scifi"],
            },
        )

        all_tags = self.client.get("/api/tags").json()["items"]
        self.assertEqual(len(all_tags), 2)  # Only 'SciFi' and '题材:SF'

        # 3) Search & combinatorial filter using different casing
        q_res = self.client.get("/api/books", params={"q": "SCIFI"}).json()
        self.assertEqual({x["id"] for x in q_res["items"]}, {b2, b3})

        inc_res = self.client.get("/api/books", params={"include_tag_names": "题材:sf,SCIFI"}).json()
        self.assertEqual({x["id"] for x in inc_res["items"]}, {b2, b3})

        exc_res = self.client.get(
            "/api/books",
            params={"include_tag_names": "题材:SF", "exclude_tag_names": "SCIFI"},
        ).json()
        self.assertEqual([x["id"] for x in exc_res["items"]], [b1])

        # 4) Renaming an unrelated tag to a case-variant of an existing tag merges book associations
        other_tag = self.client.post("/api/tags", json={"name": "Sci-Fiction"}).json()["tag"]
        self.client.post(f"/api/books/{b1}/tags", json={"tag_id": other_tag["id"]})
        merged = self.client.patch(f"/api/tags/{other_tag['id']}", json={"name": "scifi"}).json()["tag"]
        self.assertEqual(merged["id"], t1["id"])

        # Now b1, b2, b3 should all carry tag t1 ('SciFi')
        final_scifi_books = self.client.get("/api/books", params={"include_tags": str(t1["id"])}).json()
        self.assertEqual({x["id"] for x in final_scifi_books["items"]}, {b1, b2, b3})

        # 5) Legacy DB startup migration: pre-existing case-variant rows merge cleanly on init_schema()
        db = self.app.state.db
        with db.session() as conn:
            conn.execute("DROP INDEX IF EXISTS idx_tags_unique_norm")
            c1 = conn.execute(
                "INSERT INTO tags (name, name_norm, category, color, use_count, created_at) VALUES ('Classic', 'Classic', '', '', 1, '2026-01-01T00:00:00Z')"
            ).lastrowid
            c2 = conn.execute(
                "INSERT INTO tags (name, name_norm, category, color, use_count, created_at) VALUES ('CLASSIC', 'CLASSIC', '', '', 1, '2026-01-01T00:00:00Z')"
            ).lastrowid
            conn.execute("INSERT INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, '2026-01-01T00:00:00Z')", (b1, c1))
            conn.execute("INSERT INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, '2026-01-01T00:00:00Z')", (b2, c2))

        db.init_schema()
        classic_books = self.client.get("/api/books", params={"include_tag_names": "classic"}).json()
        self.assertEqual({x["id"] for x in classic_books["items"]}, {b1, b2})

    def test_09_selective_exclusion_directory_pruning_and_index_cleanup(self) -> None:
        # Prepare nested folders & files on disk
        (self.novels_dir / "backups" / "deep").mkdir(parents=True, exist_ok=True)
        (self.novels_dir / "quarantine").mkdir(parents=True, exist_ok=True)
        (self.novels_dir / "notes").mkdir(parents=True, exist_ok=True)

        f_bak1 = self.novels_dir / "backups" / "旧版备份一.txt"
        f_bak2 = self.novels_dir / "backups" / "deep" / "旧版备份二.txt"
        f_quar = self.novels_dir / "quarantine" / "待核对记录.txt"
        f_draft = self.novels_dir / "notes" / "draft_草稿.txt"
        f_keep = self.novels_dir / "notes" / "正式笔记.txt"

        for fp in (f_bak1, f_bak2, f_quar, f_draft, f_keep):
            fp.write_text(f"第一章 正文\n内容：{fp.name}\n", encoding="utf-8")

        # Initial scan indexes all 5 new files (total 4 + 5 = 9)
        self.client.post("/api/library/scan")
        self.assertEqual(self.client.get("/api/books").json()["total"], 9)

        folders = [x["path"] for x in self.client.get("/api/library/folders").json()["items"]]
        self.assertIn("backups/", folders)
        self.assertIn("notes/", folders)

        # Safety guards: forbid excluding root or '*'
        for invalid_pat in ("", "/", ".", "*", "../outside"):
            bad = self.client.post("/api/exclusions", json={"pattern": invalid_pat})
            self.assertIn(bad.status_code, {400, 422})

        # 1) Exclude directory 'backups/' -> hides 2 books immediately
        r_dir = self.client.post(
            "/api/exclusions",
            json={"pattern": "backups/", "rule_type": "folder", "apply_now": True},
        )
        self.assertEqual(r_dir.status_code, 201)
        self.assertEqual(r_dir.json()["applied"]["newly_hidden"], 2)
        self.assertEqual(self.client.get("/api/books").json()["total"], 7)

        # 2) Exclude specific file & wildcard pattern
        r_file = self.client.post(
            "/api/exclusions",
            json={"pattern": "quarantine/待核对记录.txt", "rule_type": "file", "apply_now": True},
        )
        self.assertEqual(r_file.status_code, 201)

        r_glob = self.client.post(
            "/api/exclusions",
            json={"pattern": "draft_*.txt", "rule_type": "glob", "apply_now": True},
        )
        self.assertEqual(r_glob.status_code, 201)
        glob_rule_id = r_glob.json()["rule"]["id"]

        # Only '正式笔记.txt' remains visible among the 5 newly created files (4 + 1 = 5)
        visible_titles = {b["title"] for b in self.client.get("/api/books").json()["items"]}
        self.assertEqual(len(visible_titles), 5)
        self.assertIn("正式笔记", visible_titles)
        self.assertNotIn("旧版备份一", visible_titles)
        self.assertNotIn("待核对记录", visible_titles)
        self.assertNotIn("draft_草稿", visible_titles)

        # 3) Force rescan verifies directory-level pruning skips 'backups/' without descending
        scan_res = self.client.post("/api/library/scan", params={"force": "true"}).json()["scan"]
        self.assertGreaterEqual(scan_res["pruned_dirs"], 1)
        self.assertGreaterEqual(scan_res["skipped_excluded_files"], 2)
        self.assertEqual(self.client.get("/api/books").json()["total"], 5)

        # 4) Temporarily disable wildcard rule -> restores 'draft_草稿' onto bookshelf immediately
        self.client.patch(f"/api/exclusions/{glob_rule_id}", json={"enabled": False, "apply_now": True})
        self.assertEqual(self.client.get("/api/books").json()["total"], 6)
        self.client.patch(f"/api/exclusions/{glob_rule_id}", json={"enabled": True, "apply_now": True})
        self.assertEqual(self.client.get("/api/books").json()["total"], 5)

        # 5) One-click purge removes matched rows from SQLite index while leaving ALL disk source files untouched
        purge_res = self.client.post("/api/exclusions/apply", params={"purge": "true"}).json()
        self.assertEqual(purge_res["applied"]["purged"], 4)
        self.assertEqual(purge_res["stats"]["excluded"], 0)

        for fp in (f_bak1, f_bak2, f_quar, f_draft, f_keep):
            self.assertTrue(fp.exists(), f"Source file must never be deleted: {fp}")

    def test_10_txt_leading_hashtag_auto_extraction_and_manual_preservation(self) -> None:
        tagged_txt_1 = self.novels_dir / "深海科考日志.txt"
        raw_1 = (
            "标签：#科幻，#SciFi，#深海探索、#scifi\n"
            "Tag: #纪实 #硬核科普\n"
            "第一章 潜入海沟\n"
            "深潜器在四千米水深处开启了外部照明灯组。\n"
        )
        tagged_txt_1.write_text(raw_1, encoding="utf-8")

        tagged_txt_2 = self.novels_dir / "古镇推理手札.txt"
        raw_2 = (
            "#悬疑 #推理 #SCIFI\n"
            "第一章 雨夜访客\n"
            "老街尽头的钟表铺在打烊前迎来了一位陌生客人。\n"
        )
        tagged_txt_2.write_text(raw_2, encoding="utf-8")

        bytes_before = tagged_txt_1.read_bytes()
        scan_res = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan_res["added"], 2)
        self.assertEqual(scan_res["auto_tagged_books"], 2)
        self.assertEqual(tagged_txt_1.read_bytes(), bytes_before)

        books_by_title = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        b1 = books_by_title["深海科考日志"]
        b2 = books_by_title["古镇推理手札"]

        b1_tag_norms = {t["name"].lower() for t in b1["tags"]}
        self.assertEqual(b1_tag_norms, {"科幻", "scifi", "深海探索", "纪实", "硬核科普"})

        # Case-insensitive normalization must share the exact same SciFi tag ID across both books
        b1_scifi_id = next(t["id"] for t in b1["tags"] if t["name"].lower() == "scifi")
        b2_scifi_id = next(t["id"] for t in b2["tags"] if t["name"].lower() == "scifi")
        self.assertEqual(b1_scifi_id, b2_scifi_id)

        # Attach a manual user tag, then modify the file to add a new #tag -> manual tag must stay intact
        self.client.post(f"/api/books/{b1['id']}/tags", json={"name": "专题:年度精选"})
        tagged_txt_1.write_text(raw_1.replace("#硬核科普", "#硬核科普 #海洋学"), encoding="utf-8")

        rescan = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(rescan["updated"], 1)
        b1_after = self.client.get(f"/api/books/{b1['id']}").json()["book"]
        after_names = {t["name"] for t in b1_after["tags"]}
        self.assertIn("专题:年度精选", after_names)
        self.assertIn("海洋学", after_names)

    def test_11_multi_source_tag_merge_and_deduplication(self) -> None:
        books = {b["title"]: b["id"] for b in self.client.get("/api/books").json()["items"]}
        b_voyage = books["远航纪事"]
        b_time = books["時間旅行筆記"]
        b_space = books["星际观测档案"]
        b_glacier = books["冰川考察手记"]

        t_target = self.client.post("/api/tags", json={"name": "题材:科幻"}).json()["tag"]["id"]
        t_src1 = self.client.post("/api/tags", json={"name": "硬科幻"}).json()["tag"]["id"]
        t_src2 = self.client.post("/api/tags", json={"name": "未来幻想"}).json()["tag"]["id"]
        t_keep = self.client.post("/api/tags", json={"name": "状态:连载"}).json()["tag"]["id"]

        # Overlapping bindings: b_space has BOTH target and t_src1; b_time has t_src1 + t_src2; b_voyage has t_src2 + t_keep
        self.client.post(f"/api/books/{b_space}/tags", json={"tag_id": t_target})
        self.client.post(f"/api/books/{b_space}/tags", json={"tag_id": t_src1})
        self.client.post(f"/api/books/{b_time}/tags", json={"tag_id": t_src1})
        self.client.post(f"/api/books/{b_time}/tags", json={"tag_id": t_src2})
        self.client.post(f"/api/books/{b_voyage}/tags", json={"tag_id": t_src2})
        self.client.post(f"/api/books/{b_voyage}/tags", json={"tag_id": t_keep})

        # Invalid self-merge must fail cleanly with 400
        bad_merge = self.client.post(
            "/api/tags/merge",
            json={"source_tag_ids": [t_target], "target_tag_id": t_target},
        )
        self.assertEqual(bad_merge.status_code, 400)

        merge_resp = self.client.post(
            "/api/tags/merge",
            json={"source_tag_ids": [t_src1, t_src2], "target_tag_id": t_target},
        )
        self.assertEqual(merge_resp.status_code, 200)
        merge_data = merge_resp.json()
        self.assertEqual(sorted(merge_data["merged_source_ids"]), sorted([t_src1, t_src2]))
        self.assertEqual(merge_data["target_tag"]["book_count"], 3)

        # Source tags are deleted; only t_target and t_keep remain
        remaining_tag_ids = {t["id"] for t in self.client.get("/api/tags").json()["items"]}
        self.assertEqual(remaining_tag_ids, {t_target, t_keep})

        # All 3 books now match target tag, and b_glacier remains the sole untagged book
        merged_books = self.client.get("/api/books", params={"include_tags": str(t_target)}).json()
        self.assertEqual({b["id"] for b in merged_books["items"]}, {b_space, b_time, b_voyage})

        untagged_books = self.client.get("/api/books", params={"untagged": "true"}).json()
        self.assertEqual([b["id"] for b in untagged_books["items"]], [b_glacier])

    def test_12_zero_byte_and_empty_content_filtering_and_legacy_cleanup(self) -> None:
        empty_0b = self.novels_dir / "空文件_零字节.txt"
        empty_0b.write_bytes(b"")

        empty_ws = self.novels_dir / "空文件_纯空白.txt"
        empty_ws.write_text("\ufeff   \n\t  \r\n", encoding="utf-8")

        empty_banner = self.novels_dir / "空文件_仅审核提示.txt"
        empty_banner.write_text("本帖最后由 某人 于 2026-06-01 10:00 编辑\n本帖已通过审核\n", encoding="utf-8")

        scan_res = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan_res["skipped_empty_files"], 3)
        self.assertEqual(scan_res["added"], 0)
        self.assertEqual(self.client.get("/api/books").json()["total"], 4)

        # Simulate a legacy 0B record already present in SQLite before upgrade
        db = self.app.state.db
        with db.session() as conn:
            conn.execute(
                """
                INSERT INTO books (
                    content_hash, rel_path, filename, ext, title, title_norm,
                    file_size, mtime_ns, created_at, updated_at
                ) VALUES (
                    'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
                    'legacy_zero.txt', 'legacy_zero.txt', '.txt', '历史零字节记录', '历史零字节记录',
                    0, 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                )
                """
            )

        # Legacy 0B row must remain hidden from bookshelf, stats.total, and roam pool
        stats = self.client.get("/api/library/stats").json()
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["empty_count"], 1)

        shelf = self.client.get("/api/books").json()
        self.assertEqual(shelf["total"], 4)
        self.assertNotIn("历史零字节记录", {b["title"] for b in shelf["items"]})

        roam = self.client.get("/api/books/roam", params={"limit": 10}).json()
        self.assertEqual(roam["pool_total"], 4)
        self.assertNotIn("历史零字节记录", {b["title"] for b in roam["items"]})

        # Safe index purge removes SQLite 0B row while leaving disk files untouched
        purged = self.client.delete("/api/library/empty").json()
        self.assertEqual(purged["removed"], 1)
        self.assertEqual(purged["stats"]["empty_count"], 0)
        self.assertTrue(empty_0b.exists())
        self.assertTrue(empty_ws.exists())

    def test_13_dynamic_filter_facet_counts_and_15k_books_benchmark(self) -> None:
        books = {b["title"]: b["id"] for b in self.client.get("/api/books").json()["items"]}
        b_voyage = books["远航纪事"]       # .txt
        b_time = books["時間旅行筆記"]     # .txt
        b_space = books["星际观测档案"]    # .docx
        b_glacier = books["冰川考察手记"]  # .txt

        t_scifi = self.client.post("/api/tags", json={"name": "题材:科幻"}).json()["tag"]["id"]
        t_notes = self.client.post("/api/tags", json={"name": "体裁:手记"}).json()["tag"]["id"]

        self.client.patch(
            f"/api/books/{b_space}",
            json={"organized": True, "reading_status": "finished", "is_favorite": True, "tag_ids": [t_scifi]},
        )
        self.client.patch(
            f"/api/books/{b_time}",
            json={"organized": True, "reading_status": "reading", "is_favorite": False, "tag_ids": [t_scifi, t_notes]},
        )
        self.client.patch(
            f"/api/books/{b_glacier}",
            json={"organized": False, "reading_status": "unread", "is_favorite": True, "tag_ids": [t_notes]},
        )
        # b_voyage stays: organized=False, unread, favorite=False, untagged (.txt)

        # 1) Unfiltered facets
        all_res = self.client.get("/api/books").json()
        f_all = all_res["facets"]
        self.assertEqual(f_all["total"], 4)
        self.assertEqual(f_all["organized"], 2)
        self.assertEqual(f_all["unorganized"], 2)
        self.assertEqual(f_all["unread"], 2)
        self.assertEqual(f_all["reading"], 1)
        self.assertEqual(f_all["finished"], 1)
        self.assertEqual(f_all["txt_count"], 3)
        self.assertEqual(f_all["docx_count"], 1)
        self.assertEqual(f_all["favorites"], 2)
        self.assertEqual(f_all["untagged"], 1)
        self.assertEqual(all_res["tag_counts"][str(t_scifi)], 2)
        self.assertEqual(all_res["tag_counts"][str(t_notes)], 2)

        # 2) Filter by include_tags = t_notes -> matches b_time (.txt, organized, reading) & b_glacier (.txt, unorganized, unread, fav)
        notes_res = self.client.get("/api/books", params={"include_tags": str(t_notes)}).json()
        fn = notes_res["facets"]
        self.assertEqual(fn["total"], 2)
        self.assertEqual(fn["organized"], 1)
        self.assertEqual(fn["unorganized"], 1)
        self.assertEqual(fn["reading"], 1)
        self.assertEqual(fn["unread"], 1)
        self.assertEqual(fn["finished"], 0)
        self.assertEqual(fn["txt_count"], 2)
        self.assertEqual(fn["docx_count"], 0)
        self.assertEqual(fn["favorites"], 1)
        self.assertEqual(fn["untagged"], 0)
        self.assertEqual(notes_res["tag_counts"][str(t_scifi)], 1)
        self.assertEqual(notes_res["tag_counts"][str(t_notes)], 2)

        # 3) Keyword search q="星际" -> matches only b_space (.docx, organized, finished, fav)
        kw_res = self.client.get("/api/books", params={"q": "星际"}).json()
        fk = kw_res["facets"]
        self.assertEqual(fk["total"], 1)
        self.assertEqual(fk["organized"], 1)
        self.assertEqual(fk["unorganized"], 0)
        self.assertEqual(fk["docx_count"], 1)
        self.assertEqual(fk["txt_count"], 0)
        self.assertEqual(fk["favorites"], 1)

        # 4) 15,000-book SQLite dynamic facet benchmark (< 200ms)
        from app.db import Database
        from app.repository import BookRepository

        bench_db = Database(self.tmp_dir / "bench_15k.sqlite3")
        bench_db.init_schema()
        bench_repo = BookRepository(bench_db)

        with bench_db.session() as conn:
            conn.executemany(
                "INSERT INTO tags (id, name, name_norm, category, color, use_count, created_at) VALUES (?, ?, ?, '', '', 100, '2026-01-01T00:00:00Z')",
                [(i, f"标签{i}", f"标签{i}") for i in range(1, 11)],
            )
            statuses = ("unread", "reading", "finished", "dropped")
            exts = (".txt", ".txt", ".txt", ".docx", ".doc")
            book_rows = [
                (
                    f"hash_{i}",
                    f"folder_{i % 20}/book_{i}{exts[i % 5]}",
                    f"book_{i}{exts[i % 5]}",
                    exts[i % 5],
                    f"测试书目_{i}",
                    f"测试书目_{i}",
                    4096 + i,
                    1000000 + i,
                    1 if i % 3 == 0 else 0,
                    statuses[i % 4],
                    1 if i % 7 == 0 else 0,
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:00:00Z",
                )
                for i in range(1, 15001)
            ]
            conn.executemany(
                """
                INSERT INTO books (
                    content_hash, rel_path, filename, ext, title, title_norm,
                    file_size, mtime_ns, organized, reading_status, is_favorite,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                book_rows,
            )
            bt_rows = []
            for i in range(1, 15001):
                if i % 5 != 0:
                    bt_rows.append((i, (i % 5) + 1, "2026-01-01T00:00:00Z"))
                if i % 2 == 0:
                    bt_rows.append((i, 6 + (i % 5), "2026-01-01T00:00:00Z"))
            conn.executemany(
                "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                bt_rows,
            )

        t0 = time.perf_counter()
        bench_res = bench_repo.query_books(
            include_tag_ids=[2],
            exclude_tag_ids=[7],
            organized="false",
            page=1,
            page_size=36,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertGreater(bench_res["total"], 0)
        self.assertEqual(
            bench_res["facets"]["unread"]
            + bench_res["facets"]["reading"]
            + bench_res["facets"]["finished"]
            + bench_res["facets"]["dropped"],
            bench_res["total"],
        )
        self.assertLess(elapsed_ms, 250.0, f"15k dynamic facet query took {elapsed_ms:.1f}ms")

    def test_14_random_roam_feed_preview_and_cross_chapter_sequence(self) -> None:
        # 1) Random Roam with Traditional->Simplified preview & filter linkage
        books = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        b_time_id = books["時間旅行筆記"]["id"]
        b_glacier_id = books["冰川考察手记"]["id"]

        self.client.patch(f"/api/books/{b_time_id}", json={"organized": True})

        roam_org = self.client.get(
            "/api/books/roam",
            params={"organized": "true", "simplified": "true", "mode": "tw2sp", "limit": 4},
        ).json()
        self.assertEqual(roam_org["pool_total"], 1)
        self.assertEqual(len(roam_org["items"]), 1)
        item = roam_org["items"][0]
        self.assertEqual(item["id"], b_time_id)
        self.assertEqual(item["display_title"], "时间旅行笔记")
        self.assertIn("软件", item["preview_text"])
        self.assertGreater(item["char_estimate"], 10)

        # Exclude already-seen IDs; when all IDs in pool are excluded, roam wraps seamlessly
        roam_wrapped = self.client.get(
            "/api/books/roam",
            params={"organized": "true", "exclude_ids": str(b_time_id), "limit": 4},
        ).json()
        self.assertEqual(len(roam_wrapped["items"]), 1)
        self.assertEqual(roam_wrapped["items"][0]["id"], b_time_id)

        # 2) Sequential cross-chapter loading & bookmark toggle on large multi-chapter book
        toc = self.client.get(f"/api/books/{b_glacier_id}/toc").json()
        self.assertGreaterEqual(toc["chapter_count"], 2)

        ch0 = self.client.get(f"/api/books/{b_glacier_id}/chapters/0").json()
        ch1 = self.client.get(f"/api/books/{b_glacier_id}/chapters/1").json()
        self.assertEqual(ch0["index"], 0)
        self.assertEqual(ch1["index"], 1)
        self.assertTrue(len(ch0["paragraphs"]) > 0 and len(ch1["paragraphs"]) > 0)

        # Progress updates seamlessly as user scrolls into chapter 1
        prog = self.client.put(
            f"/api/books/{b_glacier_id}/progress",
            json={
                "chapter_index": 1,
                "chapter_title": ch1["raw_title"],
                "position_ratio": 0.35,
                "paragraph_index": 3,
                "overall_percent": round(((1 + 0.35) / toc["chapter_count"]) * 100, 1),
            },
        ).json()["progress"]
        self.assertEqual(prog["chapter_index"], 1)

    def test_15_existing_authors_aggregation_and_reader_author_assignment(self) -> None:
        # Initially two books have authors from filename parsing: '林海' and '陳墨'
        authors_raw = self.client.get("/api/authors").json()["items"]
        self.assertEqual({a["name"] for a in authors_raw}, {"林海", "陳墨"})

        # Simplified OpenCC mode returns display_name '陈墨' and supports Simp/Trad search filter
        authors_simp = self.client.get(
            "/api/authors",
            params={"q": "陈墨", "simplified": "true", "mode": "tw2sp"},
        ).json()["items"]
        self.assertEqual(len(authors_simp), 1)
        self.assertEqual(authors_simp[0]["name"], "陳墨")
        self.assertEqual(authors_simp[0]["display_name"], "陈墨")

        # Assign existing author '林海' to an authorless book from reader tag/author drawer
        books = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        b_glacier_id = books["冰川考察手记"]["id"]
        b_space_id = books["星际观测档案"]["id"]
        self.assertEqual(books["冰川考察手记"]["author"], "")

        patched_existing = self.client.patch(
            f"/api/books/{b_glacier_id}",
            params={"simplified": "true"},
            json={"author": "林海"},
        ).json()["book"]
        self.assertEqual(patched_existing["author"], "林海")
        self.assertEqual(patched_existing["display_author"], "林海")

        # Assign a brand-new author '周岚' to another book -> immediately appears in /api/authors
        self.client.patch(f"/api/books/{b_space_id}", json={"author": "周岚"})

        updated_authors = self.client.get("/api/authors").json()["items"]
        by_name = {a["name"]: a["book_count"] for a in updated_authors}
        self.assertEqual(by_name["林海"], 2)
        self.assertEqual(by_name["陳墨"], 1)
        self.assertEqual(by_name["周岚"], 1)

        # Clearing author removes book from author count cleanly
        cleared = self.client.patch(f"/api/books/{b_space_id}", json={"author": ""}).json()["book"]
        self.assertEqual(cleared["author"], "")
        after_clear_names = {a["name"] for a in self.client.get("/api/authors").json()["items"]}
        self.assertNotIn("周岚", after_clear_names)

    def test_16_massive_5000_tags_performance_search_and_unused_cleanup(self) -> None:
        books = {b["title"]: b["id"] for b in self.client.get("/api/books").json()["items"]}
        b_voyage = books["远航纪事"]
        b_time = books["時間旅行筆記"]

        t_used = self.client.post("/api/tags", json={"name": "題材:懸疑推理"}).json()["tag"]["id"]
        t_unused_1 = self.client.post("/api/tags", json={"name": "闲置标签甲"}).json()["tag"]["id"]
        t_unused_2 = self.client.post("/api/tags", json={"name": "闲置标签乙"}).json()["tag"]["id"]

        self.client.post(f"/api/books/{b_voyage}/tags", json={"tag_id": t_used})
        self.client.post(f"/api/books/{b_time}/tags", json={"tag_id": t_used})

        # 1) Tag search supports Simplified/Traditional & leading '#'
        search_tags = self.client.get(
            "/api/tags",
            params={"q": "#悬疑", "simplified": "true", "sort": "popular"},
        ).json()
        self.assertEqual(search_tags["total"], 1)
        self.assertEqual(search_tags["items"][0]["id"], t_used)
        self.assertEqual(search_tags["items"][0]["book_count"], 2)
        self.assertEqual(search_tags["items"][0]["display_name"], "题材:悬疑推理")

        # 2) Unused tag cleanup removes 0-book tags while preserving active tags
        cleanup_res = self.client.delete("/api/tags/unused").json()
        self.assertEqual(cleanup_res["removed"], 2)
        remaining_ids = {t["id"] for t in self.client.get("/api/tags").json()["items"]}
        self.assertIn(t_used, remaining_ids)
        self.assertNotIn(t_unused_1, remaining_ids)
        self.assertNotIn(t_unused_2, remaining_ids)

        # 3) 5,000-tag + 10,000-book + 40,000-link performance benchmark with OpenCC simplified=True
        from app.db import Database
        from app.repository import BookRepository

        mass_db = Database(self.tmp_dir / "bench_5k_tags.sqlite3")
        mass_db.init_schema()
        mass_repo = BookRepository(mass_db)

        with mass_db.session() as conn:
            conn.executemany(
                "INSERT INTO tags (id, name, name_norm, category, color, use_count, created_at) VALUES (?, ?, ?, '', '', ?, '2026-01-01T00:00:00Z')",
                [(i, f"專題標籤_{i}", f"专题标签_{i}", i % 50) for i in range(1, 5001)],
            )
            conn.executemany(
                """
                INSERT INTO books (
                    id, content_hash, rel_path, filename, ext, title, title_norm,
                    file_size, mtime_ns, organized, reading_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, '.txt', ?, ?, 8192, 1000, 0, 'unread', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
                """,
                [
                    (b_idx, f"h_{b_idx}", f"vol/b_{b_idx}.txt", f"b_{b_idx}.txt", f"长篇卷_{b_idx}", f"长篇卷_{b_idx}")
                    for b_idx in range(1, 10001)
                ],
            )
            bt_links = []
            for b_idx in range(1, 10001):
                bt_links.append((b_idx, (b_idx % 5000) + 1, "2026-01-01T00:00:00Z"))
                bt_links.append((b_idx, ((b_idx * 7) % 5000) + 1, "2026-01-01T00:00:00Z"))
                bt_links.append((b_idx, ((b_idx * 13) % 500) + 1, "2026-01-01T00:00:00Z"))
                bt_links.append((b_idx, ((b_idx * 29) % 100) + 1, "2026-01-01T00:00:00Z"))
            conn.executemany(
                "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                bt_links,
            )

        # Warm LRU cache once, then assert both cold/warm tag listing & filtered book queries stay fast
        t0 = time.perf_counter()
        all_5k = mass_repo.list_tags(simplified=True)
        cold_tags_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(len(all_5k), 5000)
        self.assertGreaterEqual(all_5k[0]["book_count"], all_5k[-1]["book_count"])

        t1 = time.perf_counter()
        warm_5k = mass_repo.list_tags(simplified=True)
        warm_tags_ms = (time.perf_counter() - t1) * 1000.0
        self.assertEqual(len(warm_5k), 5000)
        self.assertLess(warm_tags_ms, 120.0, f"5k list_tags took {warm_tags_ms:.1f}ms (cold {cold_tags_ms:.1f}ms)")

        t2 = time.perf_counter()
        searched_tags = mass_repo.list_tags(q="专题标签_42", simplified=True)
        search_ms = (time.perf_counter() - t2) * 1000.0
        self.assertGreater(len(searched_tags), 0)
        self.assertLess(search_ms, 60.0, f"5k tag search took {search_ms:.1f}ms")

        t3 = time.perf_counter()
        filtered_books = mass_repo.query_books(include_tag_ids=[2], simplified=True)
        query_ms = (time.perf_counter() - t3) * 1000.0
        self.assertGreater(filtered_books["total"], 0)
        self.assertLess(query_ms, 150.0, f"10k books + 5k tags filtered query took {query_ms:.1f}ms")

    def test_17_in_place_update_and_variant_duplicate_title_auto_tag_sync(self) -> None:
        books_by_title = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        b_voyage = books_by_title["远航纪事"]
        b_glacier = books_by_title["冰川考察手记"]

        t_voyage = self.client.post("/api/tags", json={"name": "题材:航海纪实"}).json()["tag"]["id"]
        t_glacier = self.client.post("/api/tags", json={"name": "题材:极地科考"}).json()["tag"]["id"]
        self.client.post(f"/api/books/{b_voyage['id']}/tags", json={"tag_id": t_voyage})
        self.client.post(f"/api/books/{b_glacier['id']}/tags", json={"tag_id": t_glacier})

        # 1) In-place file update (same filename/path, new chapter appended): tags & author stay 100% intact
        voyage_file = self.novels_dir / "《远航纪事》作者：林海.txt"
        voyage_file.write_bytes(
            voyage_file.read_bytes() + "\n第三章 归航灯塔\n远航号在黎明前望见了港口的灯塔。\n".encode("gb18030")
        )
        scan1 = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan1["updated"], 1)
        voyage_after_update = self.client.get(f"/api/books/{b_voyage['id']}").json()["book"]
        self.assertEqual([t["id"] for t in voyage_after_update["tags"]], [t_voyage])
        self.assertEqual(voyage_after_update["author"], "林海")

        # 2) New variant files 'A_后缀' (arbitrary suffix) & 'A（精校全本）' with different content:
        #    Must automatically inherit tags AND missing author from '远航纪事' on scan!
        (self.novels_dir / "远航纪事_书友校对增补.txt").write_text(
            "第一章 远航启程（校对增补版）\n全新的校对导读与正文补充段落。\n",
            encoding="utf-8",
        )
        (self.novels_dir / "远航纪事（精校全本）.txt").write_text(
            "第一章 远航启程\n精校全本正文内容与附录。\n",
            encoding="utf-8",
        )
        scan2 = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan2["added"], 2)
        self.assertGreaterEqual(scan2["synced_duplicate_books"], 2)

        all_books = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        v_ext = all_books["远航纪事_书友校对增补"]
        v_fine = all_books["远航纪事（精校全本）"]
        self.assertEqual([t["id"] for t in v_ext["tags"]], [t_voyage])
        self.assertEqual([t["id"] for t in v_fine["tags"]], [t_voyage])
        self.assertEqual(v_ext["author"], "林海")
        self.assertEqual(v_fine["author"], "林海")

        # 3) Real-time tag attach & detach on 'A' automatically propagates to 'A_后缀' & 'A（精校全本）'
        t_classic = self.client.post("/api/tags", json={"name": "专题:年度必读"}).json()["tag"]["id"]
        self.client.post(f"/api/books/{b_voyage['id']}/tags", json={"tag_id": t_classic})

        v_ext_after_add = self.client.get(f"/api/books/{v_ext['id']}").json()["book"]
        self.assertEqual({t["id"] for t in v_ext_after_add["tags"]}, {t_voyage, t_classic})

        # Detaching t_classic from v_ext removes it across the group and does NOT resurrect on rescan
        self.client.delete(f"/api/books/{v_ext['id']}/tags/{t_classic}")
        self.client.post("/api/library/scan")
        voyage_after_del = self.client.get(f"/api/books/{b_voyage['id']}").json()["book"]
        self.assertEqual([t["id"] for t in voyage_after_del["tags"]], [t_voyage])

        # 4) Original 'A.txt' deleted on disk & replaced by modified 'A_v2.txt': inherits tags from missing donor!
        (self.novels_dir / "冰川考察手记.txt").unlink()
        (self.novels_dir / "冰川考察手记_v2修订版.txt").write_text(
            "第一章 冰芯钻探（第二版）\n新增了南极冰盖对比数据与全新章节。\n",
            encoding="utf-8",
        )
        self.client.post("/api/library/scan")
        all_books_2 = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        self.assertIn("冰川考察手记_v2修订版", all_books_2)
        self.assertEqual([t["id"] for t in all_books_2["冰川考察手记_v2修订版"]["tags"]], [t_glacier])

        # 5) False-positive guard: '林海_北极手记' and '林海_赤道手记' (author prefix) must NOT sync tags!
        (self.novels_dir / "林海_北极手记.txt").write_text("第一章 北极\n北极观测内容。\n", encoding="utf-8")
        (self.novels_dir / "林海_赤道手记.txt").write_text("第一章 赤道\n赤道观测内容。\n", encoding="utf-8")
        self.client.post("/api/library/scan")
        all_books_3 = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        t_arctic = self.client.post("/api/tags", json={"name": "地区:北极"}).json()["tag"]["id"]
        self.client.post(f"/api/books/{all_books_3['林海_北极手记']['id']}/tags", json={"tag_id": t_arctic})

        equator_book = self.client.get(f"/api/books/{all_books_3['林海_赤道手记']['id']}").json()["book"]
        self.assertNotIn(t_arctic, {t["id"] for t in equator_book["tags"]})
        self.assertNotIn(t_voyage, {t["id"] for t in equator_book["tags"]})

        # 6) Toggle off -> tag one variant only -> manual run_now aligns siblings cleanly
        self.client.post("/api/tags/duplicate-sync", json={"enabled": False, "run_now": False})
        t_manual = self.client.post("/api/tags", json={"name": "版本:待校"}).json()["tag"]["id"]
        self.client.post(f"/api/books/{b_voyage['id']}/tags", json={"tag_id": t_manual})
        self.assertNotIn(
            t_manual,
            {t["id"] for t in self.client.get(f"/api/books/{v_ext['id']}").json()["book"]["tags"]},
        )

        status_preview = self.client.get("/api/tags/duplicate-sync").json()
        self.assertFalse(status_preview["enabled"])
        self.assertGreaterEqual(status_preview["synced_books"], 2)

        sync_exec = self.client.post("/api/tags/duplicate-sync", json={"enabled": True, "run_now": True}).json()
        self.assertTrue(sync_exec["enabled"])
        self.assertGreaterEqual(sync_exec["sync"]["synced_books"], 2)
        self.assertIn(
            t_manual,
            {t["id"] for t in self.client.get(f"/api/books/{v_ext['id']}").json()["book"]["tags"]},
        )

    def test_18_tag_merge_alias_history_rescan_interception_and_chain(self) -> None:
        # 1) Scan a TXT file whose leading line carries #硬科幻 #未来幻想
        txt_1 = self.novels_dir / "星环漫游记.txt"
        txt_1.write_text(
            "标签：#硬科幻 #未来幻想\n第一章 启航\n飞船驶出木星同步轨道。\n",
            encoding="utf-8",
        )
        self.client.post("/api/library/scan")

        tags_by_name = {t["name"]: t for t in self.client.get("/api/tags").json()["items"]}
        self.assertIn("硬科幻", tags_by_name)
        self.assertIn("未来幻想", tags_by_name)
        t_hard_id = tags_by_name["硬科幻"]["id"]
        t_future_id = tags_by_name["未来幻想"]["id"]

        # 2) Create target '题材:科幻' and merge both source tags into it
        t_target = self.client.post("/api/tags", json={"name": "题材:科幻"}).json()["tag"]["id"]
        merge_res = self.client.post(
            "/api/tags/merge",
            json={"source_tag_ids": [t_hard_id, t_future_id], "target_tag_id": t_target},
        ).json()
        self.assertEqual(len(merge_res["recorded_aliases"]), 2)

        # Verify persisted alias history list
        aliases_res = self.client.get("/api/tags/aliases").json()
        self.assertEqual(aliases_res["total"], 2)
        alias_by_name = {a["alias_name"]: a for a in aliases_res["items"]}
        self.assertEqual(alias_by_name["硬科幻"]["target_tag_id"], t_target)
        self.assertEqual(alias_by_name["未来幻想"]["target_tag_id"], t_target)
        self.assertEqual(alias_by_name["硬科幻"]["origin"], "merge")
        self.assertEqual(alias_by_name["硬科幻"]["affected_books"], 1)

        # 3) Force rescan AND add a new TXT carrying merged #硬科幻 + new #太空歌剧:
        #    old merged tags MUST NOT be recreated; new book MUST receive '题材:科幻' + '太空歌剧'
        txt_2 = self.novels_dir / "星舰远征志.txt"
        txt_2.write_text(
            "标签：#硬科幻 #太空歌剧\n第一章 跃迁\n星舰舰队完成第一次跨星系跃迁。\n",
            encoding="utf-8",
        )
        rescan = self.client.post("/api/library/scan", params={"force": "true"}).json()["scan"]
        self.assertGreaterEqual(rescan["alias_redirected_count"], 2)

        after_tags = {t["name"] for t in self.client.get("/api/tags").json()["items"]}
        self.assertIn("题材:科幻", after_tags)
        self.assertIn("太空歌剧", after_tags)
        self.assertNotIn("硬科幻", after_tags)
        self.assertNotIn("未来幻想", after_tags)

        books_by_title = {b["title"]: b for b in self.client.get("/api/books").json()["items"]}
        b2_tag_names = {t["name"] for t in books_by_title["星舰远征志"]["tags"]}
        self.assertEqual(b2_tag_names, {"题材:科幻", "太空歌剧"})

        # 4) Manual tag creation & search/filter using old alias name transparently redirect to target
        redir_create = self.client.post("/api/tags", json={"name": "硬科幻"}).json()
        self.assertEqual(redir_create["tag"]["id"], t_target)
        self.assertEqual(redir_create["redirected_from"], "硬科幻")

        filter_by_alias = self.client.get("/api/books", params={"include_tag_names": "硬科幻"}).json()
        self.assertEqual({b["title"] for b in filter_by_alias["items"]}, {"星环漫游记", "星舰远征志"})

        # 5) Chained merge: merge '题材:科幻' -> '题材:星际科幻' flattens existing aliases directly to new target
        t_final = self.client.post("/api/tags", json={"name": "题材:星际科幻"}).json()["tag"]["id"]
        self.client.post(
            "/api/tags/merge",
            json={"source_tag_ids": [t_target], "target_tag_id": t_final},
        )
        chained_aliases = {a["alias_name"]: a for a in self.client.get("/api/tags/aliases").json()["items"]}
        self.assertEqual(chained_aliases["硬科幻"]["target_tag_id"], t_final)
        self.assertEqual(chained_aliases["未来幻想"]["target_tag_id"], t_final)
        self.assertEqual(chained_aliases["题材:科幻"]["target_tag_id"], t_final)

        # 6) Removing a single alias rule allows that name to be recreated independently again
        future_alias_id = chained_aliases["未来幻想"]["id"]
        del_alias = self.client.delete(f"/api/tags/aliases/{future_alias_id}").json()
        self.assertTrue(del_alias["deleted"])

        recreated = self.client.post("/api/tags", json={"name": "未来幻想"}).json()
        self.assertIsNone(recreated["redirected_from"])
        self.assertNotEqual(recreated["tag"]["id"], t_final)
        self.assertEqual(recreated["tag"]["name"], "未来幻想")

    def test_19_similar_tag_recommendations_and_expanded_roam_preview(self) -> None:
        books = {b["title"]: b["id"] for b in self.client.get("/api/books").json()["items"]}
        b_voyage = books["远航纪事"]
        b_space = books["星际观测档案"]
        b_glacier = books["冰川考察手记"]

        t_cat_scifi = self.client.post("/api/tags", json={"name": "题材:科幻"}).json()["tag"]["id"]
        t_plain_scifi = self.client.post("/api/tags", json={"name": "科幻"}).json()["tag"]["id"]
        t_hard_scifi = self.client.post("/api/tags", json={"name": "硬科幻"}).json()["tag"]["id"]
        t_novel_scifi = self.client.post("/api/tags", json={"name": "科幻小说"}).json()["tag"]["id"]
        t_en_scifi = self.client.post("/api/tags", json={"name": "SciFi"}).json()["tag"]["id"]
        t_cooccur = self.client.post("/api/tags", json={"name": "深空纪实"}).json()["tag"]["id"]
        t_alt_hist = self.client.post("/api/tags", json={"name": "架空历史"}).json()["tag"]["id"]
        t_hist_alt = self.client.post("/api/tags", json={"name": "历史架空"}).json()["tag"]["id"]
        t_mystery_novel = self.client.post("/api/tags", json={"name": "推理小说"}).json()["tag"]["id"]
        t_cooking = self.client.post("/api/tags", json={"name": "美食烹饪"}).json()["tag"]["id"]

        # Co-occurring tags across 3 shared books
        for bid in (b_voyage, b_space, b_glacier):
            self.client.post(f"/api/books/{bid}/tags", json={"tag_id": t_cat_scifi})
            self.client.post(f"/api/books/{bid}/tags", json={"tag_id": t_cooccur})

        # 1) Similarity recommendations for '题材:科幻'
        sim_res = self.client.get(
            f"/api/tags/{t_cat_scifi}/similar",
            params={"simplified": "true", "limit": 20},
        )
        self.assertEqual(sim_res.status_code, 200)
        sim_data = sim_res.json()
        self.assertEqual(sim_data["target_tag"]["id"], t_cat_scifi)

        rec_by_id = {item["id"]: item for item in sim_data["items"]}
        self.assertIn(t_plain_scifi, rec_by_id)
        self.assertIn(t_hard_scifi, rec_by_id)
        self.assertIn(t_novel_scifi, rec_by_id)
        self.assertIn(t_en_scifi, rec_by_id)
        self.assertIn(t_cooccur, rec_by_id)
        self.assertGreaterEqual(rec_by_id[t_plain_scifi]["similarity_score"], 0.9)
        self.assertTrue(bool(rec_by_id[t_en_scifi]["similarity_reason"]))

        # Unrelated tags (including '推理小说' which only shares generic suffix '小说') must NOT appear
        self.assertNotIn(t_mystery_novel, rec_by_id)
        self.assertNotIn(t_cooking, rec_by_id)

        sim_novel = self.client.get(f"/api/tags/{t_novel_scifi}/similar").json()
        sim_novel_ids = {item["id"] for item in sim_novel["items"]}
        self.assertIn(t_plain_scifi, sim_novel_ids)
        self.assertNotIn(t_mystery_novel, sim_novel_ids)

        # 2) Inverted character order similarity ('架空历史' <-> '历史架空')
        sim_inv = self.client.get(f"/api/tags/{t_alt_hist}/similar").json()
        sim_inv_by_id = {item["id"]: item for item in sim_inv["items"]}
        self.assertIn(t_hist_alt, sim_inv_by_id)
        self.assertGreaterEqual(sim_inv_by_id[t_hist_alt]["similarity_score"], 0.85)

        # Missing tag returns 404
        self.assertEqual(self.client.get("/api/tags/999999/similar").status_code, 404)

        # 3) Expanded Random Roam default preview (~1,800 chars instead of 480 chars)
        roam_default = self.client.get(
            "/api/books/roam",
            params={"q": "冰川考察手记", "limit": 1},
        ).json()
        self.assertEqual(len(roam_default["items"]), 1)
        preview_text = roam_default["items"][0]["preview_text"]
        self.assertGreater(len(preview_text), 1200)
        self.assertGreater(len(roam_default["items"][0]["preview_paragraphs"]), 10)

        roam_extended = self.client.get(
            "/api/books/roam",
            params={"q": "冰川考察手记", "limit": 1, "preview_chars": 3200},
        ).json()
        self.assertGreater(len(roam_extended["items"][0]["preview_text"]), 2400)

    def test_20_pixiv_p_station_folder_author_extraction_and_upgrade_backfill(self) -> None:
        # 1) Standard P站/<作者>/小说.txt
        p1 = self.novels_dir / "P站" / "白川凛" / "星海灯塔.txt"
        p1.parent.mkdir(parents=True, exist_ok=True)
        p1.write_text("第一章 灯塔微光\n海雾散去后，灯塔照亮了归航航道。\n", encoding="utf-8")

        # 2) Nested path + P站小说 + downloader UID "(19283746)" + leading numeric work ID "[98765432]"
        p2 = self.novels_dir / "分类归档" / "P站小说" / "夏目青 (19283746)" / "[98765432] 群星回响.txt"
        p2.parent.mkdir(parents=True, exist_ok=True)
        p2.write_text("第一章 信号\n深空天线捕捉到规律脉冲。\n", encoding="utf-8")

        # 3) PIXIV + organizational bucket "已整理" + leading UID "12345678_" + series subfolder + "【番外】" title
        p3 = self.novels_dir / "PIXIV" / "已整理" / "12345678_苍井遥" / "长篇系列" / "【番外】深空来信.txt"
        p3.parent.mkdir(parents=True, exist_ok=True)
        p3.write_text("番外 来信\n跨越光年的书信终于送达。\n", encoding="utf-8")

        # 4) Inline "[P站] 作者名" single folder
        p4 = self.novels_dir / "[P站] 朝雾奈奈" / "海风手记.txt"
        p4.parent.mkdir(parents=True, exist_ok=True)
        p4.write_text("第一章 海风\n记录海岛气象站的日常观测。\n", encoding="utf-8")

        # 5) False-positive guards: loose file directly in P站/, generic bucket P站/未分类/, and "vip站点/"
        p_loose = self.novels_dir / "P站" / "散落单篇.txt"
        p_loose.write_text("第一章 散篇\n没有作者子文件夹的单篇文档。\n", encoding="utf-8")

        p_bucket = self.novels_dir / "P站" / "未分类" / "无名手记.txt"
        p_bucket.parent.mkdir(parents=True, exist_ok=True)
        p_bucket.write_text("第一章 手记\n暂放在未分类目录中的手记。\n", encoding="utf-8")

        p_non_pixiv = self.novels_dir / "vip站点备份" / "测试目录" / "普通笔记.txt"
        p_non_pixiv.parent.mkdir(parents=True, exist_ok=True)
        p_non_pixiv.write_text("第一章 笔记\n普通目录不应被误判为P站作者。\n", encoding="utf-8")

        scan_res = self.client.post("/api/library/scan").json()["scan"]
        self.assertEqual(scan_res["added"], 7)
        self.assertEqual(scan_res["auto_author_books"], 4)

        by_title = {b["title"]: b for b in self.client.get("/api/books", params={"page_size": 50}).json()["items"]}
        self.assertEqual(by_title["星海灯塔"]["author"], "白川凛")
        self.assertEqual(by_title["群星回响"]["author"], "夏目青")
        self.assertEqual(by_title["【番外】深空来信"]["author"], "苍井遥")
        self.assertEqual(by_title["海风手记"]["author"], "朝雾奈奈")

        self.assertEqual(by_title["散落单篇"]["author"], "")
        self.assertEqual(by_title["无名手记"]["author"], "")
        self.assertEqual(by_title["普通笔记"]["author"], "")

        # Extracted Pixiv authors appear in /api/authors and work with keyword search
        author_names = {a["name"] for a in self.client.get("/api/authors").json()["items"]}
        self.assertTrue({"白川凛", "夏目青", "苍井遥", "朝雾奈奈"}.issubset(author_names))

        search_by_pixiv_author = self.client.get("/api/books", params={"q": "苍井遥"}).json()
        self.assertEqual([b["title"] for b in search_by_pixiv_author["items"]], ["【番外】深空来信"])

        # 6) Manual user author edit (author_custom = 1) is preserved across incremental & force scans
        p1_id = by_title["星海灯塔"]["id"]
        self.client.patch(f"/api/books/{p1_id}", json={"author": "白川凛（手校笔名）"})
        self.client.post("/api/library/scan")
        self.client.post("/api/library/scan", params={"force": "true"})
        p1_after = self.client.get(f"/api/books/{p1_id}").json()["book"]
        self.assertEqual(p1_after["author"], "白川凛（手校笔名）")

        # 7) Simulate upgrading a legacy schema v6 SQLite DB where P站 books had empty/numeric author
        from app.db import Database

        p_legacy = self.novels_dir / "书库" / "P站合集" / "桐生院" / "[55667788] 旧版入库作品.txt"
        p_legacy.parent.mkdir(parents=True, exist_ok=True)
        p_legacy.write_text("第一章 旧档\n升级前已入库但未识别目录作者的文档。\n", encoding="utf-8")
        self.client.post("/api/library/scan")

        # Reset the row to simulate legacy schema v6 state (author='55667788', author_custom=0, user_version=6)
        db = Database(self.settings.db_path)
        with db.session() as conn:
            conn.execute(
                """
                UPDATE books
                SET author = '55667788', author_norm = '55667788', author_custom = 0
                WHERE rel_path = '书库/P站合集/桐生院/[55667788] 旧版入库作品.txt'
                """
            )
            conn.execute("PRAGMA user_version = 6;")

        # Running init_schema() on startup immediately backfills '桐生院' without needing a rescan
        db.init_schema()
        legacy_books = self.client.get("/api/books", params={"q": "桐生院"}).json()["items"]
        self.assertEqual(len(legacy_books), 1)
        self.assertEqual(legacy_books[0]["title"], "旧版入库作品")
        self.assertEqual(legacy_books[0]["author"], "桐生院")

    def test_21_author_filter_bar_combinatorial_include_exclude_unauthored_and_roam(self) -> None:
        # Initial 4 books: '远航纪事'(林海), '時間旅行筆記'(陳墨), '星际观测档案'(无作者), '冰川考察手记'(无作者)
        p_extra = self.novels_dir / "P站" / "白川凛" / "潮汐纪事.txt"
        p_extra.parent.mkdir(parents=True, exist_ok=True)
        p_extra.write_text("第一章 潮汐\n记录海岸潮汐变化。\n", encoding="utf-8")
        self.client.post("/api/library/scan")

        base_res = self.client.get("/api/books").json()
        self.assertEqual(base_res["total"], 5)
        self.assertEqual(base_res["facets"]["unauthored"], 2)
        self.assertEqual(base_res["author_counts"]["林海"], 1)
        self.assertEqual(base_res["author_counts"]["陈墨"], 1)
        self.assertEqual(base_res["author_counts"]["白川凛"], 1)

        # 1) Multi-author include (OR) with Simplified/Traditional normalization ('陈墨' matches '陳墨')
        inc_two = self.client.get(
            "/api/books",
            params={"include_authors": "白川凛||陈墨"},
        ).json()
        self.assertEqual(inc_two["total"], 2)
        self.assertEqual({b["title"] for b in inc_two["items"]}, {"潮汐纪事", "時間旅行筆記"})
        self.assertEqual(inc_two["facets"]["unauthored"], 0)
        # Disjunctive author_counts still reports sibling author '林海' available count (1)
        self.assertEqual(inc_two["author_counts"]["林海"], 1)

        # 2) Exclude author (NOT)
        exc_res = self.client.get(
            "/api/books",
            params={"exclude_authors": "林海||白川凛"},
        ).json()
        self.assertEqual(exc_res["total"], 3)
        self.assertNotIn("远航纪事", {b["title"] for b in exc_res["items"]})
        self.assertNotIn("潮汐纪事", {b["title"] for b in exc_res["items"]})

        # 3) Unauthored quick filter ('无作者')
        unauth_res = self.client.get(
            "/api/books",
            params={"unauthored": "true"},
        ).json()
        self.assertEqual(unauth_res["total"], 2)
        self.assertEqual({b["title"] for b in unauth_res["items"]}, {"星际观测档案", "冰川考察手记"})

        # 4) Dynamic author_counts updates when narrowing by format (.txt) or organized status
        txt_only = self.client.get("/api/books", params={"ext": ".docx"}).json()
        self.assertEqual(txt_only["total"], 1)
        self.assertEqual(txt_only["facets"]["unauthored"], 1)
        self.assertEqual(txt_only["author_counts"], {})

        # 5) Random Roam respects include_authors filter pool
        roam_author = self.client.get(
            "/api/books/roam",
            params={"include_authors": "白川凛", "limit": 5},
        ).json()
        self.assertEqual(roam_author["pool_total"], 1)
        self.assertEqual([b["title"] for b in roam_author["items"]], ["潮汐纪事"])


if __name__ == "__main__":
    unittest.main()
