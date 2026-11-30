use chrono::{Duration, Utc};
use std::collections::BTreeMap;
use std::path::PathBuf;
use tempfile::TempDir;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::models::{
    ApproveDescriptionInput, CreateChannelInput, SaveDescriptionVersionInput,
};
use ytbs_core::scheduler::models::{
    BulkScheduleRequest, CreatePublicationInput, CreateRecurringRuleInput,
    CustomChannelRuleOverride, UpdatePublicationInput, UpsertChannelScheduleProfileInput,
};
use ytbs_core::scheduler::{conflicts, local_service, planner, recurrence, repo, service};
use ytbs_core::services::{
    channel_service, description_v2_service, video_service, AppContext,
};

async fn make_ctx(tmp: &TempDir) -> AppContext {
    let paths = AppPaths::resolve(Some(tmp.path().join("appdata"))).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    let events = EventBus::new(128);
    AppContext::new(db, paths, events)
}

async fn seed_channel(ctx: &AppContext, name: &str) -> String {
    channel_service::create_channel(
        ctx,
        CreateChannelInput {
            name: name.to_string(),
            url: format!("https://youtube.com/@{}", name.to_lowercase().replace(' ', "_")),
            is_enabled: true,
            notes: String::new(),
            profile_dir: None,
            default_template_id: None,
            account_group: String::new(),
        },
    )
    .await
    .unwrap()
    .id
}

async fn seed_videos(ctx: &AppContext, tmp: &TempDir, count: usize) -> Vec<(String, PathBuf)> {
    let dir = tmp.path().join("media");
    std::fs::create_dir_all(&dir).unwrap();
    let mut paths = Vec::with_capacity(count);
    for i in 1..=count {
        let vp = dir.join(format!("video_{i:04}.mp4"));
        let tp = dir.join(format!("video_{i:04}.txt"));
        std::fs::write(&vp, format!("VIDEO_BYTES_{i:04}_CONTENT_PAYLOAD")).unwrap();
        std::fs::write(&tp, format!("Lyrics for track {i:04}")).unwrap();
        paths.push(vp);
    }
    let summary = video_service::import_video_files(ctx, paths.clone(), "p3_test", true, false)
        .await
        .unwrap();
    assert_eq!(summary.imported.len(), count);
    summary
        .imported
        .into_iter()
        .map(|v| (v.id, PathBuf::from(v.file_path)))
        .collect()
}

async fn approve_description(ctx: &AppContext, video_id: &str, channel_id: &str, text: &str) {
    let (_desc, ver) = description_v2_service::save_version(
        ctx,
        SaveDescriptionVersionInput {
            video_id: video_id.to_string(),
            channel_id: channel_id.to_string(),
            content: text.to_string(),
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
            title_input: None,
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
            video_id: video_id.to_string(),
            channel_id: channel_id.to_string(),
            version_id: Some(ver.id),
        },
    )
    .await
    .unwrap();
}

#[tokio::test]
async fn phase3_channel_profiles_dst_and_default_templates() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    // Seeded default templates from migration 005/database::seed_defaults
    let templates = service::list_schedule_templates(&ctx).await.unwrap();
    assert!(templates.len() >= 3);

    let ch = seed_channel(&ctx, "KL Music").await;
    let prof = service::upsert_channel_schedule_profile(
        &ctx,
        UpsertChannelScheduleProfileInput {
            channel_id: ch.clone(),
            timezone: "America/New_York".to_string(),
            allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
            preferred_times: vec!["02:30".to_string(), "18:00".to_string()],
            max_per_day: 2,
            max_per_week: 10,
            min_interval_minutes: 60,
            blackout_dates: vec!["2030-03-15".to_string()],
            priority_dates: vec!["2030-03-10".to_string()],
            default_visibility: "public".to_string(),
            default_publishing_mode: "scheduled".to_string(),
            dst_ambiguous_policy: "later".to_string(),
            dst_nonexistent_policy: "shift_forward".to_string(),
            require_approved_description: false,
            missing_caption_policy: "warning".to_string(),
            empty_caption_policy: "warning".to_string(),
        },
    )
    .await
    .unwrap();
    assert_eq!(prof.timezone, "America/New_York");
    assert_eq!(prof.dst_ambiguous_policy, "later");

    // Invalid timezone rejected
    let bad = service::upsert_channel_schedule_profile(
        &ctx,
        UpsertChannelScheduleProfileInput {
            channel_id: ch.clone(),
            timezone: "Mars/Olympus_Mons".to_string(),
            allowed_days: vec![1, 2, 3],
            preferred_times: vec!["12:00".to_string()],
            max_per_day: 1,
            max_per_week: 7,
            min_interval_minutes: 60,
            blackout_dates: vec![],
            priority_dates: vec![],
            default_visibility: "public".to_string(),
            default_publishing_mode: "scheduled".to_string(),
            dst_ambiguous_policy: "earlier".to_string(),
            dst_nonexistent_policy: "shift_forward".to_string(),
            require_approved_description: false,
            missing_caption_policy: "warning".to_string(),
            empty_caption_policy: "warning".to_string(),
        },
    )
    .await;
    assert!(bad.is_err());

    // Spring-forward nonexistent time in America/New_York: 2030-03-10 02:30 -> shifted transparently
    let vids = seed_videos(&ctx, &tmp, 1).await;
    let (pub_view, _) = service::create_publication(
        &ctx,
        CreatePublicationInput {
            video_id: vids[0].0.clone(),
            channel_id: ch.clone(),
            title: Some("DST Spring Forward Test".to_string()),
            local_datetime: Some("2030-03-10T02:30".to_string()),
            scheduled_at_utc: None,
            timezone: Some("America/New_York".to_string()),
            visibility: None,
            publishing_mode: None,
            notes: String::new(),
            allow_duplicate: false,
            force_save_with_warnings: true,
        },
    )
    .await
    .unwrap();
    assert!(
        pub_view.dst_resolution_note.is_some(),
        "DST shift must be transparently recorded"
    );
}

#[tokio::test]
async fn phase3_bulk_scheduling_strategies_100_videos_and_transaction_rollback() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch1 = seed_channel(&ctx, "Channel Alpha").await;
    let ch2 = seed_channel(&ctx, "Channel Beta").await;

    // Configure both channels to not require pre-approved descriptions for fast bulk test,
    // and allow 5/day, 35/week, 60m interval in Asia/Kuala_Lumpur.
    for ch in [&ch1, &ch2] {
        service::upsert_channel_schedule_profile(
            &ctx,
            UpsertChannelScheduleProfileInput {
                channel_id: ch.clone(),
                timezone: "Asia/Kuala_Lumpur".to_string(),
                allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
                preferred_times: vec![
                    "09:00".to_string(),
                    "12:00".to_string(),
                    "15:00".to_string(),
                    "18:00".to_string(),
                    "21:00".to_string(),
                ],
                max_per_day: 5,
                max_per_week: 35,
                min_interval_minutes: 60,
                blackout_dates: vec![],
                priority_dates: vec![],
                default_visibility: "public".to_string(),
                default_publishing_mode: "scheduled".to_string(),
                dst_ambiguous_policy: "earlier".to_string(),
                dst_nonexistent_policy: "shift_forward".to_string(),
                require_approved_description: false,
                missing_caption_policy: "warning".to_string(),
                empty_caption_policy: "warning".to_string(),
            },
        )
        .await
        .unwrap();
    }

    let vids = seed_videos(&ctx, &tmp, 100).await;
    let video_ids: Vec<String> = vids.iter().map(|(id, _)| id.clone()).collect();

    // 1. Round-robin preview across 2 channels (100 videos -> 50 per channel, fits cleanly in 15 days at 5/day)
    let req = BulkScheduleRequest {
        plan_name: "100 Video Round Robin".to_string(),
        video_ids: video_ids.clone(),
        channel_ids: vec![ch1.clone(), ch2.clone()],
        start_date: "2030-05-01".to_string(),
        end_date: "2030-05-20".to_string(),
        start_time: "09:00".to_string(),
        timezone: "Asia/Kuala_Lumpur".to_string(),
        strategy: "round_robin".to_string(),
        allowed_days: None,
        preferred_times: None,
        max_per_day: None,
        max_per_week: None,
        min_interval_minutes: None,
        blackout_dates: vec![],
        priority_dates: vec![],
        channel_overrides: vec![],
        allow_duplicate: false,
        allow_partial: false,
        notes: "bulk test".to_string(),
    };

    let preview = planner::preview_bulk_schedule(&ctx, &req).await.unwrap();
    assert_eq!(preview.total_videos, 100);
    assert_eq!(preview.total_tasks, 100);
    assert_eq!(preview.channel_count, 2);
    assert_eq!(preview.blocked_count, 0);
    assert_eq!(preview.items[0].channel_id, ch1);
    assert_eq!(preview.items[1].channel_id, ch2);

    // 2. Confirm transactional bulk schedule
    let confirmed = planner::confirm_bulk_schedule(&ctx, &req).await.unwrap();
    assert_eq!(confirmed.created.len(), 100);
    assert_eq!(confirmed.rejected.len(), 0);

    // Two channels CAN publish at the exact same timestamp (2030-05-01 09:00 Asia/Kuala_Lumpur)
    assert_eq!(
        confirmed.created[0].scheduled_at_utc,
        confirmed.created[1].scheduled_at_utc
    );
    assert_ne!(confirmed.created[0].channel_id, confirmed.created[1].channel_id);

    // 3. Re-submitting the same 100 videos to same channels without allow_duplicate must ROLL BACK completely!
    let dup_err = planner::confirm_bulk_schedule(&ctx, &req).await;
    assert!(dup_err.is_err());
    let (_, count_after_rollback) =
        service::get_calendar_events(&ctx, None, None, None, None, None, None, 200, 0)
            .await
            .unwrap();
    assert_eq!(
        count_after_rollback, 100,
        "Blocked bulk commit must roll back completely without partial writes"
    );

    // 4. Custom rules override test with sequential strategy on a fresh channel
    let ch3 = seed_channel(&ctx, "Channel Gamma").await;
    service::upsert_channel_schedule_profile(
        &ctx,
        UpsertChannelScheduleProfileInput {
            channel_id: ch3.clone(),
            timezone: "UTC".to_string(),
            allowed_days: vec![1, 3, 5],
            preferred_times: vec!["10:00".to_string()],
            max_per_day: 1,
            max_per_week: 3,
            min_interval_minutes: 60,
            blackout_dates: vec![],
            priority_dates: vec![],
            default_visibility: "public".to_string(),
            default_publishing_mode: "scheduled".to_string(),
            dst_ambiguous_policy: "earlier".to_string(),
            dst_nonexistent_policy: "shift_forward".to_string(),
            require_approved_description: false,
            missing_caption_policy: "warning".to_string(),
            empty_caption_policy: "warning".to_string(),
        },
    )
    .await
    .unwrap();

    let custom_req = BulkScheduleRequest {
        plan_name: "Custom Rules Plan".to_string(),
        video_ids: video_ids[0..4].to_vec(),
        channel_ids: vec![ch3.clone()],
        start_date: "2030-06-03".to_string(), // Monday
        end_date: "2030-06-14".to_string(),
        start_time: "14:00".to_string(),
        timezone: "UTC".to_string(),
        strategy: "custom_rules".to_string(),
        allowed_days: None,
        preferred_times: None,
        max_per_day: None,
        max_per_week: None,
        min_interval_minutes: None,
        blackout_dates: vec![],
        priority_dates: vec![],
        channel_overrides: vec![CustomChannelRuleOverride {
            channel_id: ch3.clone(),
            timezone: Some("UTC".to_string()),
            allowed_days: Some(vec![1, 3, 5]),
            preferred_times: Some(vec!["14:00".to_string()]),
            max_per_day: Some(1),
            max_per_week: Some(3),
            min_interval_minutes: Some(60),
            blackout_dates: Some(vec!["2030-06-05".to_string()]), // Skip Wednesday
            priority_dates: None,
        }],
        allow_duplicate: false,
        allow_partial: false,
        notes: String::new(),
    };
    let custom_preview = planner::preview_bulk_schedule(&ctx, &custom_req).await.unwrap();
    assert_eq!(custom_preview.blocked_count, 0);
    // Should skip 2030-06-05 blackout!
    assert!(
        custom_preview
            .items
            .iter()
            .all(|it| it.scheduled_date != "2030-06-05"),
        "Blackout date 2030-06-05 must be respected"
    );
}

#[tokio::test]
async fn phase3_conflicts_auto_resolve_within_range_and_channel_move_validation() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch1 = seed_channel(&ctx, "Strict Channel 1").await;
    let ch2 = seed_channel(&ctx, "Strict Channel 2").await;

    for ch in [&ch1, &ch2] {
        service::upsert_channel_schedule_profile(
            &ctx,
            UpsertChannelScheduleProfileInput {
                channel_id: ch.clone(),
                timezone: "UTC".to_string(),
                allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
                preferred_times: vec!["12:00".to_string()],
                max_per_day: 1,
                max_per_week: 7,
                min_interval_minutes: 120,
                blackout_dates: vec!["2030-07-02".to_string()],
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
    }

    let vids = seed_videos(&ctx, &tmp, 3).await;
    // Approve descriptions ONLY on ch1
    for (vid, _) in &vids {
        approve_description(&ctx, vid, &ch1, "Approved description for ch1").await;
    }

    // Create first publication on 2030-07-01 12:00 UTC -> passes validation!
    let (p1, v1) = service::create_publication(
        &ctx,
        CreatePublicationInput {
            video_id: vids[0].0.clone(),
            channel_id: ch1.clone(),
            title: Some("Track 1".to_string()),
            local_datetime: Some("2030-07-01T12:00".to_string()),
            scheduled_at_utc: None,
            timezone: Some("UTC".to_string()),
            visibility: None,
            publishing_mode: None,
            notes: String::new(),
            allow_duplicate: false,
            force_save_with_warnings: false,
        },
    )
    .await
    .unwrap();
    assert_eq!(v1.overall_status, "pass");
    assert_eq!(p1.status, "ready");

    // Force-save a colliding publication on exact same slot 2030-07-01 12:00 UTC -> blocked conflict
    let (p2, v2) = service::create_publication(
        &ctx,
        CreatePublicationInput {
            video_id: vids[1].0.clone(),
            channel_id: ch1.clone(),
            title: Some("Track 2 Colliding".to_string()),
            local_datetime: Some("2030-07-01T12:00".to_string()),
            scheduled_at_utc: None,
            timezone: Some("UTC".to_string()),
            visibility: None,
            publishing_mode: None,
            notes: String::new(),
            allow_duplicate: false,
            force_save_with_warnings: true,
        },
    )
    .await
    .unwrap();
    assert_eq!(v2.overall_status, "blocked");
    assert_eq!(p2.status, "requires_attention");

    // Auto-Resolve strictly inside [2030-07-01, 2030-07-02] -> 2030-07-01 is full and 2030-07-02 is blackout!
    // MUST NOT silently shift to 2030-07-03!
    let tight_props = conflicts::resolve_conflicts(
        &ctx,
        &[p2.id.clone()],
        "2030-07-01",
        "2030-07-02",
        true,
    )
    .await
    .unwrap();
    assert!(!tight_props[0].resolved);

    // Auto-Resolve inside [2030-07-01, 2030-07-05] -> skips 2030-07-02 blackout and lands on 2030-07-03 12:00!
    let wide_props = conflicts::resolve_conflicts(
        &ctx,
        &[p2.id.clone()],
        "2030-07-01",
        "2030-07-05",
        true,
    )
    .await
    .unwrap();
    assert!(wide_props[0].resolved);
    assert_eq!(
        wide_props[0].new_local.as_deref(),
        Some("2030-07-03T12:00:00")
    );

    // Move p1 to ch2 (which does NOT have an approved description for vids[0]) -> must re-bind and flag blocked!
    let (moved, moved_val) = service::update_or_move_publication(
        &ctx,
        UpdatePublicationInput {
            id: p1.id.clone(),
            channel_id: Some(ch2.clone()),
            title: None,
            local_datetime: None,
            scheduled_at_utc: None,
            timezone: None,
            visibility: None,
            publishing_mode: None,
            notes: None,
            allow_blocked_override: true,
        },
    )
    .await
    .unwrap();
    assert_eq!(moved.channel_id, ch2);
    assert_eq!(moved_val.overall_status, "blocked");
    assert_eq!(moved.status, "requires_attention");
}

#[tokio::test]
async fn phase3_recurring_rules_preserve_manual_edits_and_rule_deletion() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let ch = seed_channel(&ctx, "Recurring Channel").await;
    service::upsert_channel_schedule_profile(
        &ctx,
        UpsertChannelScheduleProfileInput {
            channel_id: ch.clone(),
            timezone: "America/New_York".to_string(),
            allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
            preferred_times: vec!["18:00".to_string()],
            max_per_day: 2,
            max_per_week: 14,
            min_interval_minutes: 60,
            blackout_dates: vec![],
            priority_dates: vec![],
            default_visibility: "public".to_string(),
            default_publishing_mode: "scheduled".to_string(),
            dst_ambiguous_policy: "earlier".to_string(),
            dst_nonexistent_policy: "shift_forward".to_string(),
            require_approved_description: false,
            missing_caption_policy: "warning".to_string(),
            empty_caption_policy: "warning".to_string(),
        },
    )
    .await
    .unwrap();

    let vids = seed_videos(&ctx, &tmp, 8).await;
    let video_ids: Vec<String> = vids.iter().map(|(id, _)| id.clone()).collect();

    let rule = recurrence::create_recurring_rule(
        &ctx,
        CreateRecurringRuleInput {
            name: "MWF 18:00 NY".to_string(),
            channel_id: ch.clone(),
            pattern_type: "custom_weekdays".to_string(),
            weekdays: vec![1, 3, 5],
            times: vec!["18:00".to_string()],
            day_time_map: BTreeMap::new(),
            start_date: "2030-03-01".to_string(), // spans DST spring forward (2030-03-10)!
            end_date: None,
            timezone: "America/New_York".to_string(),
            max_per_day: 1,
            max_per_week: 3,
            min_interval_minutes: 60,
            planning_horizon_days: 30,
            blackout_dates: vec![],
            exception_dates: vec!["2030-03-04".to_string()],
            is_enabled: true,
        },
    )
    .await
    .unwrap();

    let created = recurrence::generate_future_tasks_for_rule(&ctx, &rule.id, &video_ids)
        .await
        .unwrap();
    assert_eq!(created.len(), 8);
    // Exception date 2030-03-04 must be skipped
    assert!(created
        .iter()
        .all(|p| !p.intended_local_datetime.starts_with("2030-03-04")));
    // Verify DST consistency: every generated item kept local wall clock time 18:00!
    assert!(created
        .iter()
        .all(|p| p.intended_local_datetime.ends_with("T18:00:00")));

    // Manually edit the first generated task
    let first_id = created[0].id.clone();
    service::update_or_move_publication(
        &ctx,
        UpdatePublicationInput {
            id: first_id.clone(),
            channel_id: None,
            title: Some("Manually Edited Title".to_string()),
            local_datetime: None,
            scheduled_at_utc: None,
            timezone: None,
            visibility: None,
            publishing_mode: None,
            notes: Some("keep me".to_string()),
            allow_blocked_override: true,
        },
    )
    .await
    .unwrap();

    // Deleting the rule with delete_future_generated_tasks = false MUST preserve ALL confirmed tasks!
    recurrence::delete_recurring_rule(&ctx, &rule.id, false)
        .await
        .unwrap();
    let (remaining, total) =
        service::get_calendar_events(&ctx, Some(&ch), None, None, None, None, None, 50, 0)
            .await
            .unwrap();
    assert_eq!(total, 8);
    let kept = remaining.iter().find(|p| p.id == first_id).unwrap();
    assert_eq!(kept.title, "Manually Edited Title");
    assert!(kept.is_manually_modified);
}

#[tokio::test]
async fn phase3_local_scheduler_due_tick_locking_missing_file_and_restart_recovery() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("appdata");

    let (pub_ok_id, pub_missing_id, pub_stuck_id);
    {
        let paths = AppPaths::resolve(Some(data_dir.clone())).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let ctx = AppContext::new(db, paths, EventBus::new(64));

        let ch = seed_channel(&ctx, "Local Runner Channel").await;
        service::upsert_channel_schedule_profile(
            &ctx,
            UpsertChannelScheduleProfileInput {
                channel_id: ch.clone(),
                timezone: "UTC".to_string(),
                allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
                preferred_times: vec!["10:00".to_string(), "11:00".to_string(), "12:00".to_string()],
                max_per_day: 5,
                max_per_week: 20,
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

        let vids = seed_videos(&ctx, &tmp, 3).await;
        for (vid, _) in &vids {
            approve_description(&ctx, vid, &ch, "Approved text").await;
        }

        let t1 = (Utc::now() + Duration::minutes(30)).format("%Y-%m-%dT%H:%M").to_string();
        let t2 = (Utc::now() + Duration::minutes(45)).format("%Y-%m-%dT%H:%M").to_string();
        let t3 = (Utc::now() + Duration::minutes(60)).format("%Y-%m-%dT%H:%M").to_string();

        let (p1, _) = service::create_publication(
            &ctx,
            CreatePublicationInput {
                video_id: vids[0].0.clone(),
                channel_id: ch.clone(),
                title: Some("Due Valid".to_string()),
                local_datetime: Some(t1),
                scheduled_at_utc: None,
                timezone: Some("UTC".to_string()),
                visibility: None,
                publishing_mode: None,
                notes: String::new(),
                allow_duplicate: false,
                force_save_with_warnings: false,
            },
        )
        .await
        .unwrap();
        let (p2, _) = service::create_publication(
            &ctx,
            CreatePublicationInput {
                video_id: vids[1].0.clone(),
                channel_id: ch.clone(),
                title: Some("Due Missing File".to_string()),
                local_datetime: Some(t2),
                scheduled_at_utc: None,
                timezone: Some("UTC".to_string()),
                visibility: None,
                publishing_mode: None,
                notes: String::new(),
                allow_duplicate: false,
                force_save_with_warnings: false,
            },
        )
        .await
        .unwrap();
        let (p3, _) = service::create_publication(
            &ctx,
            CreatePublicationInput {
                video_id: vids[2].0.clone(),
                channel_id: ch.clone(),
                title: Some("Crash Stuck Executing".to_string()),
                local_datetime: Some(t3),
                scheduled_at_utc: None,
                timezone: Some("UTC".to_string()),
                visibility: None,
                publishing_mode: None,
                notes: String::new(),
                allow_duplicate: false,
                force_save_with_warnings: false,
            },
        )
        .await
        .unwrap();

        pub_ok_id = p1.id.clone();
        pub_missing_id = p2.id.clone();
        pub_stuck_id = p3.id.clone();

        // Delete vids[1] from disk BEFORE due time!
        std::fs::remove_file(&vids[1].1).unwrap();

        // Simulate crash leaving p3 locked in executing state
        sqlx::query(
            "UPDATE scheduled_publications SET status = 'executing', lock_owner = 'crashed-pid', locked_at = ? WHERE id = ?",
        )
        .bind(Utc::now().to_rfc3339())
        .bind(&pub_stuck_id)
        .execute(ctx.db.pool())
        .await
        .unwrap();

        // Run local scheduler tick at now + 50 minutes (covers p1 & p2, not p3)
        let tick = local_service::run_due_tick(&ctx, Some(Utc::now() + Duration::minutes(50)))
            .await
            .unwrap();
        assert_eq!(tick.due_found, 2);
        assert_eq!(tick.moved_to_execution_pending.len(), 1);
        assert_eq!(tick.moved_to_requires_attention.len(), 1);

        let rec1 = repo::get_publication(ctx.db.pool(), &pub_ok_id).await.unwrap().unwrap();
        assert_eq!(rec1.status, "execution_pending", "Must NEVER fake upload completion");
        assert!(rec1.lock_owner.is_none());

        let rec2 = repo::get_publication(ctx.db.pool(), &pub_missing_id).await.unwrap().unwrap();
        assert_eq!(rec2.status, "requires_attention");

        let logs = repo::list_execution_logs(ctx.db.pool(), Some(&pub_ok_id), 10).await.unwrap();
        assert!(!logs.is_empty());

        // Real schedule report summary from SQLite
        let report = service::get_schedule_report_summary(&ctx).await.unwrap();
        assert_eq!(report.total_publications, 3);
        assert_eq!(report.execution_pending_count, 1);
    }

    // Restart app: verify stuck 'executing' row recovers cleanly to 'requires_attention' and lock cleared!
    {
        let paths = AppPaths::resolve(Some(data_dir)).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let rec3 = repo::get_publication(db.pool(), &pub_stuck_id).await.unwrap().unwrap();
        assert_eq!(rec3.status, "requires_attention");
        assert!(rec3.lock_owner.is_none());
    }
}

#[tokio::test]
async fn phase3_scale_1000_scheduled_publications_performance() {
    let tmp = TempDir::new().unwrap();
    let ctx = make_ctx(&tmp).await;

    let mut channels = Vec::new();
    for i in 1..=5 {
        let ch = seed_channel(&ctx, &format!("Scale Channel {i}")).await;
        service::upsert_channel_schedule_profile(
            &ctx,
            UpsertChannelScheduleProfileInput {
                channel_id: ch.clone(),
                timezone: "UTC".to_string(),
                allowed_days: vec![1, 2, 3, 4, 5, 6, 7],
                preferred_times: vec![
                    "08:00".to_string(),
                    "10:00".to_string(),
                    "12:00".to_string(),
                    "14:00".to_string(),
                    "16:00".to_string(),
                    "18:00".to_string(),
                    "20:00".to_string(),
                    "22:00".to_string(),
                ],
                max_per_day: 8,
                max_per_week: 56,
                min_interval_minutes: 60,
                blackout_dates: vec![],
                priority_dates: vec![],
                default_visibility: "public".to_string(),
                default_publishing_mode: "scheduled".to_string(),
                dst_ambiguous_policy: "earlier".to_string(),
                dst_nonexistent_policy: "shift_forward".to_string(),
                require_approved_description: false,
                missing_caption_policy: "warning".to_string(),
                empty_caption_policy: "warning".to_string(),
            },
        )
        .await
        .unwrap();
        channels.push(ch);
    }

    // 200 videos x 5 channels = 1,000 scheduled publications (via 5 round-robin/sequential batches or 1000-slot sequential)
    let vids = seed_videos(&ctx, &tmp, 200).await;
    let video_ids: Vec<String> = vids.iter().map(|(id, _)| id.clone()).collect();

    let started = std::time::Instant::now();
    for (idx, ch) in channels.iter().enumerate() {
        let req = BulkScheduleRequest {
            plan_name: format!("Scale Batch {idx}"),
            video_ids: video_ids.clone(),
            channel_ids: vec![ch.clone()],
            start_date: "2031-01-01".to_string(),
            end_date: "2031-02-15".to_string(),
            start_time: "08:00".to_string(),
            timezone: "UTC".to_string(),
            strategy: "sequential".to_string(),
            allowed_days: None,
            preferred_times: None,
            max_per_day: None,
            max_per_week: None,
            min_interval_minutes: None,
            blackout_dates: vec![],
            priority_dates: vec![],
            channel_overrides: vec![],
            allow_duplicate: false,
            allow_partial: false,
            notes: String::new(),
        };
        let res = planner::confirm_bulk_schedule(&ctx, &req).await.unwrap();
        assert_eq!(res.created.len(), 200);
    }
    let elapsed = started.elapsed();

    let (page, total) =
        service::get_calendar_events(&ctx, None, None, None, None, None, None, 100, 0)
            .await
            .unwrap();
    assert_eq!(total, 1000);
    assert_eq!(page.len(), 100);
    assert!(
        elapsed.as_secs() < 30,
        "1,000 scheduled publications took too long: {elapsed:?}"
    );
}
