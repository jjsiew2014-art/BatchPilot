use crate::config::AppPaths;
use chrono::Utc;
use sqlx::sqlite::{SqliteConnectOptions, SqliteJournalMode, SqlitePoolOptions, SqliteSynchronous};
use sqlx::{Executor, Row, SqlitePool};
use std::path::{Path, PathBuf};
use std::str::FromStr;
use std::time::Duration;
use thiserror::Error;

const MIGRATION_001: &str = include_str!("../../../../migrations/001_initial.sql");
const MIGRATION_002: &str = include_str!("../../../../migrations/002_indexes.sql");
const MIGRATION_003: &str = include_str!("../../../../migrations/003_phase2_ai_and_descriptions.sql");
const MIGRATION_004: &str = include_str!("../../../../migrations/004_phase2_indexes.sql");
const MIGRATION_005: &str = include_str!("../../../../migrations/005_phase3_scheduler.sql");
const MIGRATION_006: &str = include_str!("../../../../migrations/006_phase3_indexes.sql");
const MIGRATION_007: &str = include_str!("../../../../migrations/007_phase4_upload_engine.sql");
const MIGRATION_008: &str = include_str!("../../../../migrations/008_phase4_indexes.sql");
const MIGRATION_009: &str = include_str!("../../../../migrations/009_phase5_automation_and_ops.sql");
const MIGRATION_010: &str = include_str!("../../../../migrations/010_phase5_indexes.sql");
const MIGRATION_011: &str = include_str!("../../../../migrations/011_quick_upload_workspace.sql");
const MIGRATION_012: &str = include_str!("../../../../migrations/012_quick_upload_indexes.sql");
const MIGRATION_013: &str = include_str!("../../../../migrations/013_shared_google_accounts.sql");
const MIGRATION_014: &str = include_str!("../../../../migrations/014_duplicate_detection_indexes.sql");
const MIGRATION_015: &str = include_str!("../../../../migrations/015_upload_task_premiere.sql");
const MIGRATION_016: &str = include_str!("../../../../migrations/016_channel_playlists_sort_order.sql");
const MIGRATION_017: &str = include_str!("../../../../migrations/017_upload_task_multi_playlists.sql");
const MIGRATION_018: &str = include_str!("../../../../migrations/018_upload_task_altered_content.sql");
const MIGRATION_019: &str = include_str!("../../../../migrations/019_channel_metadata_cache.sql");
const MIGRATION_020: &str = include_str!("../../../../migrations/020_auto_upload_start_time.sql");
const MIGRATION_021: &str = include_str!("../../../../migrations/021_quick_upload_presets.sql");

struct MigrationSpec {
    version: i64,
    name: &'static str,
    sql: &'static str,
}

const MIGRATIONS: &[MigrationSpec] = &[
    MigrationSpec {
        version: 1,
        name: "001_initial",
        sql: MIGRATION_001,
    },
    MigrationSpec {
        version: 2,
        name: "002_indexes",
        sql: MIGRATION_002,
    },
    MigrationSpec {
        version: 3,
        name: "003_phase2_ai_and_descriptions",
        sql: MIGRATION_003,
    },
    MigrationSpec {
        version: 4,
        name: "004_phase2_indexes",
        sql: MIGRATION_004,
    },
    MigrationSpec {
        version: 5,
        name: "005_phase3_scheduler",
        sql: MIGRATION_005,
    },
    MigrationSpec {
        version: 6,
        name: "006_phase3_indexes",
        sql: MIGRATION_006,
    },
    MigrationSpec {
        version: 7,
        name: "007_phase4_upload_engine",
        sql: MIGRATION_007,
    },
    MigrationSpec {
        version: 8,
        name: "008_phase4_indexes",
        sql: MIGRATION_008,
    },
    MigrationSpec {
        version: 9,
        name: "009_phase5_automation_and_ops",
        sql: MIGRATION_009,
    },
    MigrationSpec {
        version: 10,
        name: "010_phase5_indexes",
        sql: MIGRATION_010,
    },
    MigrationSpec {
        version: 11,
        name: "011_quick_upload_workspace",
        sql: MIGRATION_011,
    },
    MigrationSpec {
        version: 12,
        name: "012_quick_upload_indexes",
        sql: MIGRATION_012,
    },
    MigrationSpec {
        version: 13,
        name: "013_shared_google_accounts",
        sql: MIGRATION_013,
    },
    MigrationSpec {
        version: 14,
        name: "014_duplicate_detection_indexes",
        sql: MIGRATION_014,
    },
    MigrationSpec {
        version: 15,
        name: "015_upload_task_premiere",
        sql: MIGRATION_015,
    },
    MigrationSpec {
        version: 16,
        name: "016_channel_playlists_sort_order",
        sql: MIGRATION_016,
    },
    MigrationSpec {
        version: 17,
        name: "017_upload_task_multi_playlists",
        sql: MIGRATION_017,
    },
    MigrationSpec {
        version: 18,
        name: "018_upload_task_altered_content",
        sql: MIGRATION_018,
    },
    MigrationSpec {
        version: 19,
        name: "019_channel_metadata_cache",
        sql: MIGRATION_019,
    },
    MigrationSpec {
        version: 20,
        name: "020_auto_upload_start_time",
        sql: MIGRATION_020,
    },
    MigrationSpec {
        version: 21,
        name: "021_quick_upload_presets",
        sql: MIGRATION_021,
    },
];

#[derive(Debug, Error)]
pub enum DatabaseError {
    #[error("SQLite error: {0}")]
    Sqlx(#[from] sqlx::Error),
    #[error("I/O error during database operation: {0}")]
    Io(#[from] std::io::Error),
}

struct DatabaseContentStats {
    domain_records: i64,
    settings_count: i64,
    legacy_migrated_flag: bool,
}

#[derive(Debug, Clone)]
pub struct Database {
    pool: SqlitePool,
    db_path: PathBuf,
    backups_dir: PathBuf,
}

impl Database {
    /// Opens SQLite with Foreign Keys enabled, WAL mode, busy timeout, runs pending migrations
    /// (with pre-migration safety backup for existing DBs), seeds defaults, and recovers interrupted jobs.
    pub async fn connect_and_migrate(paths: &AppPaths) -> Result<Self, DatabaseError> {
        paths.ensure_directories().map_err(|e| {
            DatabaseError::Io(std::io::Error::new(
                std::io::ErrorKind::Other,
                e.to_string(),
            ))
        })?;

        let migrated_from_legacy = Self::migrate_legacy_database_if_needed(paths).await?;

        let db_url = format!("sqlite://{}", paths.database_file.display());
        let options = SqliteConnectOptions::from_str(&db_url)?
            .create_if_missing(true)
            .foreign_keys(true)
            .journal_mode(SqliteJournalMode::Wal)
            .synchronous(SqliteSynchronous::Normal)
            .busy_timeout(Duration::from_secs(5));

        let pool = SqlitePoolOptions::new()
            .max_connections(8)
            .connect_with(options)
            .await?;

        sqlx::query("PRAGMA foreign_keys = ON;").execute(&pool).await?;

        let db = Self {
            pool,
            db_path: paths.database_file.clone(),
            backups_dir: paths.backups_dir.clone(),
        };
        db.run_migrations().await?;
        db.seed_defaults().await?;
        if migrated_from_legacy {
            db.record_legacy_migration_marker().await?;
        }
        db.recover_interrupted_jobs_on_startup().await?;
        db.recover_interrupted_schedules_on_startup().await?;
        db.recover_interrupted_uploads_on_startup().await?;
        Ok(db)
    }

    pub fn pool(&self) -> &SqlitePool {
        &self.pool
    }

    pub fn db_path(&self) -> &Path {
        &self.db_path
    }

    /// Flushes WAL changes into the main SQLite database file and closes the connection pool cleanly.
    pub async fn checkpoint_and_close(&self) {
        if let Err(err) = sqlx::query("PRAGMA wal_checkpoint(TRUNCATE);")
            .execute(&self.pool)
            .await
        {
            tracing::warn!(error = %err, "Failed running shutdown WAL checkpoint");
        }
        self.pool.close().await;
    }

    async fn inspect_database_stats(db_path: &Path) -> DatabaseContentStats {
        let mut stats = DatabaseContentStats {
            domain_records: 0,
            settings_count: 0,
            legacy_migrated_flag: false,
        };
        if !db_path.is_file() {
            return stats;
        }
        let db_url = format!("sqlite://{}", db_path.display());
        let Ok(options) = SqliteConnectOptions::from_str(&db_url) else {
            return stats;
        };
        let Ok(pool) = SqlitePoolOptions::new()
            .max_connections(1)
            .connect_with(
                options
                    .create_if_missing(false)
                    .busy_timeout(Duration::from_secs(5)),
            )
            .await
        else {
            return stats;
        };

        for table in [
            "channels",
            "videos",
            "upload_tasks",
            "schedules",
            "quick_upload_drafts",
            "watch_folders",
            "batches",
            "channel_playlists",
            "tag_templates",
        ] {
            let exists: Option<(String,)> = sqlx::query_as(
                "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
            )
            .bind(table)
            .fetch_optional(&pool)
            .await
            .unwrap_or(None);
            if exists.is_some() {
                let sql = format!("SELECT COUNT(*) FROM {table}");
                let count: (i64,) = sqlx::query_as(&sql).fetch_one(&pool).await.unwrap_or((0,));
                stats.domain_records += count.0;
            }
        }

        let has_settings: Option<(String,)> = sqlx::query_as(
            "SELECT name FROM sqlite_master WHERE type='table' AND name = 'settings'",
        )
        .fetch_optional(&pool)
        .await
        .unwrap_or(None);
        if has_settings.is_some() {
            let sc: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM settings")
                .fetch_one(&pool)
                .await
                .unwrap_or((0,));
            stats.settings_count = sc.0;
            let flag: Option<(i64,)> = sqlx::query_as(
                "SELECT 1 FROM settings WHERE key = 'core.legacy_db_migrated' LIMIT 1",
            )
            .fetch_optional(&pool)
            .await
            .unwrap_or(None);
            stats.legacy_migrated_flag = flag.is_some();
        }

        pool.close().await;
        stats
    }

    async fn migrate_legacy_database_if_needed(paths: &AppPaths) -> Result<bool, DatabaseError> {
        let legacy_db = paths
            .database_dir
            .join(concat!("yt_", "batch_", "studio.db"));
        if !legacy_db.is_file() {
            return Ok(false);
        }

        let should_migrate = if !paths.database_file.exists() {
            true
        } else {
            let new_stats = Self::inspect_database_stats(&paths.database_file).await;
            if new_stats.legacy_migrated_flag || new_stats.domain_records > 0 {
                false
            } else {
                let legacy_stats = Self::inspect_database_stats(&legacy_db).await;
                legacy_stats.domain_records > 0
                    || legacy_stats.settings_count > new_stats.settings_count
            }
        };

        if !should_migrate {
            return Ok(false);
        }

        let temp_path = paths.database_dir.join("batchpilot.db.migrating");
        if temp_path.exists() {
            let _ = std::fs::remove_file(&temp_path);
        }

        let legacy_url = format!("sqlite://{}", legacy_db.display());
        let legacy_options = SqliteConnectOptions::from_str(&legacy_url)?
            .create_if_missing(false)
            .busy_timeout(Duration::from_secs(5));
        let legacy_pool = SqlitePoolOptions::new()
            .max_connections(1)
            .connect_with(legacy_options)
            .await?;

        let escaped = temp_path.to_string_lossy().replace('\'', "''");
        let vacuum_sql = format!("VACUUM INTO '{escaped}'");
        let vacuum_res = sqlx::query(&vacuum_sql).execute(&legacy_pool).await;
        legacy_pool.close().await;
        if let Err(err) = vacuum_res {
            let _ = std::fs::remove_file(&temp_path);
            return Err(DatabaseError::Sqlx(err));
        }

        let integrity_ok = Self::verify_sqlite_file(&temp_path).await.unwrap_or(false);
        if !integrity_ok {
            let _ = std::fs::remove_file(&temp_path);
            return Err(DatabaseError::Io(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                "Migrated legacy database failed SQLite integrity check",
            )));
        }

        if paths.database_file.exists() {
            let stamp = Utc::now().format("%Y%m%dT%H%M%SZ");
            let pre_backup = paths
                .backups_dir
                .join(format!("batchpilot_pre_legacy_migration_{stamp}.db"));
            let _ = std::fs::copy(&paths.database_file, &pre_backup);
            let _ = std::fs::remove_file(&paths.database_file);
        }
        for suffix in ["-wal", "-shm"] {
            let sidecar = PathBuf::from(format!("{}{}", paths.database_file.display(), suffix));
            if sidecar.exists() {
                let _ = std::fs::remove_file(&sidecar);
            }
        }

        std::fs::rename(&temp_path, &paths.database_file)?;
        Ok(true)
    }

    async fn record_legacy_migration_marker(&self) -> Result<(), DatabaseError> {
        let now = Utc::now().to_rfc3339();
        sqlx::query(
            "INSERT INTO settings (key, value_json, updated_at)
             VALUES ('core.legacy_db_migrated', 'true', ?)
             ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
        )
        .bind(&now)
        .execute(&self.pool)
        .await?;

        let channels: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM channels")
            .fetch_one(&self.pool)
            .await
            .unwrap_or((0,));
        let videos: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM videos")
            .fetch_one(&self.pool)
            .await
            .unwrap_or((0,));
        let upload_tasks: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM upload_tasks")
            .fetch_one(&self.pool)
            .await
            .unwrap_or((0,));
        let settings: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM settings")
            .fetch_one(&self.pool)
            .await
            .unwrap_or((0,));

        tracing::info!(
            db = %self.db_path.display(),
            channels = channels.0,
            videos = videos.0,
            upload_tasks = upload_tasks.0,
            settings = settings.0,
            "Migrated legacy database into batchpilot.db via VACUUM INTO"
        );
        Ok(())
    }

    async fn run_migrations(&self) -> Result<(), DatabaseError> {
        sqlx::query(
            "CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            );",
        )
        .execute(&self.pool)
        .await?;

        let applied_count: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM schema_migrations")
            .fetch_one(&self.pool)
            .await?;

        let mut backup_created_for_upgrade = false;

        for migration in MIGRATIONS {
            let existing: Option<(i64,)> =
                sqlx::query_as("SELECT version FROM schema_migrations WHERE version = ?")
                    .bind(migration.version)
                    .fetch_optional(&self.pool)
                    .await?;

            if existing.is_some() {
                continue;
            }

            // Create an automatic pre-migration safety backup when upgrading an existing database
            if applied_count.0 > 0 && !backup_created_for_upgrade {
                let label = format!("pre_migration_v{}", migration.version);
                if let Err(err) = self.create_backup(Some(&label)).await {
                    tracing::warn!(error = %err, "Pre-migration backup failed; proceeding carefully");
                }
                backup_created_for_upgrade = true;
            }

            let mut tx = self.pool.begin().await?;
            tx.execute(migration.sql).await?;
            sqlx::query(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            )
            .bind(migration.version)
            .bind(migration.name)
            .bind(Utc::now().to_rfc3339())
            .execute(&mut *tx)
            .await?;
            tx.commit().await?;
            tracing::info!(
                version = migration.version,
                name = migration.name,
                "Applied SQLite migration"
            );
        }

        Ok(())
    }

    /// Seeds sensible default templates, Mock AI Provider, and factual default prompt preset if absent.
    async fn seed_defaults(&self) -> Result<(), DatabaseError> {
        let now = Utc::now().to_rfc3339();

        // 1. Default template + version 1
        let tpl_count: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM description_templates")
            .fetch_one(&self.pool)
            .await?;
        if tpl_count.0 == 0 {
            let tpl_id = uuid::Uuid::new_v4().to_string();
            let default_tpl = "{{ title }}\n{% if artist %}Original Artist: {{ artist }}\n{% endif %}{% if album %}Album: {{ album }}\n{% endif %}{% if year %}Year: {{ year }}\n{% endif %}\n{% if lyrics %}{{ lyrics }}\n{% endif %}{% if custom_text %}\n{{ custom_text }}\n{% endif %}\n{% if channel_name %}Subscribe to {{ channel_name }} for more music.\n{% endif %}---\nFile: {{ filename }}\nUpload Date: {{ upload_date }}";
            sqlx::query(
                "INSERT INTO description_templates (id, name, category, description, content, is_default, channel_id, current_version, created_at, updated_at)
                 VALUES (?, ?, 'Music', 'Default music & lyrics description template', ?, 1, NULL, 1, ?, ?)",
            )
            .bind(&tpl_id)
            .bind("Standard Music / Lyrics Template")
            .bind(default_tpl)
            .bind(&now)
            .bind(&now)
            .execute(&self.pool)
            .await?;

            sqlx::query(
                "INSERT INTO description_template_versions (id, template_id, version_number, name, category, content, created_at)
                 VALUES (?, ?, 1, ?, 'Music', ?, ?)",
            )
            .bind(uuid::Uuid::new_v4().to_string())
            .bind(&tpl_id)
            .bind("Standard Music / Lyrics Template")
            .bind(default_tpl)
            .bind(&now)
            .execute(&self.pool)
            .await?;
        }

        // 2. Default Mock AI Provider + cached model (always available offline for testing)
        let prov_count: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM ai_providers")
            .fetch_one(&self.pool)
            .await?;
        if prov_count.0 == 0 {
            let prov_id = uuid::Uuid::new_v4().to_string();
            sqlx::query(
                "INSERT INTO ai_providers (
                    id, name, provider_type, base_url, default_model, credential_ref,
                    timeout_seconds, max_retries, default_concurrency, custom_headers_json,
                    is_enabled, is_default, last_tested_at, last_test_status, last_test_message,
                    created_at, updated_at
                ) VALUES (?, 'Mock AI Provider (Offline)', 'mock', '', 'mock-deterministic-v1', NULL,
                          30.0, 1, 1, '{}', 1, 1, ?, 'ok', 'Built-in deterministic mock provider', ?, ?)",
            )
            .bind(&prov_id)
            .bind(&now)
            .bind(&now)
            .bind(&now)
            .execute(&self.pool)
            .await?;

            sqlx::query(
                "INSERT INTO ai_models (id, provider_id, model_id, display_name, context_length, metadata_json, discovered_at)
                 VALUES (?, ?, 'mock-deterministic-v1', 'Mock Deterministic v1', 8192, '{}', ?)",
            )
            .bind(uuid::Uuid::new_v4().to_string())
            .bind(&prov_id)
            .bind(&now)
            .execute(&self.pool)
            .await?;
        }

        // 3. Default Factual Music Prompt Preset + version 1
        let prompt_count: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM ai_prompt_presets")
            .fetch_one(&self.pool)
            .await?;
        if prompt_count.0 == 0 {
            let preset_id = uuid::Uuid::new_v4().to_string();
            let sys_prompt = "You are a professional YouTube music content writer.\n\nGenerate an engaging YouTube video description.\n\nRules:\n1. Use the provided video title.\n2. Use supplied lyrics only when relevant.\n3. Never invent artist credits or copyright ownership.\n4. Keep the description natural and readable.\n5. Include relevant hashtags only when appropriate.\n6. Avoid unnecessary repetition.\n7. Follow the selected channel's writing style.\n8. Do not invent album names, release dates, composers, record labels, or historical facts.\n9. Never claim 'Official Music Video' unless explicitly provided.\n10. If information is unavailable, omit it rather than guessing.";
            let user_prompt = "Video Title: {{ title }}\n{% if artist %}Artist: {{ artist }}\n{% endif %}{% if album %}Album: {{ album }}\n{% endif %}{% if year %}Year: {{ year }}\n{% endif %}Channel: {{ channel_name }}\nWriting Style: {{ writing_style }}\nLanguage: {{ language_preference }}\nHashtag Rules: {{ hashtag_rules }}\n{% if fixed_intro %}Fixed Channel Intro: {{ fixed_intro }}\n{% endif %}{% if copyright_notice %}User Copyright Notice: {{ copyright_notice }}\n{% endif %}{% if custom_instructions %}Channel Instructions: {{ custom_instructions }}\n{% endif %}{% if custom_text %}Additional Notes: {{ custom_text }}\n{% endif %}\nLyrics / Caption Input:\n{{ lyrics }}\n\n{% if template_rendered %}Base Template Structure:\n{{ template_rendered }}\n{% endif %}\nWrite the YouTube description draft using ONLY the supplied facts.";

            sqlx::query(
                "INSERT INTO ai_prompt_presets (
                    id, name, category, system_prompt, user_prompt, channel_id, is_default,
                    current_version, created_at, updated_at
                ) VALUES (?, 'Factual Music Writer (Default)', 'Music', ?, ?, NULL, 1, 1, ?, ?)",
            )
            .bind(&preset_id)
            .bind(sys_prompt)
            .bind(user_prompt)
            .bind(&now)
            .bind(&now)
            .execute(&self.pool)
            .await?;

            sqlx::query(
                "INSERT INTO ai_prompt_preset_versions (id, preset_id, version_number, system_prompt, user_prompt, created_at)
                 VALUES (?, ?, 1, ?, ?, ?)",
            )
            .bind(uuid::Uuid::new_v4().to_string())
            .bind(&preset_id)
            .bind(sys_prompt)
            .bind(user_prompt)
            .bind(&now)
            .execute(&self.pool)
            .await?;
        }

        // 4. Default Phase 3 Schedule Templates if empty
        let stpl_count: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM schedule_templates")
            .fetch_one(&self.pool)
            .await?;
        if stpl_count.0 == 0 {
            let defaults = [
                (
                    "Daily MV Schedule",
                    "Publish 1 video daily at 18:00 Asia/Kuala_Lumpur",
                    r#"{"timezone":"Asia/Kuala_Lumpur","allowed_days":[1,2,3,4,5,6,7],"preferred_times":["18:00"],"max_per_day":1,"max_per_week":7,"min_interval_minutes":1440,"strategy":"sequential","blackout_dates":[],"planning_horizon_days":30,"require_approved_description":true}"#,
                ),
                (
                    "MWF Classic Rotation",
                    "Monday, Wednesday, Friday at 12:00 with Round Robin channel rotation",
                    r#"{"timezone":"Asia/Kuala_Lumpur","allowed_days":[1,3,5],"preferred_times":["12:00"],"max_per_day":1,"max_per_week":3,"min_interval_minutes":1440,"strategy":"round_robin","blackout_dates":[],"planning_horizon_days":30,"require_approved_description":true}"#,
                ),
                (
                    "Weekend Music Schedule",
                    "Saturday and Sunday at 15:00 UTC",
                    r#"{"timezone":"UTC","allowed_days":[6,7],"preferred_times":["15:00"],"max_per_day":1,"max_per_week":2,"min_interval_minutes":1440,"strategy":"sequential","blackout_dates":[],"planning_horizon_days":30,"require_approved_description":true}"#,
                ),
            ];
            for (name, desc, cfg) in defaults {
                sqlx::query(
                    "INSERT INTO schedule_templates (id, name, description, config_json, created_at, updated_at)
                     VALUES (?, ?, ?, ?, ?, ?)",
                )
                .bind(uuid::Uuid::new_v4().to_string())
                .bind(name)
                .bind(desc)
                .bind(cfg)
                .bind(&now)
                .bind(&now)
                .execute(&self.pool)
                .await?;
            }
        }

        // 5. Default Phase 5 Notification Preferences singleton row
        let np_count: (i64,) = sqlx::query_as("SELECT COUNT(*) FROM notification_preferences WHERE id = 'default'")
            .fetch_one(&self.pool)
            .await?;
        if np_count.0 == 0 {
            sqlx::query(
                "INSERT INTO notification_preferences (
                    id, enabled, desktop_enabled, sound_enabled,
                    new_video_imported, description_matched, upload_started,
                    upload_completed, video_published, upload_failed,
                    authentication_required, manual_attention_required,
                    recovery_completed, report_generated, updated_at
                ) VALUES ('default', 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, ?)",
            )
            .bind(&now)
            .execute(&self.pool)
            .await?;
        }

        // 6. Default Auto-Upload Start Time settings (silent background by default)
        for (key, value_json) in [
            ("auto_upload.window_mode", r#""background""#),
            ("auto_upload.prevent_sleep", "true"),
            ("auto_upload.minimize_to_tray_on_close", "true"),
            ("auto_upload.misfire_grace_minutes", "30"),
        ] {
            sqlx::query(
                "INSERT OR IGNORE INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
            )
            .bind(key)
            .bind(value_json)
            .bind(&now)
            .execute(&self.pool)
            .await?;
        }

        Ok(())
    }

    /// Recovers stale locks or `executing` scheduled publications left behind by an unexpected exit.
    pub async fn recover_interrupted_schedules_on_startup(&self) -> Result<u64, DatabaseError> {
        let now = Utc::now().to_rfc3339();
        let mut tx = self.pool.begin().await?;

        let recovered_exec = sqlx::query(
            "UPDATE scheduled_publications
             SET status = 'requires_attention',
                 lock_owner = NULL,
                 locked_at = NULL,
                 updated_at = ?
             WHERE status = 'executing'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        let cleared_locks = sqlx::query(
            "UPDATE scheduled_publications
             SET lock_owner = NULL, locked_at = NULL, updated_at = ?
             WHERE lock_owner IS NOT NULL AND status != 'executing'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        tx.commit().await?;

        let total = recovered_exec.rows_affected() + cleared_locks.rows_affected();
        if total > 0 {
            tracing::warn!(
                executing_recovered = recovered_exec.rows_affected(),
                locks_cleared = cleared_locks.rows_affected(),
                "Recovered interrupted Phase 3 scheduled publications on startup"
            );
        }
        Ok(total)
    }

    /// Recovers interrupted Phase 4 upload tasks/attempts and clears stale locks on startup.
    /// Never blindly restarts an uncertain upload; moves interrupted active uploads to `requires_attention`.
    pub async fn recover_interrupted_uploads_on_startup(&self) -> Result<u64, DatabaseError> {
        let now = Utc::now().to_rfc3339();
        let mut tx = self.pool.begin().await?;

        let interrupted_ids: Vec<(String, String)> = sqlx::query_as(
            "SELECT id, upload_stage FROM upload_tasks
             WHERE upload_stage IN (
                'preparing', 'browser_starting', 'authenticating',
                'uploading', 'processing', 'details_saving',
                'thumbnail_saving', 'visibility_configuring', 'verifying'
             ) OR lock_owner IS NOT NULL",
        )
        .fetch_all(&mut *tx)
        .await?;

        let mut recovered = 0u64;
        for (task_id, prev_stage) in &interrupted_ids {
            sqlx::query(
                "UPDATE upload_tasks
                 SET state = 'requires_attention',
                     upload_stage = 'requires_attention',
                     recovery_status = 'interrupted',
                     last_recovery_decision = 'Startup recovery detected interrupted task; inspect remote YouTube Studio state before retrying.',
                     lock_owner = NULL,
                     locked_at = NULL,
                     error_code = COALESCE(error_code, 'APP_INTERRUPTED'),
                     error_message = COALESCE(error_message, 'Upload interrupted by application restart; inspect remote YouTube Studio state before retrying.'),
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&now)
            .bind(task_id)
            .execute(&mut *tx)
            .await?;

            sqlx::query(
                "INSERT INTO upload_logs (id, task_id, session_id, level, message, from_state, to_state, created_at)
                 VALUES (?, ?, NULL, 'warn', ?, ?, 'requires_attention', ?)",
            )
            .bind(uuid::Uuid::new_v4().to_string())
            .bind(task_id)
            .bind(format!(
                "Startup recovery: upload interrupted during stage '{prev_stage}'; paused to requires_attention to prevent duplicate upload."
            ))
            .bind(prev_stage)
            .bind(&now)
            .execute(&mut *tx)
            .await?;

            sqlx::query(
                "INSERT INTO recovery_events (
                    id, task_id, session_id, action, previous_stage, new_stage,
                    recommendation, file_exists, sha256_verified, channel_verified, profile_verified,
                    remote_video_id, decision_reason, details_json, created_at
                ) VALUES (?, ?, NULL, 'startup_scan', ?, 'requires_attention',
                          'pending_diagnostic', 0, 0, 0, 0, NULL, ?, '{}', ?)",
            )
            .bind(uuid::Uuid::new_v4().to_string())
            .bind(task_id)
            .bind(prev_stage)
            .bind(format!(
                "Upload was active in stage '{prev_stage}' when application stopped; marked interrupted for safe recovery inspection."
            ))
            .bind(&now)
            .execute(&mut *tx)
            .await?;

            recovered += 1;
        }

        sqlx::query(
            "UPDATE upload_attempts
             SET outcome = 'interrupted',
                 error_code = COALESCE(error_code, 'APP_INTERRUPTED'),
                 error_message = COALESCE(error_message, 'Application restarted during upload attempt'),
                 ended_at = COALESCE(ended_at, ?)
             WHERE outcome = 'running'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        sqlx::query(
            "UPDATE upload_sessions
             SET status = 'interrupted',
                 ended_at = COALESCE(ended_at, ?),
                 summary = CASE WHEN summary = '' THEN 'Interrupted by application restart' ELSE summary END
             WHERE status = 'running'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        tx.commit().await?;
        if recovered > 0 {
            tracing::warn!(recovered = recovered, "Recovered interrupted Phase 4 upload tasks on startup");
        }
        Ok(recovered)
    }

    /// On startup, detects any batch description jobs or items left in `running` state
    /// due to an unexpected shutdown and transitions them cleanly to `interrupted`.
    pub async fn recover_interrupted_jobs_on_startup(&self) -> Result<u64, DatabaseError> {
        let now = Utc::now().to_rfc3339();
        let mut tx = self.pool.begin().await?;

        let items = sqlx::query(
            "UPDATE description_job_items
             SET status = 'interrupted',
                 error_code = COALESCE(error_code, 'APP_INTERRUPTED'),
                 error_message = COALESCE(error_message, 'Application closed while item was generating; ready to resume or retry'),
                 updated_at = ?
             WHERE status = 'running'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        let jobs = sqlx::query(
            "UPDATE description_jobs
             SET status = 'interrupted', updated_at = ?
             WHERE status = 'running'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        // Also mark any video_descriptions stuck in `generating` as `failed` with recoverable message
        sqlx::query(
            "UPDATE video_descriptions
             SET status = CASE WHEN current_version_id IS NOT NULL THEN 'draft' ELSE 'failed' END,
                 last_error = 'Generation interrupted by application restart',
                 updated_at = ?
             WHERE status = 'generating'",
        )
        .bind(&now)
        .execute(&mut *tx)
        .await?;

        tx.commit().await?;

        let recovered = jobs.rows_affected() + items.rows_affected();
        if recovered > 0 {
            tracing::warn!(
                jobs = jobs.rows_affected(),
                items = items.rows_affected(),
                "Recovered interrupted Phase 2 batch generation jobs on startup"
            );
        }
        Ok(jobs.rows_affected())
    }

    /// Returns the list of applied migration versions.
    pub async fn applied_migrations(&self) -> Result<Vec<(i64, String, String)>, DatabaseError> {
        let rows = sqlx::query(
            "SELECT version, name, applied_at FROM schema_migrations ORDER BY version ASC",
        )
        .fetch_all(&self.pool)
        .await?;

        Ok(rows
            .into_iter()
            .map(|r| (r.get(0), r.get(1), r.get(2)))
            .collect())
    }

    /// Creates a consistent SQLite backup file inside `backups/` using `VACUUM INTO`
    /// and records metadata inside `application_backups` when present.
    pub async fn create_backup(&self, label: Option<&str>) -> Result<PathBuf, DatabaseError> {
        std::fs::create_dir_all(&self.backups_dir)?;
        let stamp = Utc::now().format("%Y%m%dT%H%M%SZ");
        let suffix = label
            .map(|l| {
                let clean: String = l
                    .chars()
                    .map(|c| {
                        if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                            c
                        } else {
                            '_'
                        }
                    })
                    .collect();
                format!("_{clean}")
            })
            .unwrap_or_default();
        let backup_path = self
            .backups_dir
            .join(format!("batchpilot_{stamp}{suffix}.db"));

        let escaped = backup_path.to_string_lossy().replace('\'', "''");
        let sql = format!("VACUUM INTO '{escaped}'");
        sqlx::query(&sql).execute(&self.pool).await?;

        let has_backups_table: Option<(String,)> = sqlx::query_as(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='application_backups'",
        )
        .fetch_optional(&self.pool)
        .await?;

        if has_backups_table.is_some() {
            let hash_res = crate::hashing::compute_sha256_streaming(&backup_path)
                .unwrap_or(crate::hashing::FileHashResult {
                    sha256: String::new(),
                    bytes_read: 0,
                });
            let schema_ver: (i64,) = sqlx::query_as("SELECT COALESCE(MAX(version), 0) FROM schema_migrations")
                .fetch_one(&self.pool)
                .await
                .unwrap_or((0,));
            let integrity_ok = Self::verify_sqlite_file(&backup_path).await.unwrap_or(false);
            let _ = sqlx::query(
                "INSERT INTO application_backups (id, label, file_path, file_size, sha256, schema_version, integrity_ok, created_at)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            )
            .bind(uuid::Uuid::new_v4().to_string())
            .bind(label.unwrap_or("manual"))
            .bind(crate::file_scanner::canonical_path_string(&backup_path))
            .bind(hash_res.bytes_read as i64)
            .bind(&hash_res.sha256)
            .bind(schema_ver.0)
            .bind(if integrity_ok { 1 } else { 0 })
            .bind(Utc::now().to_rfc3339())
            .execute(&self.pool)
            .await;
        }

        tracing::info!(backup = %backup_path.display(), "Database backup created");
        Ok(backup_path)
    }

    /// Runs SQLite `PRAGMA integrity_check` and `PRAGMA foreign_key_check` on the active database.
    pub async fn check_integrity(&self) -> Result<(bool, Vec<String>), DatabaseError> {
        let rows = sqlx::query("PRAGMA integrity_check;")
            .fetch_all(&self.pool)
            .await?;
        let mut messages: Vec<String> = rows.into_iter().map(|r| r.get::<String, _>(0)).collect();
        let fk_rows = sqlx::query("PRAGMA foreign_key_check;")
            .fetch_all(&self.pool)
            .await?;
        let fk_violations = fk_rows.len();
        if fk_violations > 0 {
            messages.push(format!("{fk_violations} foreign key violation(s) detected"));
        }
        let ok = messages.len() == 1
            && messages[0].eq_ignore_ascii_case("ok")
            && fk_violations == 0;
        Ok((ok, messages))
    }

    /// Verifies an arbitrary SQLite file via `PRAGMA integrity_check`.
    pub async fn verify_sqlite_file(path: &Path) -> Result<bool, DatabaseError> {
        if !path.is_file() {
            return Ok(false);
        }
        let db_url = format!("sqlite://{}", path.display());
        let options = SqliteConnectOptions::from_str(&db_url)?
            .read_only(true)
            .foreign_keys(true);
        let pool = SqlitePoolOptions::new()
            .max_connections(1)
            .connect_with(options)
            .await?;
        let rows = sqlx::query("PRAGMA integrity_check;")
            .fetch_all(&pool)
            .await?;
        let fk_rows = sqlx::query("PRAGMA foreign_key_check;")
            .fetch_all(&pool)
            .await?;
        pool.close().await;
        Ok(rows.len() == 1
            && rows[0].get::<String, _>(0).eq_ignore_ascii_case("ok")
            && fk_rows.is_empty())
    }

    /// Restores a backup SQLite file into a separate target path (never overwriting the active DB)
    /// and validates integrity + schema migrations on the restored database.
    pub async fn restore_backup_to(
        backup_path: &Path,
        target_path: &Path,
    ) -> Result<(bool, i64), DatabaseError> {
        if !backup_path.is_file() {
            return Err(DatabaseError::Io(std::io::Error::new(
                std::io::ErrorKind::NotFound,
                format!("Backup file not found: {}", backup_path.display()),
            )));
        }
        // Validate integrity BEFORE creating/modifying target_path so corrupt backups never leave dirty targets
        let source_ok = Self::verify_sqlite_file(backup_path).await?;
        if !source_ok {
            return Err(DatabaseError::Io(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                format!(
                    "Backup file failed SQLite integrity/foreign-key check: {}",
                    backup_path.display()
                ),
            )));
        }
        if let Some(parent) = target_path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        std::fs::copy(backup_path, target_path)?;
        let ok = Self::verify_sqlite_file(target_path).await?;
        if !ok {
            let _ = std::fs::remove_file(target_path);
            return Err(DatabaseError::Io(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                format!(
                    "Restored database failed SQLite integrity check: {}",
                    target_path.display()
                ),
            )));
        }
        let db_url = format!("sqlite://{}", target_path.display());
        let options = SqliteConnectOptions::from_str(&db_url)?.read_only(true);
        let pool = SqlitePoolOptions::new()
            .max_connections(1)
            .connect_with(options)
            .await?;
        let ver: (i64,) = sqlx::query_as("SELECT COALESCE(MAX(version), 0) FROM schema_migrations")
            .fetch_one(&pool)
            .await
            .unwrap_or((0,));
        pool.close().await;
        Ok((ok, ver.0))
    }
}
