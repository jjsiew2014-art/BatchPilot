use tempfile::TempDir;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::models::{
    ApproveDescriptionInput, BatchApproveItem, CreateAiProviderInput, CreateChannelInput,
    CreateDescriptionJobInput, CreatePromptPresetInput, CreateTemplateInput,
    DiscoveredModelInput, RestoreVersionInput, SaveDescriptionVersionInput, TemplateExportItem,
    UpdateJobItemInput, UpdatePromptPresetInput, UpdateTemplateInput, UpsertAiModelsInput,
    UpsertWritingProfileInput,
};
use ytbs_core::services::{
    ai_provider_service, batch_job_service, channel_service, description_service,
    description_v2_service, prompt_service, video_service, writing_profile_service, AppContext,
};

async fn setup_ctx(tmp: &TempDir) -> AppContext {
    let paths = AppPaths::resolve(Some(tmp.path().join("appdata"))).unwrap();
    let db = Database::connect_and_migrate(&paths).await.unwrap();
    AppContext::new(db, paths, EventBus::new(128))
}

#[tokio::test]
async fn phase2_templates_versions_duplicate_and_import_export() {
    let tmp = TempDir::new().unwrap();
    let ctx = setup_ctx(&tmp).await;

    let tpl = description_service::create_template(
        &ctx,
        CreateTemplateInput {
            name: "Retro MV".to_string(),
            category: "Retro".to_string(),
            description: "Retro lyrics style".to_string(),
            content: "{{ title }}\n{% if artist %}{{ artist }}{% endif %}".to_string(),
            is_default: false,
            channel_id: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(tpl.current_version, 1);

    let updated = description_service::update_template(
        &ctx,
        UpdateTemplateInput {
            id: tpl.id.clone(),
            name: None,
            category: Some("Classic".to_string()),
            description: None,
            content: Some("{{ title }}\n{{ lyrics }}\n#Retro".to_string()),
            is_default: None,
            channel_id: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(updated.current_version, 2);

    let versions = description_service::list_template_versions(&ctx, &tpl.id)
        .await
        .unwrap();
    assert_eq!(versions.len(), 2);
    assert_eq!(versions[0].version_number, 2);
    assert_eq!(versions[1].version_number, 1);

    let copy = description_service::duplicate_template(&ctx, &tpl.id, Some("Retro MV Copy"))
        .await
        .unwrap();
    assert_eq!(copy.name, "Retro MV Copy");
    assert_eq!(copy.content, updated.content);

    let exported = description_service::export_templates(&ctx).await.unwrap();
    assert!(exported.len() >= 3);

    let imported = description_service::import_templates(
        &ctx,
        vec![TemplateExportItem {
            name: "Retro MV".to_string(), // conflict auto-renamed
            category: "Imported".to_string(),
            description: "from json".to_string(),
            content: "{{ title }}".to_string(),
            is_default: false,
        }],
    )
    .await
    .unwrap();
    assert_eq!(imported.len(), 1);
    assert!(imported[0].name.starts_with("Retro MV (Imported"));
}

#[tokio::test]
async fn phase2_ai_providers_security_models_and_prompts_and_writing_profiles() {
    let tmp = TempDir::new().unwrap();
    let ctx = setup_ctx(&tmp).await;

    // Seeded default Mock AI Provider exists
    let providers = ai_provider_service::list_providers(&ctx).await.unwrap();
    assert!(!providers.is_empty());
    assert_eq!(providers[0].provider_type, "mock");

    // Raw API key in credential_ref must be rejected with SECURITY_VIOLATION
    let sec_err = ai_provider_service::create_provider(
        &ctx,
        CreateAiProviderInput {
            name: "Bad Provider".to_string(),
            provider_type: "openai_compatible".to_string(),
            base_url: "https://api.example.com/v1".to_string(),
            default_model: "gpt-4o-mini".to_string(),
            credential_ref: Some("sk-supersecretkey1234567890".to_string()),
            timeout_seconds: 30.0,
            max_retries: 2,
            default_concurrency: 1,
            custom_headers_json: "{}".to_string(),
            is_enabled: true,
            is_default: false,
        },
    )
    .await;
    assert!(sec_err.is_err());
    assert_eq!(sec_err.unwrap_err().code(), "SECURITY_VIOLATION");

    // Authorization header in custom_headers_json must also be rejected
    let hdr_err = ai_provider_service::create_provider(
        &ctx,
        CreateAiProviderInput {
            name: "Bad Header Provider".to_string(),
            provider_type: "openai_compatible".to_string(),
            base_url: "https://api.example.com/v1".to_string(),
            default_model: "gpt-4o-mini".to_string(),
            credential_ref: None,
            timeout_seconds: 30.0,
            max_retries: 2,
            default_concurrency: 1,
            custom_headers_json: r#"{"Authorization":"Bearer leaked"}"#.to_string(),
            is_enabled: true,
            is_default: false,
        },
    )
    .await;
    assert!(hdr_err.is_err());
    assert_eq!(hdr_err.unwrap_err().code(), "SECURITY_VIOLATION");

    // Valid Ollama provider + model discovery persistence
    let ollama = ai_provider_service::create_provider(
        &ctx,
        CreateAiProviderInput {
            name: "Local Ollama".to_string(),
            provider_type: "ollama".to_string(),
            base_url: "http://localhost:11434".to_string(),
            default_model: "llama3.2".to_string(),
            credential_ref: Some("ytbs:provider:ollama-local".to_string()),
            timeout_seconds: 60.0,
            max_retries: 2,
            default_concurrency: 2,
            custom_headers_json: "{}".to_string(),
            is_enabled: true,
            is_default: false,
        },
    )
    .await
    .unwrap();

    let models = ai_provider_service::upsert_models(
        &ctx,
        UpsertAiModelsInput {
            provider_id: ollama.id.clone(),
            models: vec![
                DiscoveredModelInput {
                    model_id: "llama3.2:latest".to_string(),
                    display_name: "Llama 3.2".to_string(),
                    context_length: Some(8192),
                    metadata_json: "{}".to_string(),
                },
                DiscoveredModelInput {
                    model_id: "qwen2.5:7b".to_string(),
                    display_name: "Qwen 2.5 7B".to_string(),
                    context_length: Some(32768),
                    metadata_json: "{}".to_string(),
                },
            ],
        },
    )
    .await
    .unwrap();
    assert_eq!(models.len(), 2);

    // Prompt Preset CRUD + versioning + duplicate
    let preset = prompt_service::create_preset(
        &ctx,
        CreatePromptPresetInput {
            name: "Nostalgic Malay".to_string(),
            category: "Retro".to_string(),
            system_prompt: "Write nostalgic Malay music descriptions without inventing facts."
                .to_string(),
            user_prompt: "Title: {{ title }}\nLyrics: {{ lyrics }}".to_string(),
            channel_id: None,
            is_default: false,
        },
    )
    .await
    .unwrap();

    let preset_v2 = prompt_service::update_preset(
        &ctx,
        UpdatePromptPresetInput {
            id: preset.id.clone(),
            name: None,
            category: None,
            system_prompt: Some("Updated nostalgic rules.".to_string()),
            user_prompt: None,
            channel_id: None,
            is_default: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(preset_v2.current_version, 2);
    let p_versions = prompt_service::list_preset_versions(&ctx, &preset.id)
        .await
        .unwrap();
    assert_eq!(p_versions.len(), 2);

    // Channel Writing Profile persistence
    let ch = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Retro Malay Channel".to_string(),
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

    let profile = writing_profile_service::upsert_profile(
        &ctx,
        UpsertWritingProfileInput {
            channel_id: ch.id.clone(),
            default_template_id: None,
            default_provider_id: Some(ollama.id.clone()),
            default_model: "qwen2.5:7b".to_string(),
            default_prompt_preset_id: Some(preset.id.clone()),
            writing_style: "Nostalgic".to_string(),
            language_preference: "Malay".to_string(),
            hashtag_rules: "#RetroMalay #LaguLama".to_string(),
            fixed_intro: "Selamat datang ke saluran Retro!".to_string(),
            copyright_notice: "User provided notice".to_string(),
            custom_instructions: "Keep warm tone".to_string(),
        },
    )
    .await
    .unwrap();
    assert_eq!(profile.writing_style, "Nostalgic");
    assert_eq!(profile.language_preference, "Malay");
}

#[tokio::test]
async fn phase2_per_channel_versions_approval_overwrite_guard_and_restore() {
    let tmp = TempDir::new().unwrap();
    let ctx = setup_ctx(&tmp).await;

    let ch1 = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Channel A".to_string(),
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
    let ch2 = channel_service::create_channel(
        &ctx,
        CreateChannelInput {
            name: "Channel B".to_string(),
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

    let media = tmp.path().join("track01.mp4");
    std::fs::write(&media, b"MP4_DATA_TRACK_01").unwrap();
    let imp = video_service::import_video_files(&ctx, vec![media], "test", false, false)
        .await
        .unwrap();
    let vid = &imp.imported[0];

    // Save v1 AI draft for Channel A (must NOT be auto-approved)
    let (desc_a1, ver_a1) = description_v2_service::save_version(
        &ctx,
        SaveDescriptionVersionInput {
            video_id: vid.id.clone(),
            channel_id: ch1.id.clone(),
            content: "Channel A AI Draft v1".to_string(),
            source_type: "AI_GENERATED".to_string(),
            provider_id: None,
            provider_name: Some("mock".to_string()),
            model_name: Some("mock-v1".to_string()),
            prompt_preset_id: None,
            template_id: None,
            prompt_resolved: None,
            duration_ms: Some(12),
            prompt_tokens: Some(40),
            completion_tokens: Some(20),
            total_tokens: Some(60),
            finish_reason: Some("stop".to_string()),
            title_input: Some("Track 01".to_string()),
            artist_input: None,
            album_input: None,
            year_input: None,
            custom_text: None,
            confirm_overwrite_approved: false,
        },
    )
    .await
    .unwrap();
    assert_eq!(desc_a1.status, "draft");
    assert_eq!(ver_a1.version_number, 1);
    assert!(!ver_a1.is_approved);

    // Distinct draft for Channel B on the exact same video
    let (desc_b1, _) = description_v2_service::save_version(
        &ctx,
        SaveDescriptionVersionInput {
            video_id: vid.id.clone(),
            channel_id: ch2.id.clone(),
            content: "Channel B Distinct Chinese Draft".to_string(),
            source_type: "AI_GENERATED".to_string(),
            provider_id: None,
            provider_name: Some("mock".to_string()),
            model_name: Some("mock-v1".to_string()),
            prompt_preset_id: None,
            template_id: None,
            prompt_resolved: None,
            duration_ms: Some(10),
            prompt_tokens: None,
            completion_tokens: None,
            total_tokens: None,
            finish_reason: None,
            title_input: None,
            artist_input: None,
            album_input: None,
            year_input: None,
            custom_text: None,
            confirm_overwrite_approved: false,
        },
    )
    .await
    .unwrap();
    assert_eq!(desc_b1.current_content.as_deref(), Some("Channel B Distinct Chinese Draft"));

    // Approve Channel A v1
    let approved_a = description_v2_service::approve_description(
        &ctx,
        ApproveDescriptionInput {
            video_id: vid.id.clone(),
            channel_id: ch1.id.clone(),
            version_id: None,
        },
    )
    .await
    .unwrap();
    assert_eq!(approved_a.status, "approved");

    // Attempting to regenerate over Approved WITHOUT confirm_overwrite_approved must fail!
    let overwrite_err = description_v2_service::save_version(
        &ctx,
        SaveDescriptionVersionInput {
            video_id: vid.id.clone(),
            channel_id: ch1.id.clone(),
            content: "Silent Overwrite Attempt".to_string(),
            source_type: "AI_GENERATED".to_string(),
            provider_id: None,
            provider_name: Some("mock".to_string()),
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
            confirm_overwrite_approved: false,
        },
    )
    .await;
    assert!(overwrite_err.is_err());
    assert_eq!(overwrite_err.unwrap_err().code(), "CONFLICT");

    // Manual edit creates v2 with status=edited
    let (edited_a, ver_a2) = description_v2_service::save_version(
        &ctx,
        SaveDescriptionVersionInput {
            video_id: vid.id.clone(),
            channel_id: ch1.id.clone(),
            content: "Channel A Manual Edit v2".to_string(),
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
    assert_eq!(edited_a.status, "edited");
    assert_eq!(ver_a2.version_number, 2);

    // Restoring v1 creates v3 with source_type=RESTORED_VERSION without deleting v1 or v2!
    let (_restored_view, ver_a3) = description_v2_service::restore_version(
        &ctx,
        RestoreVersionInput {
            video_id: vid.id.clone(),
            channel_id: ch1.id.clone(),
            version_id: ver_a1.id.clone(),
        },
    )
    .await
    .unwrap();
    assert_eq!(ver_a3.version_number, 3);
    assert_eq!(ver_a3.source_type, "RESTORED_VERSION");
    assert_eq!(ver_a3.content, "Channel A AI Draft v1");

    let all_versions = description_v2_service::list_versions(&ctx, &vid.id, &ch1.id)
        .await
        .unwrap();
    assert_eq!(all_versions.len(), 3);

    // Batch approve requires confirmed=true
    assert!(description_v2_service::batch_approve(
        &ctx,
        vec![BatchApproveItem {
            video_id: vid.id.clone(),
            channel_id: ch2.id.clone()
        }],
        false
    )
    .await
    .is_err());

    let approved_batch = description_v2_service::batch_approve(
        &ctx,
        vec![BatchApproveItem {
            video_id: vid.id.clone(),
            channel_id: ch2.id.clone(),
        }],
        true,
    )
    .await
    .unwrap();
    assert_eq!(approved_batch.len(), 1);
    assert_eq!(approved_batch[0].status, "approved");
}

#[tokio::test]
async fn phase2_batch_job_duplicate_guard_and_startup_interrupted_recovery() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("appdata");

    let job_id: String;
    {
        let paths = AppPaths::resolve(Some(data_dir.clone())).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let ctx = AppContext::new(db, paths, EventBus::new(64));

        let ch = channel_service::create_channel(
            &ctx,
            CreateChannelInput {
                name: "Recovery Ch".to_string(),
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

        let media = tmp.path().join("recover.mp4");
        std::fs::write(&media, b"MP4_RECOVER_TEST").unwrap();
        let imp = video_service::import_video_files(&ctx, vec![media], "test", false, false)
            .await
            .unwrap();
        let vid_id = imp.imported[0].id.clone();

        let detail = batch_job_service::create_job(
            &ctx,
            CreateDescriptionJobInput {
                name: "Interrupted Batch".to_string(),
                video_ids: vec![vid_id.clone()],
                channel_ids: vec![ch.id.clone()],
                provider_id: None,
                model_name: "mock-deterministic-v1".to_string(),
                template_id: None,
                prompt_preset_id: None,
                concurrency: 1,
                max_attempts: 3,
                overwrite_approved: false,
            },
        )
        .await
        .unwrap();
        job_id = detail.job.id.clone();

        // Duplicate active job for same (video, channel) must be rejected
        let dup = batch_job_service::create_job(
            &ctx,
            CreateDescriptionJobInput {
                name: "Duplicate Active".to_string(),
                video_ids: vec![vid_id],
                channel_ids: vec![ch.id],
                provider_id: None,
                model_name: "mock-deterministic-v1".to_string(),
                template_id: None,
                prompt_preset_id: None,
                concurrency: 1,
                max_attempts: 3,
                overwrite_approved: false,
            },
        )
        .await;
        assert!(dup.is_err());
        assert_eq!(dup.unwrap_err().code(), "CONFLICT");

        // Simulate app closing mid-run while job & item are `running`
        batch_job_service::update_job_status(&ctx, &job_id, "running")
            .await
            .unwrap();
        batch_job_service::update_job_item(
            &ctx,
            UpdateJobItemInput {
                item_id: detail.items[0].id.clone(),
                status: "running".to_string(),
                result_version_id: None,
                error_code: None,
                error_message: None,
                increment_attempt: true,
            },
        )
        .await
        .unwrap();
    }

    // Restart Rust Core DB: interrupted jobs & items MUST be automatically recovered to `interrupted`
    {
        let paths = AppPaths::resolve(Some(data_dir)).unwrap();
        let db = Database::connect_and_migrate(&paths).await.unwrap();
        let ctx = AppContext::new(db, paths, EventBus::new(64));

        let detail = batch_job_service::get_job_detail(&ctx, &job_id).await.unwrap();
        assert_eq!(detail.job.status, "interrupted");
        assert_eq!(detail.items[0].status, "interrupted");

        // User can explicitly reset interrupted items back to pending for resume
        let resumed = batch_job_service::retry_failed_items(&ctx, &job_id, true)
            .await
            .unwrap();
        assert_eq!(resumed.job.status, "pending");
        assert_eq!(resumed.items[0].status, "pending");
    }
}
