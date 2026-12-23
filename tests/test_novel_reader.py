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
            app_version="0.4.0",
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
            app_version="0.4.1",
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
            self.assertEqual(health["version"], "0.4.1")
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


if __name__ == "__main__":
    unittest.main()
