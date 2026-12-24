use chrono::Utc;
use serde_json::json;
use tempfile::TempDir;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::models::{CreateChannelInput, CreateTemplateInput};
use ytbs_core::quick_upload::models::{
    CreateTagTemplateInput, PreviewQuickBatchScheduleInput, QuickScheduleItemInput,
    QuickSubmitItemInput, SaveQuickUploadDraftInput, SubmitQuickBatchInput,
    UpdateTagTemplateInput, UpsertChannelPlaylistsInput, UpsertPlaylistEntry,
};
use ytbs_core::quick_upload::{repo as qrepo, scanner, scheduler_bridge, service as qservice};
use ytbs_core::scheduler::models::CreatePublicationInput;
use ytbs_core::scheduler::service as sched_service;
use ytbs_core::services::{channel_service, description_service, video_service, AppContext};

async fn make_ctx(tmp: &TempDir) -> AppContext {
    let paths = AppPaths::resolve(Some(tmp.path().join("appdata"))).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    AppContext::new(db, paths, EventBus::new(128))
}

#[tokio::test]
async fn quick_upload_folder_scanner_matching_ambiguity_and_duplicates() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;
    let folder = tmp.path().join("batch_folder");
    std::fs::create_dir_all(&folder).unwrap();

    // Valid full quadruple: Song_A.mp4 + .JPG + .txt + .en.srt (mixed case)
    std::fs::write(folder.join("Song_A.mp4"), b"VIDEO_A_BYTES_001").unwrap();
    std::fs::write(folder.join("song_a.JPG"), b"\xff\xd8\xff\xe0MOCK_JPG").unwrap();
    std::fs::write(folder.join("Song_A.txt"), "Description for Song A").unwrap();
    std::fs::write(
        folder.join("Song_A.srt"),
        "1\n00:00:00,000 --> 00:00:02,500\nHello Song A\n",
    )
    .unwrap();

    // Missing optional SRT + PNG thumbnail + .mov video
    std::fs::write(folder.join("Song_B.mov"), b"VIDEO_B_BYTES_002").unwrap();
    std::fs::write(folder.join("Song_B.png"), b"\x89PNG\r\n\x1a\nMOCK_PNG").unwrap();
    std::fs::write(folder.join("Song_B.txt"), "Description for Song B").unwrap();

    // Ambiguous thumbnails (2 matches for same stem -> must NOT silently choose)
    std::fs::write(folder.join("Song_Amb.mkv"), b"VIDEO_AMB_BYTES_003").unwrap();
    std::fs::write(folder.join("Song_Amb.jpg"), b"\xff\xd8\xff\xe0THUMB1").unwrap();
    std::fs::write(folder.join("Song_Amb.png"), b"\x89PNG\r\n\x1a\nTHUMB2").unwrap();
    std::fs::write(folder.join("Song_Amb.txt"), "Ambiguous thumb txt").unwrap();

    // Exact duplicate content inside folder
    std::fs::write(folder.join("Song_A_Copy.mp4"), b"VIDEO_A_BYTES_001").unwrap();

    // Bare video with no thumbnail, no TXT, and no SRT (must scan as READY with zero warnings)
    std::fs::write(folder.join("Song_Bare.mp4"), b"VIDEO_BARE_BYTES_004").unwrap();

    // Unsupported and temp partial files
    std::fs::write(folder.join("Notes.pdf"), b"%PDF-1.4").unwrap();
    std::fs::write(folder.join("Copying.mp4.crdownload"), b"PARTIAL").unwrap();

    // Pre-import Song_B into Video Library to test duplicate_in_library detection
    video_service::import_video_files(&ctx, vec![folder.join("Song_B.mov")], "Seed", true, false)
        .await
        .unwrap();

    let summary = scanner::scan_quick_upload_folder(&ctx, folder.to_str().unwrap(), false, 10)
        .await
        .unwrap();

    assert_eq!(summary.videos_found, 5);
    assert!(summary.unsupported_files.iter().any(|f| f.ends_with("Notes.pdf")));
    assert!(summary.ignored_temp_files.iter().any(|f| f.ends_with(".crdownload")));

    let bare = summary.items.iter().find(|i| i.filename == "Song_Bare.mp4").unwrap();
    assert_eq!(bare.status, "READY");
    assert!(bare.warnings.is_empty());
    assert!(bare.matched_thumbnail.is_none());
    assert!(bare.matched_txt.is_none());
    assert!(bare.matched_srt.is_none());

    let a = summary.items.iter().find(|i| i.filename == "Song_A.mp4").unwrap();
    assert_eq!(a.status, "READY");
    assert!(a.matched_thumbnail.as_deref().unwrap_or("").ends_with("song_a.JPG"));
    assert!(a.matched_txt.as_deref().unwrap_or("").ends_with("Song_A.txt"));
    assert!(a.matched_srt.as_deref().unwrap_or("").ends_with("Song_A.srt"));
    assert!(a.srt_valid);
    assert_eq!(a.srt_cue_count, 1);

    let b = summary.items.iter().find(|i| i.filename == "Song_B.mov").unwrap();
    assert!(b.duplicate_in_library);
    assert!(b.existing_video_id.is_some());
    assert!(!b.uploaded_on_channel);
    assert!(!b.queued_on_channel);
    assert_eq!(b.status, "READY");

    let amb = summary.items.iter().find(|i| i.filename == "Song_Amb.mkv").unwrap();
    assert!(amb.thumbnail_ambiguous);
    assert_eq!(amb.thumbnail_candidates.len(), 2);
    assert!(amb.matched_thumbnail.is_none());

    let copy = summary.items.iter().find(|i| i.filename == "Song_A_Copy.mp4").unwrap();
    assert!(copy.duplicate_in_folder);
    assert_eq!(copy.status, "DUPLICATE");

    // Verify recursive subfolder scanning & same-folder stem disambiguation
    let sub_a = folder.join("SubA");
    let sub_b = folder.join("SubB");
    std::fs::create_dir_all(&sub_a).unwrap();
    std::fs::create_dir_all(&sub_b).unwrap();
    std::fs::write(sub_a.join("Nested.mp4"), b"SUB_A_BYTES").unwrap();
    std::fs::write(sub_a.join("Nested.jpg"), b"\xff\xd8\xff\xe0SUB_A_JPG").unwrap();
    std::fs::write(sub_a.join("Nested.txt"), "SubA description").unwrap();
    std::fs::write(sub_b.join("Nested.mp4"), b"SUB_B_BYTES").unwrap();
    std::fs::write(sub_b.join("Nested.png"), b"\x89PNG\r\n\x1a\nSUB_B_PNG").unwrap();
    std::fs::write(sub_b.join("Nested.txt"), "SubB description").unwrap();

    let rec_summary = scanner::scan_quick_upload_folder(&ctx, folder.to_str().unwrap(), true, 10)
        .await
        .unwrap();
    assert_eq!(rec_summary.videos_found, 7);
    let nested_a = rec_summary.items.iter().find(|i| i.video_path.contains("SubA")).unwrap();
    let nested_b = rec_summary.items.iter().find(|i| i.video_path.contains("SubB")).unwrap();
    assert!(!nested_a.thumbnail_ambiguous);
    assert!(!nested_b.thumbnail_ambiguous);
    assert!(nested_a.matched_thumbnail.as_deref().unwrap_or("").ends_with("Nested.jpg"));
    assert!(nested_b.matched_thumbnail.as_deref().unwrap_or("").ends_with("Nested.png"));
}

#[tokio::test]
async fn quick_upload_schedule_engine_section_10_1_and_edge_cases() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;
    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Schedule Test Channel".to_string(),
            url: "https://youtube.com/@schedtest".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    // Section 10.1 Exact 12-video / 3-day / 4-per-day / 2-hour-interval scenario
    let items_12: Vec<QuickScheduleItemInput> = (1..=12)
        .map(|i| QuickScheduleItemInput {
            item_key: format!("k{i}"),
            title: format!("Video {i:02}"),
            video_id: None,
            manual_date: None,
            manual_time: None,
        })
        .collect();

    let prev = scheduler_bridge::preview_quick_batch_schedule(
        &ctx,
        PreviewQuickBatchScheduleInput {
            channel_id: ch.id.clone(),
            timezone: Some("Asia/Kuala_Lumpur".to_string()),
            items: items_12.clone(),
            publishing_dates: vec![],
            start_date: Some("2027-05-01".to_string()),
            end_date: Some("2027-05-03".to_string()),
            first_time: "10:00".to_string(),
            interval_minutes: 120,
            max_per_day: 4,
            window_start: "08:00".to_string(),
            window_end: "20:00".to_string(),
            allow_past: false,
        },
    )
    .await
    .unwrap();

    assert_eq!(prev.valid_count, 12);
    assert_eq!(prev.conflict_count, 0);
    assert_eq!(prev.unscheduled_count, 0);
    assert_eq!(prev.days_used, 3);
    assert_eq!(prev.rows[0].local_datetime, "2027-05-01T10:00");
    assert_eq!(prev.rows[3].local_datetime, "2027-05-01T16:00");
    assert_eq!(prev.rows[4].local_datetime, "2027-05-02T10:00");
    assert_eq!(prev.rows[11].local_datetime, "2027-05-03T16:00");

    // Window exhaustion & insufficient dates: window ends 13:00 -> only 10:00 & 12:00 fit per day
    let prev_tight = scheduler_bridge::preview_quick_batch_schedule(
        &ctx,
        PreviewQuickBatchScheduleInput {
            channel_id: ch.id.clone(),
            timezone: Some("Asia/Kuala_Lumpur".to_string()),
            items: items_12.into_iter().take(6).collect(),
            publishing_dates: vec!["2027-06-01".to_string(), "2027-06-03".to_string()],
            start_date: None,
            end_date: None,
            first_time: "10:00".to_string(),
            interval_minutes: 120,
            max_per_day: 4,
            window_start: "08:00".to_string(),
            window_end: "13:00".to_string(),
            allow_past: false,
        },
    )
    .await
    .unwrap();
    assert_eq!(prev_tight.valid_count, 4);
    assert_eq!(prev_tight.unscheduled_count, 2);
    assert_eq!(prev_tight.unscheduled_items.len(), 2);

    // Seed an existing scheduled publication on 2027-07-01T10:00 UTC + test manual override preservation
    let dummy_vid = tmp.path().join("existing.mp4");
    std::fs::write(&dummy_vid, b"EXISTING_VID").unwrap();
    let imp = video_service::import_video_files(&ctx, vec![dummy_vid], "Seed", true, false)
        .await
        .unwrap();
    sched_service::create_publication(
        &ctx,
        CreatePublicationInput {
            video_id: imp.imported[0].id.clone(),
            channel_id: ch.id.clone(),
            title: Some("Occupied Slot".to_string()),
            local_datetime: Some("2027-07-01T10:00".to_string()),
            scheduled_at_utc: None,
            timezone: Some("UTC".to_string()),
            visibility: Some("public".to_string()),
            publishing_mode: Some("scheduled".to_string()),
            notes: String::new(),
            allow_duplicate: true,
            force_save_with_warnings: true,
        },
    )
    .await
    .unwrap();

    let prev_manual = scheduler_bridge::preview_quick_batch_schedule(
        &ctx,
        PreviewQuickBatchScheduleInput {
            channel_id: ch.id.clone(),
            timezone: Some("UTC".to_string()),
            items: vec![
                QuickScheduleItemInput {
                    item_key: "m1".to_string(),
                    title: "Manual Override Video".to_string(),
                    video_id: None,
                    manual_date: Some("2027-07-01".to_string()),
                    manual_time: Some("18:30".to_string()),
                },
                QuickScheduleItemInput {
                    item_key: "m2".to_string(),
                    title: "Auto Skips Occupied 10:00".to_string(),
                    video_id: None,
                    manual_date: None,
                    manual_time: None,
                },
            ],
            publishing_dates: vec![],
            start_date: Some("2027-07-01".to_string()),
            end_date: Some("2027-07-01".to_string()),
            first_time: "10:00".to_string(),
            interval_minutes: 60,
            max_per_day: 4,
            window_start: "08:00".to_string(),
            window_end: "22:00".to_string(),
            allow_past: false,
        },
    )
    .await
    .unwrap();
    assert_eq!(prev_manual.rows[0].local_datetime, "2027-07-01T18:30");
    assert!(prev_manual.rows[0].is_manual_override);
    assert_eq!(prev_manual.rows[1].local_datetime, "2027-07-01T11:00");
}

#[tokio::test]
async fn quick_upload_templates_playlists_drafts_and_idempotent_submission() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Main Quick Channel".to_string(),
            url: "https://youtube.com/@mainquick".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    // New channel must default audience to not_made_for_kids (not "unset")
    let qctx = qservice::get_channel_quick_context(&ctx, &ch.id).await.unwrap();
    assert_eq!(
        qctx["upload_settings"]["default_audience"].as_str(),
        Some("not_made_for_kids")
    );

    // Description template visibility check (channel-owned + global included)
    let _tpl = description_service::create_template(
        &ctx,
        CreateTemplateInput {
            name: "Quick Tpl".to_string(),
            category: "Music".to_string(),
            description: "Quick template".to_string(),
            content: "Title: {{title}}".to_string(),
            is_default: false,
            channel_id: Some(ch.id.clone()),
        },
    )
    .await
    .unwrap();

    // Tag Templates CRUD
    let tt = qservice::create_tag_template(
        &ctx,
        CreateTagTemplateInput {
            name: "Relaxing Pack".to_string(),
            channel_id: Some(ch.id.clone()),
            tags: vec!["ambient".to_string(), "lofi".to_string()],
            notes: String::new(),
        },
    )
    .await
    .unwrap();
    let updated_tt = qservice::update_tag_template(
        &ctx,
        UpdateTagTemplateInput {
            id: tt.id.clone(),
            name: Some("Relaxing Pack v2".to_string()),
            channel_id: None,
            tags: Some(vec!["ambient".to_string(), "sleep".to_string()]),
            notes: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(updated_tt.name, "Relaxing Pack v2");

    // Channel Playlists Upsert: verify exact Studio sort_order preservation & prepend behavior
    let pls = qservice::upsert_channel_playlists(
        &ctx,
        UpsertChannelPlaylistsInput {
            channel_id: ch.id.clone(),
            playlists: vec![
                UpsertPlaylistEntry {
                    youtube_playlist_id: Some("PL_002".to_string()),
                    title: "Zebra Beats".to_string(),
                    visibility: "public".to_string(),
                    source: "studio_synced".to_string(),
                    sort_order: Some(0),
                },
                UpsertPlaylistEntry {
                    youtube_playlist_id: Some("PL_001".to_string()),
                    title: "Deep Focus".to_string(),
                    visibility: "public".to_string(),
                    source: "studio_synced".to_string(),
                    sort_order: Some(1),
                },
            ],
            replace_synced: true,
            prepend: false,
        },
    )
    .await
    .unwrap();
    assert_eq!(pls.len(), 2);
    assert_eq!(pls[0].title, "Zebra Beats");
    assert_eq!(pls[0].sort_order, 0);
    assert_eq!(pls[1].title, "Deep Focus");
    assert_eq!(pls[1].sort_order, 1);

    // Prepending a newly created playlist places it at sort_order=0 without scrambling existing items
    let pls_after_prepend = qservice::upsert_channel_playlists(
        &ctx,
        UpsertChannelPlaylistsInput {
            channel_id: ch.id.clone(),
            playlists: vec![UpsertPlaylistEntry {
                youtube_playlist_id: Some("PL_003".to_string()),
                title: "Midnight Piano".to_string(),
                visibility: "unlisted".to_string(),
                source: "studio_created".to_string(),
                sort_order: None,
            }],
            replace_synced: false,
            prepend: true,
        },
    )
    .await
    .unwrap();
    assert_eq!(pls_after_prepend.len(), 3);
    assert_eq!(pls_after_prepend[0].title, "Midnight Piano");
    assert_eq!(pls_after_prepend[0].sort_order, 0);
    assert_eq!(pls_after_prepend[1].title, "Zebra Beats");
    assert_eq!(pls_after_prepend[1].sort_order, 1);
    assert_eq!(pls_after_prepend[2].title, "Deep Focus");
    assert_eq!(pls_after_prepend[2].sort_order, 2);

    // Draft Save / Get / List
    let draft = qservice::save_draft(
        &ctx,
        SaveQuickUploadDraftInput {
            id: None,
            name: "November Drops".to_string(),
            folder_path: tmp.path().to_string_lossy().to_string(),
            channel_id: Some(ch.id.clone()),
            config_json: json!({"audience": "not_made_for_kids"}),
            items_json: json!([{"title": "Track 01"}]),
            status: "draft".to_string(),
            kind: "draft".to_string(),
            category: String::new(),
            notes: String::new(),
            is_pinned: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(qrepo::list_drafts(ctx.db.pool()).await.unwrap().len(), 1);

    // Media prep for Batch Submission
    let media = tmp.path().join("submit_media");
    std::fs::create_dir_all(&media).unwrap();
    let vid = media.join("track_01.mp4");
    let thumb = media.join("track_01.jpg");
    let srt = media.join("track_01.srt");
    std::fs::write(&vid, b"QUICK_UPLOAD_VIDEO_BYTES").unwrap();
    std::fs::write(&thumb, b"\xff\xd8\xff\xe0THUMB").unwrap();
    std::fs::write(&srt, "1\n00:00:00,000 --> 00:00:02,000\nTrack caption\n").unwrap();

    let batch_req = SubmitQuickBatchInput {
        quick_batch_id: "batch-idemp-001".to_string(),
        channel_id: ch.id.clone(),
        draft_id: Some(draft.id.clone()),
        auto_upload_enabled: false,
        auto_upload_at_utc: None,
        auto_upload_timezone: None,
        cooldown_min_sec: None,
        cooldown_max_sec: None,
        items: vec![QuickSubmitItemInput {
            item_key: vid.to_string_lossy().to_string(),
            video_path: vid.to_string_lossy().to_string(),
            title: "Track 01 Final".to_string(),
            description: "Official description for Track 01".to_string(),
            description_source: "txt".to_string(),
            template_id: None,
            description_version_id: None,
            thumbnail_path: Some(thumb.to_string_lossy().to_string()),
            audience_setting: Some("not_made_for_kids".to_string()),
            tags: Some(vec!["ambient".to_string(), "focus".to_string()]),
            playlist_name: Some("Deep Focus".to_string()),
            playlist_names: Some(vec![
                "Deep Focus".to_string(),
                "Relaxing Piano, Vol. 1".to_string(),
                "deep focus".to_string(),
            ]),
            subtitle_enabled: true,
            subtitle_path: Some(srt.to_string_lossy().to_string()),
            subtitle_language: "en".to_string(),
            visibility: "scheduled".to_string(),
            scheduled_publish_utc: Some("2028-02-01T10:00:00Z".to_string()),
            scheduled_timezone: Some("UTC".to_string()),
            scheduled_local_datetime: Some("2028-02-01T10:00".to_string()),
            set_as_premiere: true,
            altered_content: "no".to_string(),
            is_simulated: false,
            allow_reupload: false,
        }],
    };

    let res1 = qservice::submit_quick_upload_batch(&ctx, batch_req.clone())
        .await
        .unwrap();
    let tasks1 = res1["tasks"].as_array().unwrap();
    assert_eq!(tasks1.len(), 1);
    assert_eq!(tasks1[0]["subtitle_enabled"], true);
    assert_eq!(tasks1[0]["altered_content"], "no");
    assert_eq!(tasks1[0]["subtitle_language"], "en");
    assert_eq!(tasks1[0]["set_as_premiere"], true);
    assert_eq!(tasks1[0]["quick_batch_id"], "batch-idemp-001");
    assert_eq!(tasks1[0]["audience_setting"], "not_made_for_kids");
    assert_eq!(tasks1[0]["playlist_name"], "Deep Focus");
    assert_eq!(
        tasks1[0]["playlist_names_json"],
        r#"["Deep Focus","Relaxing Piano, Vol. 1"]"#
    );
    assert!(tasks1[0]["scheduled_publication_id"].as_str().is_some());
    assert!(tasks1[0]["description_version_id"].as_str().is_some());

    // Idempotent duplicate click / re-submission returns exact same task without creating a second task
    let res2 = qservice::submit_quick_upload_batch(&ctx, batch_req)
        .await
        .unwrap();
    let tasks2 = res2["tasks"].as_array().unwrap();
    assert_eq!(tasks2.len(), 1);
    assert_eq!(tasks1[0]["id"], tasks2[0]["id"]);

    let reloaded_draft = qrepo::get_draft(ctx.db.pool(), &draft.id).await.unwrap().unwrap();
    assert_eq!(reloaded_draft.status, "submitted");

    // Verify description_source = "none" and subtitle_enabled = false
    let bare_vid = media.join("track_none.mp4");
    std::fs::write(&bare_vid, b"QUICK_UPLOAD_NONE_DESC_VIDEO").unwrap();
    let none_req = SubmitQuickBatchInput {
        quick_batch_id: "batch-none-desc-002".to_string(),
        channel_id: ch.id.clone(),
        draft_id: None,
        auto_upload_enabled: false,
        auto_upload_at_utc: None,
        auto_upload_timezone: None,
        cooldown_min_sec: None,
        cooldown_max_sec: None,
        items: vec![QuickSubmitItemInput {
            item_key: bare_vid.to_string_lossy().to_string(),
            video_path: bare_vid.to_string_lossy().to_string(),
            title: "Track None Desc".to_string(),
            description: "".to_string(),
            description_source: "none".to_string(),
            template_id: None,
            description_version_id: None,
            thumbnail_path: None,
            audience_setting: Some("not_made_for_kids".to_string()),
            tags: None,
            playlist_name: None,
            playlist_names: None,
            subtitle_enabled: false,
            subtitle_path: None,
            subtitle_language: "en".to_string(),
            visibility: "private".to_string(),
            scheduled_publish_utc: None,
            scheduled_timezone: None,
            scheduled_local_datetime: None,
            set_as_premiere: true,
            altered_content: "unset".to_string(),
            is_simulated: false,
            allow_reupload: false,
        }],
    };
    let res_none = qservice::submit_quick_upload_batch(&ctx, none_req)
        .await
        .unwrap();
    let tasks_none = res_none["tasks"].as_array().unwrap();
    assert_eq!(tasks_none.len(), 1);
    assert!(tasks_none[0]["description_version_id"].is_null());
    assert_eq!(tasks_none[0]["subtitle_enabled"], false);
    assert_eq!(tasks_none[0]["set_as_premiere"], false);
    assert!(tasks_none[0]["scheduled_publication_id"].as_str().is_some());
    let pubs_none = res_none["scheduled_publications"].as_array().unwrap();
    assert_eq!(pubs_none.len(), 1);
    assert_eq!(pubs_none[0]["publishing_mode"], "immediate_handoff");
    assert_eq!(pubs_none[0]["visibility"], "private");
    assert_eq!(pubs_none[0]["status"], "execution_pending");

    // Verify direct-publish completion updates the Publishing Calendar entry to 'handed_off'
    let task_id_none = tasks_none[0]["id"].as_str().unwrap().to_string();
    let pub_id_none = pubs_none[0]["id"].as_str().unwrap().to_string();
    for st in ["preparing", "browser_starting", "authenticating", "verifying"] {
        ytbs_core::upload::service::update_upload_stage(
            &ctx,
            ytbs_core::upload::models::UpdateUploadStageInput {
                task_id: task_id_none.clone(),
                stage: st.to_string(),
                progress_percent: None,
                progress_indeterminate: Some(false),
                session_id: None,
                youtube_video_id: Some("DIRECTPUB001".to_string()),
                youtube_video_url: Some("https://youtu.be/DIRECTPUB001".to_string()),
                error_code: None,
                error_message: None,
                message: Some(format!("Stage {st}")),
                event_name: None,
            },
        )
        .await
        .unwrap();
    }
    ytbs_core::upload::service::record_upload_verification(
        &ctx,
        ytbs_core::upload::models::RecordVerificationInput {
            task_id: task_id_none,
            session_id: None,
            overall_status: "verified".to_string(),
            file_upload_verified: true,
            video_record_verified: true,
            metadata_verified: true,
            thumbnail_verified: true,
            visibility_verified: true,
            schedule_verified: true,
            subtitle_verified: false,
            observed_video_id: Some("DIRECTPUB001".to_string()),
            observed_video_url: Some("https://youtu.be/DIRECTPUB001".to_string()),
            observed_title: Some("Track None Desc".to_string()),
            observed_visibility: Some("private".to_string()),
            observed_schedule_text: None,
            limitations: vec![],
            details_json: "{}".to_string(),
        },
    )
    .await
    .unwrap();
    let cal_pub = ytbs_core::scheduler::repo::get_publication_view(ctx.db.pool(), &pub_id_none)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(cal_pub.status, "handed_off");
    assert_eq!(cal_pub.publishing_mode, "immediate_handoff");
    assert_eq!(cal_pub.visibility, "private");
    let _ = Utc::now();
}

#[tokio::test]
async fn channel_scoped_duplicate_detection_and_recovery_semantics() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch_a = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Channel Alpha".to_string(),
            url: "https://youtube.com/@alpha".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();
    let ch_b = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Channel Beta".to_string(),
            url: "https://youtube.com/@beta".to_string(),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap();

    let folder = tmp.path().join("dup_suite");
    std::fs::create_dir_all(&folder).unwrap();
    let v1 = folder.join("Video_One.mp4");
    let v2 = folder.join("Video_Two.mp4");
    std::fs::write(&v1, b"UNIQUE_VIDEO_ONE_PAYLOAD_111").unwrap();
    std::fs::write(&v2, b"UNIQUE_VIDEO_TWO_PAYLOAD_222").unwrap();

    // 1. Pre-import both into Video Library (neither uploaded yet) -> both MUST scan as READY, not DUPLICATE
    video_service::import_video_files(&ctx, vec![v1.clone(), v2.clone()], "Library Seed", false, false)
        .await
        .unwrap();

    let scan_before = scanner::scan_quick_upload_folder_for_channel(
        &ctx,
        folder.to_str().unwrap(),
        false,
        10,
        Some(&ch_a.id),
    )
    .await
    .unwrap();
    for item in &scan_before.items {
        assert!(item.duplicate_in_library);
        assert!(!item.uploaded_on_channel);
        assert!(!item.queued_on_channel);
        assert_eq!(item.channel_upload_status, "none");
        assert_eq!(item.status, "READY");
    }

    // 2. Submit ONLY Video_One to Channel Alpha -> Video_One becomes DUPLICATE (queued) on Alpha,
    //    while Video_Two remains READY on Alpha, and BOTH remain READY on Channel Beta!
    let sub1 = qservice::submit_quick_upload_batch(
        &ctx,
        SubmitQuickBatchInput {
            quick_batch_id: "dup-batch-1".to_string(),
            channel_id: ch_a.id.clone(),
            draft_id: None,
            auto_upload_enabled: false,
            auto_upload_at_utc: None,
            auto_upload_timezone: None,
            cooldown_min_sec: None,
            cooldown_max_sec: None,
            items: vec![QuickSubmitItemInput {
                item_key: v1.to_string_lossy().to_string(),
                video_path: v1.to_string_lossy().to_string(),
                title: "Video One".to_string(),
                description: "Desc 1".to_string(),
                description_source: "custom".to_string(),
                template_id: None,
                description_version_id: None,
                thumbnail_path: None,
                audience_setting: Some("not_made_for_kids".to_string()),
                tags: None,
                playlist_name: None,
            playlist_names: None,
                subtitle_enabled: false,
                subtitle_path: None,
                subtitle_language: String::new(),
                visibility: "private".to_string(),
                scheduled_publish_utc: None,
                scheduled_timezone: Some("UTC".to_string()),
                scheduled_local_datetime: None,
                set_as_premiere: false,
                altered_content: "unset".to_string(),
                is_simulated: false,
                allow_reupload: false,
            }],
        },
    )
    .await
    .unwrap();
    let task_id_1 = sub1["tasks"][0]["id"].as_str().unwrap().to_string();

    let scan_alpha = scanner::scan_quick_upload_folder_for_channel(
        &ctx,
        folder.to_str().unwrap(),
        false,
        10,
        Some(&ch_a.id),
    )
    .await
    .unwrap();
    let a_v1 = scan_alpha.items.iter().find(|i| i.filename == "Video_One.mp4").unwrap();
    let a_v2 = scan_alpha.items.iter().find(|i| i.filename == "Video_Two.mp4").unwrap();
    assert!(a_v1.queued_on_channel);
    assert_eq!(a_v1.status, "DUPLICATE");
    assert!(!a_v2.queued_on_channel && !a_v2.uploaded_on_channel);
    assert_eq!(a_v2.status, "READY");

    let scan_beta = scanner::scan_quick_upload_folder_for_channel(
        &ctx,
        folder.to_str().unwrap(),
        false,
        10,
        Some(&ch_b.id),
    )
    .await
    .unwrap();
    let b_v1 = scan_beta.items.iter().find(|i| i.filename == "Video_One.mp4").unwrap();
    assert!(!b_v1.queued_on_channel && !b_v1.uploaded_on_channel);
    assert_eq!(b_v1.status, "READY");
    assert_eq!(b_v1.uploaded_channel_names, vec!["Channel Alpha".to_string()]);

    // 3. Lightweight channel-switch check matches full scan results
    let recheck = scanner::check_quick_upload_channel_duplicates(
        &ctx,
        ytbs_core::quick_upload::models::CheckChannelDuplicatesInput {
            channel_id: Some(ch_a.id.clone()),
            items: scan_beta
                .items
                .iter()
                .map(|i| ytbs_core::quick_upload::models::CheckChannelDuplicateItemInput {
                    item_key: i.item_key.clone(),
                    video_path: i.video_path.clone(),
                    file_size: i.file_size,
                    sha256: i.sha256.clone(),
                })
                .collect(),
        },
    )
    .await
    .unwrap();
    let rc_v1 = recheck.iter().find(|r| r.item_key == b_v1.item_key).unwrap();
    assert!(rc_v1.queued_on_channel);
    assert_eq!(rc_v1.channel_upload_status, "queued");

    // 4. Cancel task 1 on Channel Alpha -> Video_One must become READY again and allow clean re-submission
    //    with allow_reupload=false (no SQLite UNIQUE constraint failure!)
    ytbs_core::upload::service::update_upload_stage(
        &ctx,
        ytbs_core::upload::models::UpdateUploadStageInput {
            task_id: task_id_1.clone(),
            session_id: None,
            stage: "cancelled".to_string(),
            progress_percent: None,
            progress_indeterminate: None,
            youtube_video_id: None,
            youtube_video_url: None,
            error_code: None,
            error_message: None,
            message: Some("Cancelled by user".to_string()),
            event_name: None,
        },
    )
    .await
    .unwrap();

    let scan_after_cancel = scanner::scan_quick_upload_folder_for_channel(
        &ctx,
        folder.to_str().unwrap(),
        false,
        10,
        Some(&ch_a.id),
    )
    .await
    .unwrap();
    let a_v1_cancelled = scan_after_cancel
        .items
        .iter()
        .find(|i| i.filename == "Video_One.mp4")
        .unwrap();
    assert!(!a_v1_cancelled.queued_on_channel && !a_v1_cancelled.uploaded_on_channel);
    assert_eq!(a_v1_cancelled.channel_upload_status, "failed_previously");
    assert_eq!(a_v1_cancelled.status, "READY");

    let sub_retry = qservice::submit_quick_upload_batch(
        &ctx,
        SubmitQuickBatchInput {
            quick_batch_id: "dup-batch-retry".to_string(),
            channel_id: ch_a.id.clone(),
            draft_id: None,
            auto_upload_enabled: false,
            auto_upload_at_utc: None,
            auto_upload_timezone: None,
            cooldown_min_sec: None,
            cooldown_max_sec: None,
            items: vec![QuickSubmitItemInput {
                item_key: v1.to_string_lossy().to_string(),
                video_path: v1.to_string_lossy().to_string(),
                title: "Video One Retry".to_string(),
                description: "Desc 1 Retry".to_string(),
                description_source: "custom".to_string(),
                template_id: None,
                description_version_id: None,
                thumbnail_path: None,
                audience_setting: Some("not_made_for_kids".to_string()),
                tags: None,
                playlist_name: None,
            playlist_names: None,
                subtitle_enabled: false,
                subtitle_path: None,
                subtitle_language: String::new(),
                visibility: "private".to_string(),
                scheduled_publish_utc: None,
                scheduled_timezone: Some("UTC".to_string()),
                scheduled_local_datetime: None,
                set_as_premiere: false,
                altered_content: "unset".to_string(),
                is_simulated: false,
                allow_reupload: false,
            }],
        },
    )
    .await
    .unwrap();
    assert_eq!(sub_retry["tasks"].as_array().unwrap().len(), 1);

    // 5. Overwrite Video_Two at the exact same path with new bytes -> import & submit refresh hash cleanly
    std::fs::write(&v2, b"REPLACED_VIDEO_TWO_LONGER_CONTENT_999999").unwrap();
    let reimport = video_service::import_video_files(&ctx, vec![v2.clone()], "Overwrite", false, false)
        .await
        .unwrap();
    assert_eq!(reimport.imported.len(), 1);
    assert_eq!(reimport.duplicates_skipped.len(), 0);
    assert_eq!(reimport.imported[0].file_size, 40);
}
