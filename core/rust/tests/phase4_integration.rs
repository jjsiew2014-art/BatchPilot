use chrono::{Duration, Utc};
use tempfile::TempDir;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::models::{
    ApproveDescriptionInput, CreateChannelInput, SaveDescriptionVersionInput,
};
use ytbs_core::scheduler::models::{CreatePublicationInput, UpsertChannelScheduleProfileInput};
use ytbs_core::scheduler::{local_service, repo as sched_repo, service as sched_service};
use ytbs_core::services::{channel_service, description_v2_service, video_service, AppContext};
use ytbs_core::upload::models::{
    AssignThumbnailInput, BulkUpdateUploadTasksV4Input, CreateUploadTaskV4Input,
    RecordVerificationInput, UpdateBrowserProfileAuthInput, UpdateTasksAutoUploadInput,
    UpdateUploadStageInput, UpdateUploadTaskV4Input, UpsertChannelUploadSettingsInput,
};
use ytbs_core::upload::{repo as upload_repo, service as upload_service};

async fn make_ctx(tmp: &TempDir) -> AppContext {
    let paths = AppPaths::resolve(Some(tmp.path().join("appdata"))).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    AppContext::new(db, paths, EventBus::new(128))
}

async fn seed_channel_video_approved_desc(
    ctx: &AppContext,
    tmp: &TempDir,
    ch_name: &str,
) -> (String, String, String) {
    let ch = channel_service::create_channel(
        ctx,
        CreateChannelInput {
            name: ch_name.to_string(),
            url: format!("https://youtube.com/@{}", ch_name.to_lowercase().replace(' ', "_")),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    let media_dir = tmp.path().join("p4_media");
    std::fs::create_dir_all(&media_dir).unwrap();
    let vp = media_dir.join("song_01.mp4");
    let tp = media_dir.join("song_01.txt");
    std::fs::write(&vp, b"PHASE4_VIDEO_PAYLOAD_BYTES").unwrap();
    std::fs::write(&tp, "Line 1 lyrics\nLine 2 lyrics").unwrap();
    let imp = video_service::import_video_files(ctx, vec![vp], "p4_test", true, false)
        .await
        .unwrap();
    let vid = imp.imported[0].id.clone();

    let (_desc, ver) = description_v2_service::save_version(
        ctx,
        SaveDescriptionVersionInput {
            video_id: vid.clone(),
            channel_id: ch.id.clone(),
            content: format!("Approved Phase 4 Description for {ch_name}"),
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
            title_input: Some("Song 01 Official Title".to_string()),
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
        ctx,
        ApproveDescriptionInput {
            video_id: vid.clone(),
            channel_id: ch.id.clone(),
            version_id: Some(ver.id.clone()),
        },
    )
    .await
    .unwrap();

    (ch.id, vid, ver.id)
}

#[tokio::test]
async fn phase4_browser_profiles_auth_settings_opt_in_and_thumbnails() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;
    let (cid, vid, _) = seed_channel_video_approved_desc(&ctx, &tmp, "MY Retro Channel").await;

    // 1. Update browser profile auth status to authenticated & verify channel_service doesn't clobber it
    let prof = upload_service::update_browser_profile_auth(
        &ctx,
        UpdateBrowserProfileAuthInput {
            channel_id: cid.clone(),
            auth_status: "authenticated".to_string(),
            verified_channel_id: Some("UC1234567890ABCDEF".to_string()),
            verified_channel_name: Some("MY Retro Channel".to_string()),
            verified_channel_handle: Some("@myretro".to_string()),
            auth_message: "Verified in Studio".to_string(),
            browser_version: Some("Chromium 135".to_string()),
            playwright_version: Some("1.65.2".to_string()),
            avatar_cache_path: None,
            subscriber_count: None,
            video_count: None,
            total_views: None,
            channel_description: None,
            metadata_synced_at: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(prof.auth_status, "authenticated");
    assert_eq!(prof.verified_channel_id.as_deref(), Some("UC1234567890ABCDEF"));

    let _ = channel_service::list_channels(&ctx).await.unwrap();
    let prof_after = upload_service::get_browser_profile_info(&ctx, &cid).await.unwrap();
    assert_eq!(prof_after.auth_status, "authenticated");

    // 2. Unattended opt-in without confirm_unattended_opt_in MUST fail
    let bad_opt = upload_service::upsert_channel_upload_settings(
        &ctx,
        UpsertChannelUploadSettingsInput {
            channel_id: cid.clone(),
            default_visibility: "private".to_string(),
            default_audience: "not_made_for_kids".to_string(),
            default_tags: vec!["retro".to_string()],
            default_playlist: "Classics".to_string(),
            thumbnail_policy: "required".to_string(),
            confirmation_mode: "automated_after_explicit_opt_in".to_string(),
            confirm_unattended_opt_in: false,
            expected_youtube_channel_id: Some("UC1234567890ABCDEF".to_string()),
            expected_youtube_channel_handle: Some("@myretro".to_string()),
            upload_concurrency: 1,
        },
    )
    .await;
    assert!(bad_opt.is_err());

    // With explicit opt-in = true -> succeeds
    let settings = upload_service::upsert_channel_upload_settings(
        &ctx,
        UpsertChannelUploadSettingsInput {
            channel_id: cid.clone(),
            default_visibility: "private".to_string(),
            default_audience: "not_made_for_kids".to_string(),
            default_tags: vec!["retro".to_string()],
            default_playlist: "Classics".to_string(),
            thumbnail_policy: "required".to_string(),
            confirmation_mode: "automated_after_explicit_opt_in".to_string(),
            confirm_unattended_opt_in: true,
            expected_youtube_channel_id: Some("UC1234567890ABCDEF".to_string()),
            expected_youtube_channel_handle: Some("@myretro".to_string()),
            upload_concurrency: 1,
        },
    )
    .await
    .unwrap();
    assert!(settings.unattended_opt_in_at.is_some());

    // 3. Thumbnail required policy blocks task creation until valid thumbnail assigned
    let no_thumb_err = upload_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid.clone(),
            channel_id: cid.clone(),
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
    .await;
    assert!(no_thumb_err.is_err());

    // Assign valid JPG thumbnail -> creation succeeds!
    let thumb_path = tmp.path().join("song_01.jpg");
    std::fs::write(&thumb_path, b"\xFF\xD8\xFF\xE0FAKE_JPG_DATA_1234").unwrap();
    let thumb = upload_service::assign_thumbnail(
        &ctx,
        AssignThumbnailInput {
            video_id: vid.clone(),
            file_path: thumb_path.to_string_lossy().to_string(),
            mime_type: Some("image/jpeg".to_string()),
            width: Some(1280),
            height: Some(720),
            is_valid: Some(true),
            validation_message: None,
            is_manual: true,
        },
    )
    .await
    .unwrap();
    assert!(thumb.is_valid);

    let task = upload_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid.clone(),
            channel_id: cid.clone(),
            scheduled_publication_id: None,
            description_version_id: None,
            thumbnail_asset_id: Some(thumb.id.clone()),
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
    assert_eq!(task.thumbnail_asset_id.as_deref(), Some(thumb.id.as_str()));
    assert!(task.description_version_id.is_some());
    assert!(!task.is_simulated);
}

#[tokio::test]
async fn phase4_verification_gate_scheduler_handoff_and_startup_recovery() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("appdata");
    let interrupted_task_id: String;

    {
        let paths = AppPaths::resolve(Some(data_dir.clone())).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let ctx = AppContext::new(db, paths, EventBus::new(128));

        let (cid, vid, ver_id) =
            seed_channel_video_approved_desc(&ctx, &tmp, "Verified Studio Channel").await;

        sched_service::upsert_channel_schedule_profile(
            &ctx,
            UpsertChannelScheduleProfileInput {
                channel_id: cid.clone(),
                timezone: "UTC".to_string(),
                allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
                preferred_times: vec!["12:00".to_string()],
                max_per_day: 5,
                max_per_week: 30,
                min_interval_minutes: 10,
                blackout_dates: vec![],
                priority_dates: vec![],
                default_visibility: "public".to_string(),
                default_publishing_mode: "scheduled".to_string(),
                dst_ambiguous_policy: "earlier".to_string(),
                dst_nonexistent_policy: "shift_forward".to_string(),
                require_approved_description: true,
                missing_caption_policy: "warning".to_string(),
                empty_caption_policy: "warning".to_string(),
            },
        )
        .await
        .unwrap();

        let soon = (Utc::now() + Duration::minutes(10))
            .format("%Y-%m-%dT%H:%M")
            .to_string();
        let (pub_view, _) = sched_service::create_publication(
            &ctx,
            CreatePublicationInput {
                video_id: vid.clone(),
                channel_id: cid.clone(),
                title: Some("Scheduled Phase 4 Video".to_string()),
                local_datetime: Some(soon),
                scheduled_at_utc: None,
                timezone: Some("UTC".to_string()),
                visibility: Some("public".to_string()),
                publishing_mode: Some("scheduled".to_string()),
                notes: String::new(),
                allow_duplicate: false,
                force_save_with_warnings: true,
            },
        )
        .await
        .unwrap();

        // Trigger Phase 3 Local Scheduler tick -> moves publication to execution_pending
        let tick = local_service::run_due_tick(&ctx, Some(Utc::now() + Duration::minutes(20)))
            .await
            .unwrap();
        assert_eq!(tick.moved_to_execution_pending.len(), 1);

        // Phase 3 -> Phase 4 Bridge dispatches idempotently!
        let disp = upload_service::dispatch_due_scheduled_publications(&ctx, 10)
            .await
            .unwrap();
        let dispatched = disp["dispatched"].as_array().unwrap();
        assert_eq!(dispatched.len(), 1);
        let task_id = dispatched[0]["id"].as_str().unwrap().to_string();
        assert_eq!(
            dispatched[0]["description_version_id"].as_str(),
            Some(ver_id.as_str())
        );

        // Calling dispatch again does NOT create a duplicate!
        let disp2 = upload_service::dispatch_due_scheduled_publications(&ctx, 10)
            .await
            .unwrap();
        assert_eq!(disp2["dispatched"].as_array().unwrap().len(), 0);

        // Start task -> lock acquired -> second concurrent start rejected
        let (_t, session, _att) = upload_service::start_upload_task(
            &ctx,
            &task_id,
            "worker-1",
            "playwright_youtube_studio",
            Some("Chromium 135".to_string()),
            Some("1.65.2".to_string()),
        )
        .await
        .unwrap();
        assert!(upload_service::start_upload_task(
            &ctx,
            &task_id,
            "worker-2",
            "playwright_youtube_studio",
            None,
            None,
        )
        .await
        .is_err());

        // Walk through stages up to verifying
        for st in [
            "browser_starting",
            "authenticating",
            "uploading",
            "processing",
            "details_saving",
            "visibility_configuring",
            "verifying",
        ] {
            upload_service::update_upload_stage(
                &ctx,
                UpdateUploadStageInput {
                    task_id: task_id.clone(),
                    stage: st.to_string(),
                    progress_percent: if st == "uploading" { Some(100) } else { None },
                    progress_indeterminate: Some(st == "processing"),
                    session_id: Some(session.id.clone()),
                    youtube_video_id: if st == "details_saving" {
                        Some("dQw4w9WgXcQ".to_string())
                    } else {
                        None
                    },
                    youtube_video_url: if st == "details_saving" {
                        Some("https://youtu.be/dQw4w9WgXcQ".to_string())
                    } else {
                        None
                    },
                    error_code: None,
                    error_message: None,
                    message: None,
                    event_name: None,
                },
            )
            .await
            .unwrap();
        }

        // Attempting to mark `completed` BEFORE recording verification MUST fail!
        let unverified_complete = upload_service::update_upload_stage(
            &ctx,
            UpdateUploadStageInput {
                task_id: task_id.clone(),
                stage: "completed".to_string(),
                progress_percent: Some(100),
                progress_indeterminate: Some(false),
                session_id: Some(session.id.clone()),
                youtube_video_id: None,
                youtube_video_url: None,
                error_code: None,
                error_message: None,
                message: None,
                event_name: None,
            },
        )
        .await;
        assert!(unverified_complete.is_err());

        // Record 5-axis verification -> marks task completed AND scheduled publication handed_off!
        let (verified_task, _vrec) = upload_service::record_upload_verification(
            &ctx,
            RecordVerificationInput {
                task_id: task_id.clone(),
                session_id: Some(session.id.clone()),
                overall_status: "verified".to_string(),
                file_upload_verified: true,
                video_record_verified: true,
                metadata_verified: true,
                thumbnail_verified: true,
                visibility_verified: true,
                schedule_verified: true,
                observed_video_id: Some("dQw4w9WgXcQ".to_string()),
                observed_video_url: Some("https://youtu.be/dQw4w9WgXcQ".to_string()),
                observed_title: Some("Scheduled Phase 4 Video".to_string()),
                observed_visibility: Some("scheduled".to_string()),
                observed_schedule_text: Some("Confirmed".to_string()),
                limitations: vec![],
                details_json: "{}".to_string(),
                ..Default::default()
            },
        )
        .await
        .unwrap();
        assert_eq!(verified_task.upload_stage, "completed");
        assert_eq!(verified_task.verification_status, "verified");
        assert_eq!(verified_task.youtube_video_id.as_deref(), Some("dQw4w9WgXcQ"));

        let pub_after = sched_repo::get_publication(ctx.db.pool(), &pub_view.id)
            .await
            .unwrap()
            .unwrap();
        assert_eq!(pub_after.status, "handed_off");

        // Create a second task that gets interrupted mid-uploading (WITHOUT YouTube ID) to test restart recovery & duplicate guard!
        let t2 = upload_service::create_upload_task_v4(
            &ctx,
            CreateUploadTaskV4Input {
                video_id: vid.clone(),
                channel_id: cid.clone(),
                scheduled_publication_id: None,
                description_version_id: None,
                thumbnail_asset_id: None,
                title: Some("Interrupted Mid Upload".to_string()),
                description: None,
                visibility: Some("private".to_string()),
                scheduled_publish_utc: None,
                scheduled_timezone: None,
                audience_setting: None,
                tags: None,
                playlist_name: None,
                confirmation_mode: None,
                is_simulated: false,
                allow_reupload: true,
                max_retries: 3,
                ..Default::default()
            },
        )
        .await
        .unwrap();
        interrupted_task_id = t2.id.clone();

        let (_, s2, _) = upload_service::start_upload_task(
            &ctx,
            &interrupted_task_id,
            "worker-crash",
            "playwright_youtube_studio",
            None,
            None,
        )
        .await
        .unwrap();
        for st in ["browser_starting", "authenticating", "uploading"] {
            upload_service::update_upload_stage(
                &ctx,
                UpdateUploadStageInput {
                    task_id: interrupted_task_id.clone(),
                    stage: st.to_string(),
                    progress_percent: Some(42),
                    progress_indeterminate: Some(false),
                    session_id: Some(s2.id.clone()),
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

        let report = upload_service::get_upload_report_summary(&ctx).await.unwrap();
        assert_eq!(report.total_uploads, 2);
        assert_eq!(report.completed_verified, 1);
    }

    // Simulate full application restart -> interrupted uploading task recovers to `requires_attention` & blocks blind retry!
    {
        let paths = AppPaths::resolve(Some(data_dir)).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let ctx = AppContext::new(db, paths, EventBus::new(64));

        let recovered = upload_repo::get_task_v4_view(ctx.db.pool(), &interrupted_task_id)
            .await
            .unwrap()
            .unwrap();
        assert_eq!(recovered.upload_stage, "requires_attention");
        assert!(recovered.lock_owner.is_none());

        let assess = upload_service::inspect_interrupted_upload(&ctx, &interrupted_task_id)
            .await
            .unwrap();
        assert_eq!(assess.recommendation, "inspect_remote_studio_required");

        // Blind retry WITHOUT remote_check_confirmed=true MUST be rejected to prevent duplicate upload!
        assert!(upload_service::retry_upload_task(&ctx, &interrupted_task_id, false, None, None)
            .await
            .is_err());

        // Explicit retry AFTER remote check succeeds and increments retry_count
        let retried =
            upload_service::retry_upload_task(&ctx, &interrupted_task_id, true, None, None)
                .await
                .unwrap();
        assert_eq!(retried.upload_stage, "queued");
        assert_eq!(retried.retry_count, 1);
        assert_eq!(retried.verification_status, "not_verified");
    }
}

#[tokio::test]
async fn phase4_verification_gate_atomic_rejection_and_completed_retry_guard() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("appdata_gate");
    let paths = AppPaths::resolve(Some(data_dir)).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    let ctx = AppContext::new(db, paths, EventBus::new(64));

    let (cid, vid, _ver_id) =
        seed_channel_video_approved_desc(&ctx, &tmp, "Gate Hardening Channel").await;

    let task = upload_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid.clone(),
            channel_id: cid.clone(),
            scheduled_publication_id: None,
            description_version_id: None,
            thumbnail_asset_id: None,
            title: Some("Gate Guard Video".to_string()),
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

    // P0-3: Calling record_upload_verification on a `queued` task must fail BEFORE mutating DB!
    let illegal = upload_service::record_upload_verification(
        &ctx,
        RecordVerificationInput {
            task_id: task.id.clone(),
            session_id: None,
            overall_status: "verified".to_string(),
            file_upload_verified: true,
            video_record_verified: true,
            metadata_verified: true,
            thumbnail_verified: true,
            visibility_verified: true,
            schedule_verified: true,
            observed_video_id: Some("YT_GATE_1".to_string()),
            ..Default::default()
        },
    )
    .await;
    assert!(illegal.is_err());
    let still_queued = upload_repo::get_task_v4_view(ctx.db.pool(), &task.id)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(still_queued.upload_stage, "queued");
    assert_eq!(still_queued.verification_status, "not_verified");

    // Advance task to verifying
    let (_, sess, _) = upload_service::start_upload_task(
        &ctx,
        &task.id,
        "w-gate",
        "playwright_youtube_studio",
        None,
        None,
    )
    .await
    .unwrap();
    for st in [
        "browser_starting",
        "authenticating",
        "uploading",
        "processing",
        "details_saving",
        "visibility_configuring",
        "verifying",
    ] {
        upload_service::update_upload_stage(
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

    // P0-3: Passing overall_status='verified' with missing required axes must NOT reach completed!
    let (downgraded, vrec) = upload_service::record_upload_verification(
        &ctx,
        RecordVerificationInput {
            task_id: task.id.clone(),
            session_id: Some(sess.id.clone()),
            overall_status: "verified".to_string(),
            file_upload_verified: false,
            video_record_verified: false,
            metadata_verified: false,
            visibility_verified: false,
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert_eq!(vrec.overall_status, "partially_verified");
    assert_eq!(downgraded.verification_status, "partially_verified");
    assert_eq!(downgraded.upload_stage, "requires_attention");

    // P0-4: Retry from requires_attention resets verification_status to not_verified
    let retried = upload_service::retry_upload_task(&ctx, &task.id, true, None, None)
        .await
        .unwrap();
    assert_eq!(retried.upload_stage, "queued");
    assert_eq!(retried.verification_status, "not_verified");

    // Complete properly with all required axes -> retry on completed MUST be rejected!
    let (_, sess2, _) = upload_service::start_upload_task(
        &ctx,
        &task.id,
        "w-gate-2",
        "playwright_youtube_studio",
        None,
        None,
    )
    .await
    .unwrap();
    for st in [
        "browser_starting",
        "authenticating",
        "uploading",
        "processing",
        "details_saving",
        "visibility_configuring",
        "verifying",
    ] {
        upload_service::update_upload_stage(
            &ctx,
            UpdateUploadStageInput {
                task_id: task.id.clone(),
                stage: st.to_string(),
                progress_percent: None,
                progress_indeterminate: None,
                session_id: Some(sess2.id.clone()),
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
    let (done_task, _) = upload_service::record_upload_verification(
        &ctx,
        RecordVerificationInput {
            task_id: task.id.clone(),
            session_id: Some(sess2.id.clone()),
            overall_status: "verified".to_string(),
            file_upload_verified: true,
            video_record_verified: true,
            metadata_verified: true,
            thumbnail_verified: true,
            visibility_verified: true,
            schedule_verified: true,
            observed_video_id: Some("YT_GATE_OK".to_string()),
            observed_video_url: Some("https://youtu.be/YT_GATE_OK".to_string()),
            observed_title: Some("Gate Guard Video".to_string()),
            observed_visibility: Some("private".to_string()),
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert_eq!(done_task.upload_stage, "completed");

    let retry_completed = upload_service::retry_upload_task(&ctx, &task.id, true, None, None).await;
    assert!(retry_completed.is_err());

    // P2-1: Rust scanner SRT strict timing validation
    let bad_srt = tmp.path().join("bad_rust.srt");
    std::fs::write(&bad_srt, "1\n00:99:99,000 --> 00:00:01,000\nBad\n").unwrap();
    let (ok_bad, _, _, err_bad) = ytbs_core::quick_upload::scanner::inspect_srt_file(&bad_srt);
    assert!(!ok_bad);
    assert!(err_bad.is_some());
}

#[tokio::test]
async fn publishing_calendar_manual_confirm_requires_attention_uploaded_video() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("appdata_manual_confirm");
    let paths = AppPaths::resolve(Some(data_dir)).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    let ctx = AppContext::new(db, paths, EventBus::new(64));

    let (cid, vid, _ver_id) =
        seed_channel_video_approved_desc(&ctx, &tmp, "Manual Confirm Channel").await;

    // 1. Publication in requires_attention WITHOUT any linked upload task must be rejected
    let pub_unlinked = sched_service::create_immediate_publication(
        &ctx,
        &vid,
        &cid,
        Some("Unlinked Attention Video"),
        "public",
        Some("UTC"),
        "Pre-upload conflict",
        true,
        "requires_attention",
    )
    .await
    .unwrap();
    assert!(pub_unlinked.linked_upload_task_id.is_none());
    let reject_unlinked = sched_service::mark_publication_completed(&ctx, &pub_unlinked.id, None).await;
    assert!(reject_unlinked.is_err());

    // 2. Publication in requires_attention WITH a linked upload task in requires_attention -> succeeds & syncs both!
    let pub_uploaded = sched_service::create_immediate_publication(
        &ctx,
        &vid,
        &cid,
        Some("Uploaded Attention Video"),
        "public",
        Some("UTC"),
        "Manual confirmation flow",
        true,
        "requires_attention",
    )
    .await
    .unwrap();

    let task = upload_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid.clone(),
            channel_id: cid.clone(),
            scheduled_publication_id: Some(pub_uploaded.id.clone()),
            title: Some("Uploaded Attention Video".to_string()),
            visibility: Some("public".to_string()),
            allow_reupload: true,
            ..Default::default()
        },
    )
    .await
    .unwrap();

    // Move upload task to requires_attention (simulating manual_confirmation stop)
    upload_service::update_upload_stage(
        &ctx,
        UpdateUploadStageInput {
            task_id: task.id.clone(),
            stage: "requires_attention".to_string(),
            progress_percent: Some(95),
            progress_indeterminate: Some(false),
            session_id: None,
            youtube_video_id: Some("YT_MAN_001".to_string()),
            youtube_video_url: Some("https://youtu.be/YT_MAN_001".to_string()),
            error_code: None,
            error_message: Some("Awaiting manual confirmation in YouTube Studio".to_string()),
            message: None,
            event_name: None,
        },
    )
    .await
    .unwrap();

    let view_before = ytbs_core::scheduler::repo::get_publication_view(ctx.db.pool(), &pub_uploaded.id)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(view_before.status, "requires_attention");
    assert_eq!(view_before.linked_upload_task_id.as_deref(), Some(task.id.as_str()));
    assert_eq!(view_before.linked_upload_stage.as_deref(), Some("requires_attention"));
    assert_eq!(view_before.youtube_video_url.as_deref(), Some("https://youtu.be/YT_MAN_001"));

    let completed_view = sched_service::mark_publication_completed(
        &ctx,
        &pub_uploaded.id,
        Some("Confirmed manually in Studio".to_string()),
    )
    .await
    .unwrap();
    assert_eq!(completed_view.status, "handed_off");
    assert_eq!(completed_view.validation_status, "pass");
    assert_eq!(completed_view.linked_upload_stage.as_deref(), Some("completed"));

    let synced_task = upload_repo::get_task_v4_view(ctx.db.pool(), &task.id)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(synced_task.upload_stage, "completed");
    assert_eq!(synced_task.state, "completed");
    assert_eq!(synced_task.verification_status, "verified");
    assert_eq!(synced_task.progress_percent, 100);
    assert!(synced_task.completed_at.is_some());

    // Verify pending_active filter excludes completed tasks while all/completed include them
    let (pending_rows, pending_total) = upload_repo::list_tasks_v4(
        ctx.db.pool(),
        Some(&cid),
        Some("pending_active"),
        None,
        None,
        None,
        None,
        None,
        true,
        100,
        0,
    )
    .await
    .unwrap();
    assert_eq!(pending_total, 0);
    assert!(pending_rows.is_empty());

    let (all_rows, all_total) = upload_repo::list_tasks_v4(
        ctx.db.pool(),
        Some(&cid),
        Some("all"),
        None,
        None,
        None,
        None,
        None,
        true,
        100,
        0,
    )
    .await
    .unwrap();
    assert_eq!(all_total, 1);
    assert_eq!(all_rows[0].id, task.id);
}

#[tokio::test]
async fn phase4_edit_queued_upload_task_single_and_bulk() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let (ch1, vid1, _ver1) = seed_channel_video_approved_desc(&ctx, &tmp, "Edit Channel One").await;
    let ch2 = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Edit Channel Two".to_string(),
            url: "https://youtube.com/@edit_two".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    // Create a linked immediate scheduled publication + queued upload task
    let pub1 = sched_service::create_immediate_publication(
        &ctx,
        &vid1,
        &ch1,
        Some("Initial Title"),
        "private",
        Some("UTC"),
        "Quick Upload batch qb_edit_1",
        false,
        "execution_pending",
    )
    .await
    .unwrap();

    let task1 = upload_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid1.clone(),
            channel_id: ch1.clone(),
            scheduled_publication_id: Some(pub1.id.clone()),
            title: Some("Initial Title".to_string()),
            description: Some("Initial description".to_string()),
            visibility: Some("private".to_string()),
            tags: Some(vec!["alpha".to_string()]),
            playlist_names: Some(vec!["Playlist A".to_string()]),
            ..Default::default()
        },
    )
    .await
    .unwrap();

    // Create valid thumbnail & subtitle files on disk
    let thumb_path = tmp.path().join("custom_thumb.jpg");
    std::fs::write(&thumb_path, vec![0xFFu8, 0xD8, 0xFF, 0xE0, 0x00, 0x10]).unwrap();
    let srt_path = tmp.path().join("captions.srt");
    std::fs::write(
        &srt_path,
        "1\n00:00:01,000 --> 00:00:03,000\nHello world\n",
    )
    .unwrap();

    let sched_utc = (Utc::now() + Duration::hours(6)).to_rfc3339();
    let edited = upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            channel_id: Some(ch2.id.clone()),
            title: Some("Updated Queue Title".to_string()),
            description: Some("Updated description body".to_string()),
            visibility: Some("scheduled".to_string()),
            scheduled_publish_utc: Some(sched_utc.clone()),
            scheduled_timezone: Some("Asia/Shanghai".to_string()),
            set_as_premiere: Some(true),
            audience_setting: Some("made_for_kids".to_string()),
            altered_content: Some("yes".to_string()),
            tags: Some(vec!["alpha".to_string(), "Beta".to_string(), "ALPHA".to_string()]),
            playlist_names: Some(vec!["Playlist A".to_string(), "Playlist B".to_string()]),
            confirmation_mode: Some("automated_after_explicit_opt_in".to_string()),
            thumbnail_file_path: Some(thumb_path.to_string_lossy().to_string()),
            subtitle_file_path: Some(srt_path.to_string_lossy().to_string()),
            subtitle_language: Some("en".to_string()),
            subtitle_enabled: Some(true),
            reset_to_queued: false,
        },
    )
    .await
    .unwrap();

    assert_eq!(edited.channel_id, ch2.id);
    assert!(edited.description_version_id.is_none());
    assert_eq!(edited.title, "Updated Queue Title");
    assert_eq!(edited.description, "Updated description body");
    assert_eq!(edited.visibility, "scheduled");
    assert_eq!(edited.scheduled_timezone, "Asia/Shanghai");
    assert!(edited.set_as_premiere);
    assert_eq!(edited.audience_setting, "made_for_kids");
    assert_eq!(edited.altered_content, "yes");
    assert_eq!(edited.tags_json, r#"["alpha","Beta"]"#);
    assert_eq!(edited.playlist_name, "Playlist A");
    assert_eq!(edited.playlist_names_json, r#"["Playlist A","Playlist B"]"#);
    assert_eq!(edited.confirmation_mode, "automated_after_explicit_opt_in");
    assert!(edited.thumbnail_asset_id.is_some());
    assert!(edited.subtitle_enabled);
    assert_eq!(edited.subtitle_language, "en");

    // Linked Publishing Calendar entry must be synced!
    let pub_after = sched_repo::get_publication(ctx.db.pool(), &pub1.id)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(pub_after.channel_id, ch2.id);
    assert_eq!(pub_after.title, "Updated Queue Title");
    assert_eq!(pub_after.publishing_mode, "scheduled");
    assert_eq!(pub_after.timezone, "Asia/Shanghai");

    // Auto-Upload cross-validation: schedule must be >= 15m after auto_upload_at_utc
    let auto_at = (Utc::now() + Duration::hours(2)).to_rfc3339();
    upload_service::update_tasks_auto_upload_schedule(
        &ctx,
        UpdateTasksAutoUploadInput {
            task_ids: vec![task1.id.clone()],
            enabled: true,
            auto_upload_at_utc: Some(auto_at),
            auto_upload_timezone: Some("UTC".to_string()),
            stagger_minutes: 0,
            switch_to_automatic_confirmation: false,
            reset_failed_to_queued: false,
        },
    )
    .await
    .unwrap();
    let too_early = (Utc::now() + Duration::hours(2) + Duration::minutes(5)).to_rfc3339();
    assert!(upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            visibility: Some("scheduled".to_string()),
            scheduled_publish_utc: Some(too_early),
            ..Default::default()
        },
    )
    .await
    .is_err());

    // Switching visibility back to unlisted clears schedule & premiere
    let unlisted = upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            visibility: Some("unlisted".to_string()),
            thumbnail_file_path: Some(String::new()),
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert_eq!(unlisted.visibility, "unlisted");
    assert!(unlisted.scheduled_publish_utc.is_none());
    assert!(!unlisted.set_as_premiere);
    assert!(unlisted.thumbnail_asset_id.is_none());

    // Validation guards: empty title, >100 char title
    assert!(upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            title: Some("   ".to_string()),
            ..Default::default()
        },
    )
    .await
    .is_err());
    assert!(upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            title: Some("A".repeat(101)),
            ..Default::default()
        },
    )
    .await
    .is_err());

    // Failed task can be edited and reset back to queued
    upload_service::update_upload_stage(
        &ctx,
        UpdateUploadStageInput {
            task_id: task1.id.clone(),
            stage: "failed".to_string(),
            progress_percent: Some(20),
            progress_indeterminate: Some(false),
            session_id: None,
            youtube_video_id: Some("YT_DRAFT_1".to_string()),
            youtube_video_url: Some("https://youtu.be/YT_DRAFT_1".to_string()),
            error_code: Some("NET_ERR".to_string()),
            error_message: Some("Network drop".to_string()),
            message: None,
            event_name: None,
        },
    )
    .await
    .unwrap();

    // Channel change blocked once youtube_video_id exists
    assert!(upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            channel_id: Some(ch1.clone()),
            ..Default::default()
        },
    )
    .await
    .is_err());

    // Metadata edit + reset_to_queued succeeds
    let reset_ok = upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task1.id.clone(),
            title: Some("Fixed Before Retry".to_string()),
            reset_to_queued: true,
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert_eq!(reset_ok.upload_stage, "queued");
    assert_eq!(reset_ok.state, "pending");
    assert!(reset_ok.error_message.is_none());
    assert_eq!(reset_ok.title, "Fixed Before Retry");

    // Second task for bulk edit test
    let vid2_path = tmp.path().join("p4_media").join("bulk_second.mp4");
    std::fs::write(&vid2_path, b"SECOND_VIDEO_BYTES_FOR_BULK_EDIT").unwrap();
    let imp2 = video_service::import_video_files(&ctx, vec![vid2_path], "p4_test", true, false)
        .await
        .unwrap();
    let vid2 = imp2.imported[0].id.clone();
    let (_desc2, ver2) = description_v2_service::save_version(
        &ctx,
        SaveDescriptionVersionInput {
            video_id: vid2.clone(),
            channel_id: ch2.id.clone(),
            content: "Desc 2".to_string(),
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
            title_input: Some("Bulk Second".to_string()),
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
            video_id: vid2.clone(),
            channel_id: ch2.id.clone(),
            version_id: Some(ver2.id),
        },
    )
    .await
    .unwrap();

    let task2 = upload_service::create_upload_task_v4(
        &ctx,
        CreateUploadTaskV4Input {
            video_id: vid2.clone(),
            channel_id: ch2.id.clone(),
            title: Some("Bulk Second".to_string()),
            visibility: Some("private".to_string()),
            tags: Some(vec!["existing".to_string()]),
            playlist_names: Some(vec!["Existing PL".to_string()]),
            ..Default::default()
        },
    )
    .await
    .unwrap();

    // Bulk append tags & playlists and set visibility to public
    let bulk_res = upload_service::bulk_update_upload_tasks_v4(
        &ctx,
        BulkUpdateUploadTasksV4Input {
            task_ids: vec![task1.id.clone(), task2.id.clone()],
            visibility: Some("public".to_string()),
            tags: Some(vec!["shared".to_string()]),
            tags_mode: "append".to_string(),
            playlist_names: Some(vec!["Shared PL".to_string()]),
            playlists_mode: "append".to_string(),
            altered_content: Some("no".to_string()),
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert_eq!(bulk_res.len(), 2);
    assert_eq!(bulk_res[0].visibility, "public");
    assert_eq!(bulk_res[1].visibility, "public");
    assert_eq!(bulk_res[1].tags_json, r#"["existing","shared"]"#);
    assert_eq!(bulk_res[1].playlist_names_json, r#"["Existing PL","Shared PL"]"#);
    assert_eq!(bulk_res[0].altered_content, "no");
    assert_eq!(bulk_res[1].altered_content, "no");

    // Start task2 (now active/locked) -> editing either single or bulk MUST fail atomically!
    let (_started, _sess, _att) = upload_service::start_upload_task(
        &ctx,
        &task2.id,
        "worker-test",
        "playwright_youtube_studio",
        None,
        None,
    )
    .await
    .unwrap();
    assert!(upload_service::update_upload_task_v4(
        &ctx,
        UpdateUploadTaskV4Input {
            task_id: task2.id.clone(),
            title: Some("Should Fail".to_string()),
            ..Default::default()
        },
    )
    .await
    .is_err());
    assert!(upload_service::bulk_update_upload_tasks_v4(
        &ctx,
        BulkUpdateUploadTasksV4Input {
            task_ids: vec![task1.id.clone(), task2.id.clone()],
            visibility: Some("private".to_string()),
            ..Default::default()
        },
    )
    .await
    .is_err());
    // Atomic rollback check: task1 must STILL be public!
    let t1_after = upload_repo::get_task_v4_view(ctx.db.pool(), &task1.id)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(t1_after.visibility, "public");
}
