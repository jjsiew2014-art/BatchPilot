"""Database Integrity, WAL Crash Recovery, Backup/Restore & Migration Upgrade Tests (Section 4.6)."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services import CoreClient, CoreClientError

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "migrations"


def test_wal_crash_recovery_rollback_and_integrity(tmp_path: Path) -> None:
    """Normal restart + forced kill WAL recovery + uncommitted transaction rollback."""
    data_dir = tmp_path / "wal_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "WAL Test Channel", "url": "https://youtube.com/@wal"})
        vp = tmp_path / "wal_vid.mp4"
        vp.write_bytes(b"WAL_STRESS_VIDEO_BYTES")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
        vid = imp["imported"][0]

        integ1 = core.call("CHECK_DATABASE_INTEGRITY", {})
        assert integ1["integrity_ok"] is True
        db_path = Path(integ1["database_file"])
        assert db_path.is_file()

        # Simulate an interrupted raw SQLite transaction (never committed)
        conn = sqlite3.connect(str(db_path), timeout=5.0)
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("BEGIN;")
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO channels (id, name, url, is_enabled, notes, created_at, updated_at) "
                "VALUES ('uncommitted-id', 'Should Roll Back', '', 1, '', ?, ?)",
                (now, now),
            )
            # Deliberately close without commit!
        finally:
            conn.close()

        # Forcibly kill Core process while WAL is active
        assert core._proc is not None
        core._proc.kill()
        core._proc.wait(timeout=5)
    finally:
        core.stop()

    # Verify uncommitted row rolled back cleanly and WAL recovers on restart
    core2 = CoreClient(data_dir=data_dir)
    core2.start()
    try:
        integ2 = core2.call("CHECK_DATABASE_INTEGRITY", {})
        assert integ2["integrity_ok"] is True
        channels = core2.call("LIST_CHANNELS", {})["channels"]
        assert [c["id"] for c in channels] == [ch["id"]]

        # Verify SQLite PRAGMA foreign_key_check & journal_mode directly (read-only)
        ro = sqlite3.connect(str(Path(integ2["database_file"])))
        try:
            mode = ro.execute("PRAGMA journal_mode;").fetchone()[0]
            fk_issues = ro.execute("PRAGMA foreign_key_check;").fetchall()
            ic = ro.execute("PRAGMA integrity_check;").fetchone()[0]
            assert str(mode).lower() == "wal"
            assert fk_issues == []
            assert ic == "ok"
        finally:
            ro.close()

        # Verify duplicate detection remains intact after restart
        dup = core2.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
        assert len(dup["imported"]) == 0
        assert len(dup["duplicates_skipped"]) == 1
        assert core2.call("GET_VIDEO", {"id": vid["id"]})["sha256"] == vid["sha256"]
    finally:
        core2.stop()


def test_backup_creation_and_restore_to_isolated_temp_location(tmp_path: Path) -> None:
    """Backup creation + metadata registration + non-destructive restore to separate DB path."""
    data_dir = tmp_path / "backup_src"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Backup Channel A"})
        vp = tmp_path / "bk_vid.mp4"
        vp.write_bytes(b"BACKUP_PAYLOAD_BYTES")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
        vid = imp["imported"][0]

        bk = core.call("BACKUP_DATABASE", {"label": "pre_release_check"})
        backup_path = Path(bk["backup_path"])
        assert backup_path.is_file()

        backups = core.call("LIST_BACKUPS", {"limit": 20})["backups"]
        assert any(Path(b["file_path"]) == backup_path for b in backups)

        # Mutate live database AFTER backup to prove restore targets an isolated temp DB
        core.call("CREATE_CHANNEL", {"name": "Post-Backup Channel B"})
        assert len(core.call("LIST_CHANNELS", {})["channels"]) == 2

        restored_dir = tmp_path / "restored_appdata"
        (restored_dir / "database").mkdir(parents=True, exist_ok=True)
        restored_db_path = restored_dir / "database" / "batchpilot.db"

        res = core.call(
            "RESTORE_BACKUP_TO_TEMP",
            {"backup_path": str(backup_path), "target_path": str(restored_db_path)},
        )
        assert res["restored_ok"] is True
        assert res["schema_version"] == 15
        assert restored_db_path.is_file()

        # Live DB must still have both channels (untouched)
        assert len(core.call("LIST_CHANNELS", {})["channels"]) == 2
    finally:
        core.stop()

    # Boot a fresh Rust Core against the restored copy to verify full usability
    restored_core = CoreClient(data_dir=restored_dir)
    restored_core.start()
    try:
        assert restored_core.call("CHECK_DATABASE_INTEGRITY", {})["integrity_ok"] is True
        restored_channels = restored_core.call("LIST_CHANNELS", {})["channels"]
        assert len(restored_channels) == 1
        assert restored_channels[0]["id"] == ch["id"]
        assert restored_core.call("GET_VIDEO", {"id": vid["id"]})["sha256"] == vid["sha256"]
    finally:
        restored_core.stop()


def test_v8_phase4_to_v10_phase5_non_destructive_upgrade_and_corruption_guard(tmp_path: Path) -> None:
    """Migrate a genuine Phase 1-4 (schema v8) DB to v10 preserving every row & creating pre-migration backup."""
    legacy_dir = tmp_path / "legacy_v8_appdata"
    (legacy_dir / "database").mkdir(parents=True, exist_ok=True)
    db_file = legacy_dir / "database" / "batchpilot.db"

    now = datetime.now(timezone.utc).isoformat()
    v1_to_v8 = [
        (1, "001_initial", "001_initial.sql"),
        (2, "002_indexes", "002_indexes.sql"),
        (3, "003_phase2_ai_and_descriptions", "003_phase2_ai_and_descriptions.sql"),
        (4, "004_phase2_indexes", "004_phase2_indexes.sql"),
        (5, "005_phase3_scheduler", "005_phase3_scheduler.sql"),
        (6, "006_phase3_indexes", "006_phase3_indexes.sql"),
        (7, "007_phase4_upload_engine", "007_phase4_upload_engine.sql"),
        (8, "008_phase4_indexes", "008_phase4_indexes.sql"),
    ]

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        for ver, name, fname in v1_to_v8:
            sql_text = (MIGRATIONS_DIR / fname).read_text(encoding="utf-8")
            conn.executescript(sql_text)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (ver, name, now),
            )
        legacy_sha = hashlib.sha256(b"LEGACY_PHASE4_VIDEO").hexdigest()
        conn.execute(
            "INSERT INTO channels (id, name, url, is_enabled, notes, created_at, updated_at) "
            "VALUES ('ch-v8-1', 'Legacy Channel V8', 'https://youtube.com/@v8', 1, 'keep-me', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO browser_profiles (id, channel_id, profile_dir, status, auth_status, created_at, updated_at) "
            "VALUES ('bp-v8-1', 'ch-v8-1', ?, 'profile_available', 'authenticated', ?, ?)",
            (str(legacy_dir / "profiles" / "ch-v8-1"), now, now),
        )
        conn.execute(
            "INSERT INTO videos (id, filename, normalized_stem, file_path, file_size, sha256, extension, status, imported_at, updated_at) "
            "VALUES ('vid-v8-1', 'legacy_song.mp4', 'legacy_song', ?, 19, ?, 'mp4', 'imported', ?, ?)",
            (str(tmp_path / "legacy_song.mp4"), legacy_sha, now, now),
        )
        conn.commit()
    finally:
        conn.close()

    (legacy_dir / "profiles" / "ch-v8-1").mkdir(parents=True, exist_ok=True)
    (tmp_path / "legacy_song.mp4").write_bytes(b"LEGACY_PHASE4_VIDEO")

    # Boot Rust Core -> must auto-backup pre_migration_v9 and upgrade cleanly to v10!
    core = CoreClient(data_dir=legacy_dir)
    core.start()
    try:
        sys_info = core.call("GET_SYSTEM_INFO", {})
        assert sys_info["db_migration_version"] == 15
        assert core.call("CHECK_DATABASE_INTEGRITY", {})["integrity_ok"] is True

        # Pre-migration backup exists
        backup_files = list((legacy_dir / "backups").glob("*.db"))
        assert len(backup_files) >= 1

        # Existing Phase 1-4 data preserved 100%
        ch = core.call("GET_CHANNEL", {"id": "ch-v8-1"})
        assert ch["name"] == "Legacy Channel V8"
        assert ch["notes"] == "keep-me"
        vid = core.call("GET_VIDEO", {"id": "vid-v8-1"})
        assert vid["sha256"] == legacy_sha

        # Corrupt SQLite backup file must be rejected safely by RESTORE_BACKUP_TO_TEMP
        bad_backup = tmp_path / "corrupt_backup.db"
        bad_backup.write_bytes(b"NOT_A_VALID_SQLITE_DATABASE_HEADER_AT_ALL_0000")
        target_bad = tmp_path / "should_not_exist_restored.db"
        with pytest.raises(CoreClientError):
            core.call("RESTORE_BACKUP_TO_TEMP", {"backup_path": str(bad_backup), "target_path": str(target_bad)})
        assert not target_bad.exists()
    finally:
        core.stop()


def test_legacy_database_migrates_to_batchpilot_db_preserving_records_and_settings(tmp_path: Path) -> None:
    """Upgrading from pre-v1.0.5 legacy DB preserves WAL records & settings even when stale batchpilot.db has auto-saved settings."""
    # Seed a legacy DB file with channel, imported video, and settings
    legacy_dir = tmp_path / "upgrade_appdata"
    src_core = CoreClient(data_dir=legacy_dir)
    src_core.start()
    try:
        ch1 = src_core.call("CREATE_CHANNEL", {"name": "Preserved Channel"})
        src_core.call("SET_SETTING", {"key": "ui.language", "value": "zh_CN"})
        vp = tmp_path / "legacy_wal.mp4"
        vp.write_bytes(b"LEGACY_VIDEO_PAYLOAD")
        src_core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
    finally:
        src_core.stop()

    db_dir = legacy_dir / "database"
    new_db = db_dir / "batchpilot.db"
    legacy_db = db_dir / ("yt_" + "batch_" + "studio.db")
    new_db.rename(legacy_db)
    for suf in ("-wal", "-shm"):
        p = db_dir / f"batchpilot.db{suf}"
        if p.exists():
            p.rename(db_dir / f"{legacy_db.name}{suf}")

    # Write an uncheckpointed transaction directly into the legacy DB's WAL journal (must be captured by VACUUM INTO!)
    wal_conn = sqlite3.connect(str(legacy_db))
    wal_conn.execute("PRAGMA journal_mode=WAL;")
    wal_conn.execute(
        "INSERT INTO channels (id, name, url, is_enabled, notes, created_at, updated_at) "
        "VALUES ('ch-wal-only', 'WAL Channel', 'https://youtube.com/@wal', 1, 'wal-note', '2026-12-14T00:00:00Z', '2026-12-14T00:00:00Z')"
    )
    wal_conn.commit()
    wal_conn.close()

    # Simulate user having already launched an unpatched v1.0.5 once:
    # batchpilot.db exists with 0 domain records AND 1 auto-saved setting row (`quick_upload.last_folder_dir`)
    stale_conn = sqlite3.connect(str(new_db))
    stale_conn.execute("CREATE TABLE IF NOT EXISTS channels (id TEXT PRIMARY KEY)")
    stale_conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value_json TEXT, updated_at TEXT)")
    stale_conn.execute(
        "INSERT INTO settings (key, value_json, updated_at) VALUES ('quick_upload.last_folder_dir', '\"D:/Videos\"', '2026-12-15T00:00:00Z')"
    )
    stale_conn.commit()
    stale_conn.close()

    # Booting patched v1.0.5 must recover ALL legacy records + uncheckpointed WAL + settings into batchpilot.db
    upgraded = CoreClient(data_dir=legacy_dir)
    upgraded.start()
    try:
        channels = upgraded.call("LIST_CHANNELS", {})["channels"]
        names = {c["name"] for c in channels}
        assert names == {"Preserved Channel", "WAL Channel"}

        videos = upgraded.call("LIST_VIDEOS", {})["videos"]
        assert len(videos) == 1
        assert videos[0]["filename"] == "legacy_wal.mp4"

        settings_res = upgraded.call("GET_SETTINGS", {})
        assert settings_res["settings"]["ui.language"] == "zh_CN"
        assert settings_res["settings"]["core.legacy_db_migrated"] is True
        assert new_db.is_file()
        # Original legacy DB remains untouched on disk for rollback safety
        assert legacy_db.is_file()
        assert list((legacy_dir / "backups").glob("batchpilot_pre_legacy_migration_*.db"))

        # Delete all channels, then restart -> idempotency marker prevents re-importing legacy DB!
        for ch in channels:
            upgraded.call("DELETE_CHANNEL", {"id": ch["id"]})
    finally:
        upgraded.stop()

    restarted = CoreClient(data_dir=legacy_dir)
    restarted.start()
    try:
        assert restarted.call("LIST_CHANNELS", {})["channels"] == []
    finally:
        restarted.stop()

