use std::fs::File;
use std::io::Write;
use std::path::PathBuf;
use tempfile::TempDir;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::hashing::compute_sha256_streaming;
use ytbs_core::models::{CreateChannelInput, CreateTaskInput, TransitionTaskInput};
use ytbs_core::services::{
    caption_service, channel_service, dashboard_service, settings_service, task_service,
    video_service, AppContext,
};

async fn make_ctx(tmp: &TempDir) -> AppContext {
    let paths = AppPaths::resolve(Some(tmp.path().join("appdata"))).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    let events = EventBus::new(64);
    AppContext::new(db, paths, events)
}

#[tokio::test]
async fn migrations_wal_backup_and_restart_persistence() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("appdata");

    // First boot: create channel & verify migrations
    {
        let paths = AppPaths::resolve(Some(data_dir.clone())).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let migs = db.applied_migrations().await.unwrap();
        assert_eq!(migs.len(), 15);
        for v in 1..=15 {
            assert_eq!(migs[(v - 1) as usize].0, v);
        }

        let ctx = AppContext::new(db, paths, EventBus::new(32));
        let ch = channel_service::create_channel(
            &ctx,
            CreateChannelInput {
                name: "Persistent Channel".to_string(),
                url: "https://youtube.com/@persistent".to_string(),
                is_enabled: true,
                notes: "restart test".to_string(),
                profile_dir: None,
                default_template_id: None,
                account_group: String::new(),
            },
        )
        .await
        .unwrap();
        assert!(ch.profile_dir.is_some());

        let backup = settings_service::backup_database(&ctx, Some("test"))
            .await
            .unwrap();
        let backup_path = PathBuf::from(backup["backup_path"].as_str().unwrap());
        assert!(backup_path.is_file());
    }

    // Second boot: verify SQLite persistence after full restart
    {
        let paths = AppPaths::resolve(Some(data_dir)).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let ctx = AppContext::new(db, paths, EventBus::new(32));
        let channels = channel_service::list_channels(&ctx).await.unwrap();
        assert_eq!(channels.len(), 1);
        assert_eq!(channels[0].name, "Persistent Channel");
    }
}

#[tokio::test]
async fn unlimited_channels_and_profile_isolation() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let mut seen_dirs = std::collections::HashSet::new();
    for i in 1..=25 {
        let ch = channel_service::create_channel(
            &ctx,
            CreateChannelInput {
                name: format!("Channel {i:03}"),
                url: format!("https://youtube.com/@ch{i:03}"),
                is_enabled: true,
                notes: String::new(),
                profile_dir: None,
                default_template_id: None,
                account_group: String::new(),
            },
        )
        .await
        .unwrap();
        let pdir = ch.profile_dir.unwrap();
        assert!(seen_dirs.insert(pdir), "profile directory must be unique per channel");
    }

    // Attempting to assign an existing profile directory to a new channel must fail
    let existing_dir = seen_dirs.into_iter().next().unwrap();
    let conflict = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Duplicate Profile Channel".to_string(),
            url: String::new(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: Some(existing_dir),
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await;
    assert!(conflict.is_err());
    assert_eq!(conflict.unwrap_err().code(), "CONFLICT");
}

#[tokio::test]
async fn caption_dataset_matching_and_unicode_and_duplicates() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let fixture_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/fixtures/caption_dataset");
    assert!(fixture_dir.is_dir(), "caption_dataset fixture missing");

    let summary = video_service::import_folder(&ctx, &fixture_dir, false, true)
        .await
        .unwrap();
    assert_eq!(summary.imported.len(), 5); // 001, 002, 003, 005, 006
    assert_eq!(summary.captions_matched, 3); // 001, 002, 005
    assert_eq!(summary.captions_missing, 2); // 003, 006
    assert_eq!(summary.captions_orphan, 1); // 004.txt

    let videos = video_service::list_videos(&ctx, None, None).await.unwrap();
    let by_name: std::collections::HashMap<_, _> = videos
        .iter()
        .map(|v| (v.video.filename.as_str(), v.caption_status.as_str()))
        .collect();
    assert_eq!(by_name["001.mp4"], "matched");
    assert_eq!(by_name["002.mp4"], "matched");
    assert_eq!(by_name["003.mp4"], "missing_caption");
    assert_eq!(by_name["005.mp4"], "matched");
    assert_eq!(by_name["006.mp4"], "missing_caption");

    let orphans = caption_service::list_captions(&ctx, Some("orphan_caption"))
        .await
        .unwrap();
    assert_eq!(orphans.len(), 1);
    assert_eq!(orphans[0].filename, "004.txt");

    // Re-importing the exact same folder must skip exact duplicates
    let reimport = video_service::import_folder(&ctx, &fixture_dir, false, true)
        .await
        .unwrap();
    assert_eq!(reimport.imported.len(), 0);
    assert_eq!(reimport.duplicates_skipped.len(), 5);

    // Unicode Chinese + Malay filenames + identical-content copy detection + empty TXT
    let unicode_dir = tmp.path().join("unicode_batch");
    std::fs::create_dir_all(&unicode_dir).unwrap();
    let uni_vid = unicode_dir.join("夜曲_Lagu_Malam.mp4");
    let uni_txt = unicode_dir.join("夜曲_Lagu_Malam.txt");
    let empty_vid = unicode_dir.join("empty_test.mkv");
    let empty_txt = unicode_dir.join("empty_test.txt");
    let content_dup = unicode_dir.join("copy_of_001.mp4");

    std::fs::copy(fixture_dir.join("001.mp4"), &content_dup).unwrap();
    std::fs::write(&uni_vid, b"UNICODE_VIDEO_PAYLOAD_12345").unwrap();
    std::fs::write(&uni_txt, "\u{FEFF}中文歌词\r\nLirik Melayu\r\nEnglish line").unwrap();
    std::fs::write(&empty_vid, b"EMPTY_CAPTION_VIDEO_PAYLOAD").unwrap();
    std::fs::write(&empty_txt, "   \r\n\t  ").unwrap();

    let uni_summary = video_service::import_folder(&ctx, &unicode_dir, false, true)
        .await
        .unwrap();
    assert_eq!(uni_summary.imported.len(), 3);
    assert_eq!(uni_summary.duplicate_content_warnings.len(), 1);

    let all_vids = video_service::list_videos(&ctx, None, None).await.unwrap();
    let uni_row = all_vids
        .iter()
        .find(|v| v.video.filename == "夜曲_Lagu_Malam.mp4")
        .unwrap();
    assert_eq!(uni_row.caption_status, "matched");
    let empty_row = all_vids
        .iter()
        .find(|v| v.video.filename == "empty_test.mkv")
        .unwrap();
    assert_eq!(empty_row.caption_status, "empty_caption");

    // Verify missing video file detection
    std::fs::remove_file(&empty_vid).unwrap();
    let missing_count = video_service::verify_video_files(&ctx).await.unwrap();
    assert_eq!(missing_count, 1);
}

#[tokio::test]
async fn task_duplicate_guard_reupload_and_state_machine_and_secret_rejection() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    // Secret keys must never be persisted to SQLite settings
    let sec_err = settings_service::set_setting(
        &ctx,
        "google_password",
        serde_json::json!("should_not_save"),
    )
    .await;
    assert!(sec_err.is_err());
    assert_eq!(sec_err.unwrap_err().code(), "SECURITY_VIOLATION");

    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Main Music".to_string(),
            url: String::new(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    let media = tmp.path().join("sample.mp4");
    std::fs::write(&media, b"SAMPLE_MP4_DATA_FOR_TASK").unwrap();
    let imp = video_service::import_video_files(&ctx, vec![media], "test", false, false)
        .await
        .unwrap();
    let vid = &imp.imported[0];

    let task = task_service::create_task(
        &ctx,
        CreateTaskInput {
            video_id: vid.id.clone(),
            channel_id: ch.id.clone(),
            batch_id: None,
            title: "Song Title".to_string(),
            description: "Desc".to_string(),
            description_history_id: None,
            is_simulated: true,
            allow_reupload: false,
            scheduled_at: None,
        },
    )
    .await
    .unwrap();
    assert!(task.is_simulated);
    assert_eq!(task.state, "pending");

    // Accidental duplicate rejected
    let dup = task_service::create_task(
        &ctx,
        CreateTaskInput {
            video_id: vid.id.clone(),
            channel_id: ch.id.clone(),
            batch_id: None,
            title: "Song Title".to_string(),
            description: "Desc".to_string(),
            description_history_id: None,
            is_simulated: true,
            allow_reupload: false,
            scheduled_at: None,
        },
    )
    .await;
    assert!(dup.is_err());
    assert_eq!(dup.unwrap_err().code(), "CONFLICT");

    // Explicit reupload allowed
    let reup = task_service::create_task(
        &ctx,
        CreateTaskInput {
            video_id: vid.id.clone(),
            channel_id: ch.id.clone(),
            batch_id: None,
            title: "Song Title Reupload".to_string(),
            description: "Desc".to_string(),
            description_history_id: None,
            is_simulated: true,
            allow_reupload: true,
            scheduled_at: None,
        },
    )
    .await
    .unwrap();
    assert!(reup.allow_reupload);

    // Legal transition path: pending -> uploading -> processing -> completed
    task_service::transition_task_state(
        &ctx,
        TransitionTaskInput {
            task_id: task.id.clone(),
            target_state: "uploading".to_string(),
            message: None,
            error_code: None,
            error_message: None,
            session_id: None,
        },
    )
    .await
    .unwrap();

    task_service::transition_task_state(
        &ctx,
        TransitionTaskInput {
            task_id: task.id.clone(),
            target_state: "processing".to_string(),
            message: None,
            error_code: None,
            error_message: None,
            session_id: None,
        },
    )
    .await
    .unwrap();

    task_service::transition_task_state(
        &ctx,
        TransitionTaskInput {
            task_id: task.id.clone(),
            target_state: "completed".to_string(),
            message: None,
            error_code: None,
            error_message: None,
            session_id: None,
        },
    )
    .await
    .unwrap();

    // Illegal transition out of Completed rejected
    let illegal = task_service::transition_task_state(
        &ctx,
        TransitionTaskInput {
            task_id: task.id.clone(),
            target_state: "uploading".to_string(),
            message: None,
            error_code: None,
            error_message: None,
            session_id: None,
        },
    )
    .await;
    assert!(illegal.is_err());
    assert_eq!(illegal.unwrap_err().code(), "ILLEGAL_STATE_TRANSITION");

    // Dashboard reflects real SQLite counts
    let stats = dashboard_service::get_dashboard_stats(&ctx).await.unwrap();
    assert_eq!(stats.total_videos, 1);
    assert_eq!(stats.total_channels, 1);
    assert_eq!(stats.completed_tasks, 1);
    assert_eq!(stats.pending_tasks, 1);
}

#[test]
fn large_file_streaming_sha256_hashing() {
    let tmp = TempDir::new().unwrap();
    let large_path = tmp.path().join("large_32mb_video.mp4");
    {
        let mut f = File::create(&large_path).unwrap();
        let chunk = vec![0x5Au8; 1024 * 1024]; // 1 MiB
        for _ in 0..32 {
            f.write_all(&chunk).unwrap();
        }
        f.flush().unwrap();
    }
    let result = compute_sha256_streaming(&large_path).unwrap();
    assert_eq!(result.bytes_read, 32 * 1024 * 1024);
    assert_eq!(result.sha256.len(), 64);
}

#[tokio::test]
async fn shared_google_account_group_profile_sharing_and_isolation() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    // Two channels in the same Google account group share ONE local browser profile directory
    let ch_a = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Brand Channel Alpha".to_string(),
            url: "https://studio.youtube.com/channel/UC_BRAND_ALPHA_001".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: "Google_Main_Acct".to_string(),
        },
    )
    .await
    .unwrap();
    let ch_b = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Brand Channel Beta".to_string(),
            url: "https://studio.youtube.com/channel/UC_BRAND_BETA_002".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: "Google_Main_Acct".to_string(),
        },
    )
    .await
    .unwrap();

    assert_eq!(ch_a.account_group, "Google_Main_Acct");
    assert_eq!(ch_b.account_group, "Google_Main_Acct");
    assert!(ch_a.profile_dir.is_some());
    assert_eq!(ch_a.profile_dir, ch_b.profile_dir);

    // An isolated channel or a different Google account group STILL cannot reuse that directory
    let conflict_isolated = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Separate Account".to_string(),
            url: String::new(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: ch_a.profile_dir.clone(),
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await;
    assert!(conflict_isolated.is_err());

    let conflict_other_group = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Other Google Group".to_string(),
            url: String::new(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: ch_a.profile_dir.clone(),
            default_template_id: None,
            account_group: "Google_Other_Acct".to_string(),
        },
    )
    .await;
    assert!(conflict_other_group.is_err());
}

#[tokio::test]
async fn authenticated_profile_status_survives_restart_with_profile_files() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;
    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Verified Persisted Channel".to_string(),
            url: "https://studio.youtube.com/channel/UC_PERSIST_001".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    // Simulate Chromium session files inside profile_dir + persisted authenticated auth_status
    let pdir = std::path::PathBuf::from(ch.profile_dir.as_ref().unwrap());
    std::fs::create_dir_all(&pdir).unwrap();
    std::fs::write(pdir.join("Cookies"), b"mock-session-cookies").unwrap();

    sqlx::query(
        "UPDATE browser_profiles
         SET status = 'profile_available', auth_status = 'authenticated',
             verified_channel_id = 'UC_PERSIST_001'
         WHERE channel_id = ?",
    )
    .bind(&ch.id)
    .execute(ctx.db.pool())
    .await
    .unwrap();

    // Calling list_channels (startup / Channels page refresh) & refresh_profile_status MUST preserve profile_available
    let listed = channel_service::list_channels(&ctx).await.unwrap();
    let found = listed.iter().find(|c| c.id == ch.id).unwrap();
    assert_eq!(found.profile_status.as_deref(), Some("profile_available"));

    let refreshed = channel_service::refresh_profile_status(&ctx, &ch.id).await.unwrap();
    assert_eq!(refreshed.profile_status.as_deref(), Some("profile_available"));
}
