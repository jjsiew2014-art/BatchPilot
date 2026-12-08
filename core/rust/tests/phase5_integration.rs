use chrono::Utc;
use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions};
use sqlx::Executor;
use std::str::FromStr;
use tempfile::TempDir;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::models::{ApproveDescriptionInput, CreateChannelInput, SaveDescriptionVersionInput};
use ytbs_core::phase5::models::{
    CreateReportJobInput, CreateWatchFolderInput, UpdateNotificationPreferencesInput,
};
use ytbs_core::phase5::{
    backup_service, notification_service, recovery_service, repo as p5_repo, reporting_service,
    watch_service,
};
use ytbs_core::services::{
    channel_service, description_v2_service, settings_service, video_service, AppContext,
};
use ytbs_core::upload::models::{
    CreateUploadTaskV4Input, RecordVerificationInput, UpdateUploadStageInput,
    UpsertChannelUploadSettingsInput,
};
use ytbs_core::upload::{repo as u_repo, service as u_service};

async fn make_ctx(tmp: &TempDir) -> AppContext {
    let paths = AppPaths::resolve(Some(tmp.path().join("appdata"))).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    AppContext::new(db, paths, EventBus::new(128))
}

#[tokio::test]
async fn phase5_upgrade_from_v8_database_and_backup_restore_integrity() {
    let tmp = TempDir::new().unwrap();
    let paths = AppPaths::resolve(Some(tmp.path().join("upgrade_appdata"))).unwrap();
    paths.ensure_directories().unwrap();

    // 1. Seed a genuine Phase 1-4 (schema v8) database
    let db_url = format!("sqlite://{}", paths.database_file.display());
    let opts = SqliteConnectOptions::from_str(&db_url)
        .unwrap()
        .create_if_missing(true)
        .foreign_keys(true);
    let pool = SqlitePoolOptions::new()
        .max_connections(1)
        .connect_with(opts)
        .await
        .unwrap();

    let v1_8: &[(i64, &str, &str)] = &[
        (1, "001_initial", include_str!("../../../migrations/001_initial.sql")),
        (2, "002_indexes", include_str!("../../../migrations/002_indexes.sql")),
        (3, "003_phase2_ai_and_descriptions", include_str!("../../../migrations/003_phase2_ai_and_descriptions.sql")),
        (4, "004_phase2_indexes", include_str!("../../../migrations/004_phase2_indexes.sql")),
        (5, "005_phase3_scheduler", include_str!("../../../migrations/005_phase3_scheduler.sql")),
        (6, "006_phase3_indexes", include_str!("../../../migrations/006_phase3_indexes.sql")),
        (7, "007_phase4_upload_engine", include_str!("../../../migrations/007_phase4_upload_engine.sql")),
        (8, "008_phase4_indexes", include_str!("../../../migrations/008_phase4_indexes.sql")),
    ];
    let now = Utc::now().to_rfc3339();
    for (v, name, sql) in v1_8 {
        pool.execute(*sql).await.unwrap();
        sqlx::query("INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)")
            .bind(v)
            .bind(name)
            .bind(&now)
            .execute(&pool)
            .await
            .unwrap();
    }
    sqlx::query(
        "INSERT INTO channels (id, name, url, is_enabled, notes, created_at, updated_at)
         VALUES ('ch-legacy', 'Legacy Phase4 Channel', '', 1, '', ?, ?)",
    )
    .bind(&now)
    .bind(&now)
    .execute(&pool)
    .await
    .unwrap();
    pool.close().await;

    // 2. Open through Database::connect_and_migrate -> creates pre_migration_v9 backup & upgrades to v10
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    let migs = db.applied_migrations().await.unwrap();
    assert_eq!(migs.len(), 15);
    let backups: Vec<_> = std::fs::read_dir(&paths.backups_dir)
        .unwrap()
        .filter_map(Result::ok)
        .collect();
    assert!(!backups.is_empty(), "Pre-migration backup must be created");

    let ctx = AppContext::new(db, paths.clone(), EventBus::new(64));
    let ch = channel_service::get_channel(&ctx, "ch-legacy").await.unwrap();
    assert_eq!(ch.name, "Legacy Phase4 Channel");

    let integ = backup_service::check_database_integrity(&ctx).await.unwrap();
    assert_eq!(integ["integrity_ok"], true);

    // 3. Create manual backup & restore into separate temp path (original DB untouched)
    let bres = settings_service::backup_database(&ctx, Some("verify_restore"))
        .await
        .unwrap();
    let bpath = bres["backup_path"].as_str().unwrap();
    let restore_target = tmp.path().join("restored_copy.db");
    let rres = backup_service::verify_and_restore_backup_to_temp(
        &ctx,
        bpath,
        &restore_target.to_string_lossy(),
    )
    .await
    .unwrap();
    assert_eq!(rres["restored_ok"], true);
    assert_eq!(rres["schema_version"], 15);

    let blist = backup_service::list_backups(&ctx, 20).await.unwrap();
    assert!(!blist.is_empty());
}

#[tokio::test]
async fn phase5_recovery_center_diagnostic_sha256_backoff_and_concurrency() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Recovery Test Ch".to_string(),
            url: "".to_string(),
            is_enabled: true,
            notes: "".to_string(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    // Verify per-channel upload_concurrency enforcement (default 1)
    let media_dir = tmp.path().join("media");
    std::fs::create_dir_all(&media_dir).unwrap();
    let v1 = media_dir.join("rec_01.mp4");
    let v2 = media_dir.join("rec_02.mp4");
    std::fs::write(&v1, b"VIDEO_ONE_BYTES_12345").unwrap();
    std::fs::write(&v2, b"VIDEO_TWO_BYTES_67890").unwrap();
    let imp = video_service::import_video_files(&ctx, vec![v1.clone(), v2.clone()], "test", false, false)
        .await
        .unwrap();
    let vid1 = imp.imported[0].id.clone();
    let vid2 = imp.imported[1].id.clone();

    for vid in [&vid1, &vid2] {
        let (_, ver) = description_v2_service::save_version(
            &ctx,
            SaveDescriptionVersionInput {
                video_id: vid.clone(),
                channel_id: ch.id.clone(),
                content: "Approved desc".to_string(),
                source_type: "MANUAL_EDIT".to_string(),
                provider_id: None,
                provider_name: None,
                model_name: None,
                prompt_preset_id: None,
                template_id: None,
                prompt_resolved: None,
                duration_ms: None,
                prompt_tokens: None,
                completion_tokens: None,
                total_tokens: None,
                finish_reason: None,
                title_input: Some(format!("Title {vid}")),
                artist_input: None,
                album_input: None,
                year_input: None,
                custom_text: None,
                confirm_overwrite_approved: true,
            },
        )
        .await
        .unwrap();
        description_v2_service::approve_description(
            &ctx,
            ApproveDescriptionInput {
                video_id: vid.clone(),
                channel_id: ch.id.clone(),
                version_id: Some(ver.id),
            },
        )
        .await
        .unwrap();
    }

    let t1 = u_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid1.clone(),
            channel_id: ch.id.clone(),
            scheduled_publication_id: None,
            description_version_id: None,
            thumbnail_asset_id: None,
            title: None,
            description: None,
            visibility: Some("private".to_string()),
            scheduled_publish_utc: None,
            scheduled_timezone: None,
            audience_setting: None,
            tags: None,
            playlist_name: None,
            confirmation_mode: None,
            is_simulated: false,
            allow_reupload: false,
            max_retries: 3,
            ..Default::default()
        },
    )
    .await
    .unwrap();
    let t2 = u_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid2.clone(),
            channel_id: ch.id.clone(),
            scheduled_publication_id: None,
            description_version_id: None,
            thumbnail_asset_id: None,
            title: None,
            description: None,
            visibility: Some("private".to_string()),
            scheduled_publish_utc: None,
            scheduled_timezone: None,
            audience_setting: None,
            tags: None,
            playlist_name: None,
            confirmation_mode: None,
            is_simulated: false,
            allow_reupload: false,
            max_retries: 3,
            ..Default::default()
        },
    )
    .await
    .unwrap();

    // Start t1 -> t2 on same channel MUST be blocked by upload_concurrency = 1
    let (t1_s, sess, _) = u_service::start_upload_task(&ctx, &t1.id, "w1", "playwright", None, None)
        .await
        .unwrap();
    let second_start = u_service::start_upload_task(&ctx, &t2.id, "w2", "playwright", None, None).await;
    assert!(second_start.is_err(), "Per-channel upload concurrency limit of 1 must block second concurrent task");

    // Advance t1 past file upload WITHOUT recording Video ID -> simulate crash/restart
    for st in ["browser_starting", "authenticating", "uploading"] {
        u_service::update_upload_stage(
            &ctx,
            UpdateUploadStageInput {
                task_id: t1_s.id.clone(),
                stage: st.to_string(),
                progress_percent: None,
                progress_indeterminate: None,
                session_id: Some(sess.id.clone()),
                youtube_video_id: None,
                youtube_video_url: None,
                error_code: None,
                error_message: None,
                message: None,
                event_name: None,
            },
        )
        .await
        .unwrap();
    }

    let recovered_count = ctx.db.recover_interrupted_uploads_on_startup().await.unwrap();
    assert_eq!(recovered_count, 1);

    let list = recovery_service::list_recovery_tasks(&ctx, None).await.unwrap();
    assert_eq!(list["counts"]["interrupted"], 1);

    // Diagnostic detects uncertain remote status & blocks blind retry
    let diag = recovery_service::run_recovery_diagnostic(&ctx, &t1.id, None)
        .await
        .unwrap();
    assert!(diag.local_file_exists);
    assert!(diag.sha256_verified);
    assert_eq!(diag.recommendation, "inspect_remote_studio_required");

    let blind_retry = recovery_service::execute_recovery_action(
        &ctx,
        &t1.id,
        "retry",
        false,
        None,
        None,
        None,
        false,
    )
    .await;
    assert!(blind_retry.is_err(), "Blind retry without remote check must be rejected");

    // Safe resume with confirmed remote Video ID -> succeeds without re-upload
    let resumed = recovery_service::execute_recovery_action(
        &ctx,
        &t1.id,
        "resume",
        true,
        Some("MOCK_REC_001".to_string()),
        Some("https://youtu.be/MOCK_REC_001".to_string()),
        Some("Confirmed draft in remote Studio".to_string()),
        false,
    )
    .await
    .unwrap();
    assert_eq!(resumed["task"]["upload_stage"], "queued");
    assert_eq!(resumed["task"]["youtube_video_id"], "MOCK_REC_001");

    // Verify recovery history & SHA-256 tamper protection on t2
    std::fs::write(&v2, b"TAMPERED_BYTES_DIFFERENT_HASH").unwrap();
    let diag2 = recovery_service::run_recovery_diagnostic(&ctx, &t2.id, None)
        .await
        .unwrap();
    assert!(!diag2.sha256_verified);
    assert!(diag2.requires_manual_attention);

    let retry_tampered = recovery_service::execute_recovery_action(
        &ctx,
        &t2.id,
        "retry",
        true,
        None,
        None,
        None,
        false,
    )
    .await;
    assert!(retry_tampered.is_err(), "SHA-256 mismatch must block retry");
}

#[tokio::test]
async fn phase5_watch_folders_reporting_overview_and_notifications() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Watched Channel".to_string(),
            url: "".to_string(),
            is_enabled: true,
            notes: "".to_string(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    // Relax approved description & thumbnail requirements for auto_queue test on channel
    let _ = u_service::upsert_channel_upload_settings(
        &ctx,
        UpsertChannelUploadSettingsInput {
            channel_id: ch.id.clone(),
            default_visibility: "private".to_string(),
            default_audience: "not_made_for_kids".to_string(),
            default_tags: vec![],
            default_playlist: "".to_string(),
            thumbnail_policy: "optional".to_string(),
            confirmation_mode: "manual_confirmation".to_string(),
            confirm_unattended_opt_in: false,
            expected_youtube_channel_id: None,
            expected_youtube_channel_handle: None,
            upload_concurrency: 2,
        },
    )
    .await
    .unwrap();

    let watch_dir = tmp.path().join("watch_a");
    std::fs::create_dir_all(&watch_dir).unwrap();
    let wf = watch_service::create_watch_folder(
        &ctx,
        CreateWatchFolderInput {
            name: "Channel Watch A".to_string(),
            folder_path: watch_dir.to_string_lossy().to_string(),
            channel_id: ch.id.clone(),
            is_enabled: true,
            is_paused: false,
            recursive: false,
            video_extensions: vec!["mp4".to_string()],
            thumbnail_extensions: vec!["png".to_string()],
            auto_match_txt: true,
            auto_match_thumbnail: true,
            stability_seconds: 0.5,
            automation_policy: "watch_import_review".to_string(),
            default_visibility: "private".to_string(),
        },
    )
    .await
    .unwrap();
    assert_eq!(wf.status, "watching");

    let vp = watch_dir.join("watched_song.mp4");
    let tp = watch_dir.join("watched_song.txt");
    let thumb = watch_dir.join("watched_song.png");
    std::fs::write(&vp, b"WATCHED_MP4_PAYLOAD").unwrap();
    std::fs::write(&tp, "Watched Lyrics").unwrap();
    // Minimal 1x1 PNG header bytes
    std::fs::write(
        &thumb,
        [
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48,
            0x44, 0x52, 0x00, 0x00, 0x05, 0x00, 0x00, 0x00, 0x02, 0xD0,
        ],
    )
    .unwrap();

    let ing = watch_service::ingest_watched_file(&ctx, &wf.id, &vp.to_string_lossy())
        .await
        .unwrap();
    assert_eq!(ing["status"], "review_required");
    assert!(ing["caption"].is_object());
    assert!(ing["thumbnail"].is_object());

    // Duplicate ingest of same path skips cleanly
    let dup = watch_service::ingest_watched_file(&ctx, &wf.id, &vp.to_string_lossy())
        .await
        .unwrap();
    assert_eq!(dup["status"], "duplicate_skipped");

    // Pause/Resume watcher
    let paused = watch_service::set_watch_folder_paused(&ctx, &wf.id, true)
        .await
        .unwrap();
    assert_eq!(paused.status, "paused");
    let resumed = watch_service::set_watch_folder_paused(&ctx, &wf.id, false)
        .await
        .unwrap();
    assert_eq!(resumed.status, "watching");

    // Create task + verify so reporting & channel overview have real rows
    let vid_id = ing["video"]["id"].as_str().unwrap().to_string();
    let task = u_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid_id,
            channel_id: ch.id.clone(),
            scheduled_publication_id: None,
            description_version_id: None,
            thumbnail_asset_id: None,
            title: Some("Watched Song".to_string()),
            description: Some("Desc".to_string()),
            visibility: Some("private".to_string()),
            scheduled_publish_utc: None,
            scheduled_timezone: None,
            audience_setting: None,
            tags: None,
            playlist_name: None,
            confirmation_mode: None,
            is_simulated: true,
            allow_reupload: false,
            max_retries: 3,
            ..Default::default()
        },
    )
    .await
    .unwrap();
    let (_, sess, _) = u_service::start_upload_task(&ctx, &task.id, "w", "mock", None, None)
        .await
        .unwrap();
    for st in ["browser_starting", "authenticating", "uploading", "processing", "details_saving", "visibility_configuring", "verifying"] {
        let _ = u_service::update_upload_stage(
            &ctx,
            UpdateUploadStageInput {
                task_id: task.id.clone(),
                stage: st.to_string(),
                progress_percent: None,
                progress_indeterminate: None,
                session_id: Some(sess.id.clone()),
                youtube_video_id: None,
                youtube_video_url: None,
                error_code: None,
                error_message: None,
                message: None,
                event_name: None,
            },
        )
        .await
        .unwrap();
    }
    let _ = u_service::record_upload_verification(
        &ctx,
        RecordVerificationInput {
            task_id: task.id.clone(),
            session_id: Some(sess.id),
            overall_status: "verified".to_string(),
            file_upload_verified: true,
            video_record_verified: true,
            metadata_verified: true,
            thumbnail_verified: true,
            visibility_verified: true,
            schedule_verified: true,
            observed_video_id: Some("MOCK_P5_001".to_string()),
            observed_video_url: Some("https://youtu.be/MOCK_P5_001".to_string()),
            observed_title: Some("Watched Song".to_string()),
            observed_visibility: Some("private".to_string()),
            observed_schedule_text: None,
            limitations: vec![],
            details_json: "{}".to_string(),
            ..Default::default()
        },
    )
    .await
    .unwrap();

    // Channel overview
    let overview = reporting_service::get_channel_management_overview(&ctx)
        .await
        .unwrap();
    assert_eq!(overview.len(), 1);
    assert_eq!(overview[0].completed_uploads, 1);
    assert_eq!(overview[0].upload_concurrency, 2);
    assert_eq!(overview[0].watch_folder_count, 1);

    // All 6 report types
    for rt in [
        "daily_upload",
        "weekly_upload",
        "monthly_upload",
        "channel_activity",
        "failed_uploads",
        "recovery",
    ] {
        let data = reporting_service::generate_report_data(&ctx, rt, None, None, None, None, true)
            .await
            .unwrap();
        assert_eq!(data["report_type"], rt);
    }

    // Report job CRUD
    let job = reporting_service::create_report_job(
        &ctx,
        CreateReportJobInput {
            name: "Daily Export".to_string(),
            report_type: "daily_upload".to_string(),
            format: "csv".to_string(),
            schedule_cadence: "daily".to_string(),
            channel_id: Some(ch.id.clone()),
            output_dir: "".to_string(),
            filters_json: "{}".to_string(),
            is_enabled: true,
        },
    )
    .await
    .unwrap();
    let executed = reporting_service::mark_report_job_executed(&ctx, &job.id)
        .await
        .unwrap();
    assert!(executed.last_run_at.is_some());

    // Notification preferences & history
    let prefs = notification_service::update_preferences(
        &ctx,
        UpdateNotificationPreferencesInput {
            enabled: Some(true),
            desktop_enabled: Some(true),
            sound_enabled: Some(false),
            new_video_imported: None,
            description_matched: None,
            upload_started: None,
            upload_completed: None,
            video_published: None,
            upload_failed: None,
            authentication_required: None,
            manual_attention_required: None,
            recovery_completed: None,
            report_generated: None,
        },
    )
    .await
    .unwrap();
    assert!(!prefs.sound_enabled);
    let nh = notification_service::record_notification(
        &ctx,
        "report_generated",
        "Report Ready",
        "Saved daily report",
        "success",
        true,
        Some(ch.id),
        Some(task.id),
    )
    .await
    .unwrap();
    assert_eq!(nh.event_type, "report_generated");
    let history = p5_repo::list_notification_history(ctx.db.pool(), 10)
        .await
        .unwrap();
    assert_eq!(history.len(), 1);
    let _ = u_repo::list_attempts(ctx.db.pool(), &nh.task_id.unwrap()).await.unwrap();
}
