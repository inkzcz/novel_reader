"""Application configuration with lightweight defaults for Docker / NAS deployment."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from app import __version__


@dataclass(frozen=True)
class Settings:
    app_version: str
    novels_dir: Path
    app_dir: Path
    db_path: Path
    cache_dir: Path
    port: int
    scan_on_startup: str
    filter_forum_lines: bool
    opencc_mode: str


def _resolve_default_db_path(app_dir: Path) -> Path:
    """Use library.sqlite3 as standard persistent DB filename, seamlessly migrating legacy novel_reader.db if present."""
    preferred = app_dir / "library.sqlite3"
    legacy = app_dir / "novel_reader.db"
    if not preferred.exists() and legacy.exists():
        app_dir.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(legacy), str(preferred))
            for suffix in ("-wal", "-shm"):
                leg_side = Path(str(legacy) + suffix)
                if leg_side.exists():
                    shutil.move(str(leg_side), str(preferred) + suffix)
        except OSError:
            return legacy
    return preferred


def load_settings() -> Settings:
    base_dir = Path(__file__).resolve().parent.parent

    default_novels = "/data/novels" if os.name != "nt" and Path("/data").exists() else str(base_dir / "data" / "novels")
    default_app = "/data/app" if os.name != "nt" and Path("/data").exists() else str(base_dir / "data" / "app")

    novels_dir = Path(os.getenv("NOVEL_READER_NOVELS_DIR", default_novels)).resolve()
    app_dir = Path(os.getenv("NOVEL_READER_APP_DIR", default_app)).resolve()

    explicit_db = os.getenv("NOVEL_READER_DB_PATH", "").strip()
    db_path = Path(explicit_db).resolve() if explicit_db else _resolve_default_db_path(app_dir).resolve()
    cache_dir = Path(os.getenv("NOVEL_READER_CACHE_DIR", str(app_dir / "cache"))).resolve()

    port = int(os.getenv("NOVEL_READER_PORT", "8080"))
    scan_on_startup = os.getenv("NOVEL_READER_SCAN_ON_STARTUP", "auto").strip().lower()
    filter_forum_lines = os.getenv("NOVEL_READER_FILTER_FORUM_LINES", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    opencc_mode = os.getenv("NOVEL_READER_OPENCC_MODE", "tw2sp").strip().lower()
    if opencc_mode not in {"tw2sp", "t2s", "hk2s"}:
        opencc_mode = "tw2sp"

    return Settings(
        app_version=__version__,
        novels_dir=novels_dir,
        app_dir=app_dir,
        db_path=db_path,
        cache_dir=cache_dir,
        port=port,
        scan_on_startup=scan_on_startup,
        filter_forum_lines=filter_forum_lines,
        opencc_mode=opencc_mode,
    )
