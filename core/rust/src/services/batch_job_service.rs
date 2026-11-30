use crate::models::{
    CreateDescriptionJobInput, DescriptionJobDetail, DescriptionJobItemRecord,
    DescriptionJobRecord, UpdateJobItemInput,
};
use crate::repositories::{batch_job_repo, channel_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use std::collections::HashSet;
use uuid::Uuid;

pub async fn create_job(
    ctx: &AppContext,
    input: CreateDescriptionJobInput,
) -> Result<DescriptionJobDetail, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Batch job name cannot be empty".to_string(),
        ));
    }
    if input.video_ids.is_empty() || input.channel_ids.is_empty() {
        return Err(ServiceError::Validation(
            "At least one video and one target channel are required".to_string(),
        ));
    }

    // Deduplicate (video_id, channel_id) pairs and check for active duplicate jobs
    let mut seen_pairs = HashSet::new();
    let mut pairs = Vec::new();
    for vid in &input.video_ids {
        video_repo::find_by_id(ctx.db.pool(), vid)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {vid}")))?;
        for cid in &input.channel_ids {
            channel_repo::get_by_id(ctx.db.pool(), cid)
                .await?
                .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {cid}")))?;
            if seen_pairs.insert((vid.clone(), cid.clone())) {
                if batch_job_repo::has_active_item_for_pair(ctx.db.pool(), vid, cid).await? {
                    return Err(ServiceError::Conflict(format!(
                        "An active batch generation item already exists for video '{vid}' and channel '{cid}'"
                    )));
                }
                pairs.push((vid.clone(), cid.clone()));
            }
        }
    }

    let now = Utc::now().to_rfc3339();
    let job_id = Uuid::new_v4().to_string();
    let concurrency = input.concurrency.clamp(1, 16);
    let max_attempts = input.max_attempts.clamp(1, 10);

    let job = DescriptionJobRecord {
        id: job_id.clone(),
        name: name.to_string(),
        status: "pending".to_string(),
        provider_id: input.provider_id,
        model_name: input.model_name.trim().to_string(),
        template_id: input.template_id,
        prompt_preset_id: input.prompt_preset_id,
        concurrency,
        total_items: pairs.len() as i64,
        completed_items: 0,
        failed_items: 0,
        cancelled_items: 0,
        overwrite_approved: input.overwrite_approved,
        started_at: None,
        completed_at: None,
        created_at: now.clone(),
        updated_at: now.clone(),
    };

    let items: Vec<DescriptionJobItemRecord> = pairs
        .into_iter()
        .map(|(video_id, channel_id)| DescriptionJobItemRecord {
            id: Uuid::new_v4().to_string(),
            job_id: job_id.clone(),
            video_id,
            video_filename: None,
            channel_id,
            channel_name: None,
            status: "pending".to_string(),
            attempt_count: 0,
            max_attempts,
            result_version_id: None,
            error_code: None,
            error_message: None,
            started_at: None,
            completed_at: None,
            created_at: now.clone(),
            updated_at: now.clone(),
        })
        .collect();

    batch_job_repo::insert_job_with_items(ctx.db.pool(), &job, &items).await?;
    let detail = get_job_detail(ctx, &job_id).await?;

    ctx.events.emit(
        "BATCH_JOB_CREATED",
        json!({
            "job_id": detail.job.id,
            "name": detail.job.name,
            "total_items": detail.job.total_items,
            "concurrency": detail.job.concurrency
        }),
    );

    Ok(detail)
}

pub async fn list_jobs(ctx: &AppContext) -> Result<Vec<DescriptionJobRecord>, ServiceError> {
    Ok(batch_job_repo::list_jobs(ctx.db.pool()).await?)
}

pub async fn get_job_detail(
    ctx: &AppContext,
    job_id: &str,
) -> Result<DescriptionJobDetail, ServiceError> {
    let job = batch_job_repo::get_job(ctx.db.pool(), job_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Batch job not found: {job_id}")))?;
    let items = batch_job_repo::list_job_items(ctx.db.pool(), job_id).await?;
    Ok(DescriptionJobDetail { job, items })
}

pub async fn update_job_status(
    ctx: &AppContext,
    job_id: &str,
    target_status: &str,
) -> Result<DescriptionJobRecord, ServiceError> {
    let existing = batch_job_repo::get_job(ctx.db.pool(), job_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Batch job not found: {job_id}")))?;

    let target = target_status.trim().to_ascii_lowercase();
    if !matches!(
        target.as_str(),
        "pending" | "running" | "paused" | "completed" | "cancelled" | "failed" | "interrupted"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid batch job status: '{target_status}'"
        )));
    }

    let now = Utc::now().to_rfc3339();
    if target == "cancelled" {
        batch_job_repo::cancel_pending_items(ctx.db.pool(), job_id, &now).await?;
    }

    let started_at = if target == "running" && existing.started_at.is_none() {
        Some(now.as_str())
    } else {
        None
    };
    let completed_at = if matches!(target.as_str(), "completed" | "cancelled" | "failed") {
        Some(now.as_str())
    } else {
        None
    };

    batch_job_repo::update_job_status(
        ctx.db.pool(),
        job_id,
        &target,
        started_at,
        completed_at,
        &now,
    )
    .await?;
    let refreshed = batch_job_repo::refresh_job_counters(ctx.db.pool(), job_id, &now).await?;

    let event_name = match target.as_str() {
        "completed" => "BATCH_JOB_COMPLETED",
        "interrupted" => "BATCH_JOB_INTERRUPTED",
        _ => "BATCH_JOB_UPDATED",
    };
    ctx.events.emit(
        event_name,
        json!({
            "job_id": refreshed.id,
            "status": refreshed.status,
            "completed_items": refreshed.completed_items,
            "failed_items": refreshed.failed_items,
            "total_items": refreshed.total_items
        }),
    );

    Ok(refreshed)
}

pub async fn update_job_item(
    ctx: &AppContext,
    input: UpdateJobItemInput,
) -> Result<(DescriptionJobRecord, DescriptionJobItemRecord), ServiceError> {
    let existing = batch_job_repo::get_job_item(ctx.db.pool(), &input.item_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Job item not found: {}", input.item_id)))?;

    let st = input.status.trim().to_ascii_lowercase();
    if !matches!(
        st.as_str(),
        "pending" | "running" | "completed" | "failed" | "cancelled" | "interrupted"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid job item status: '{}'",
            input.status
        )));
    }

    let now = Utc::now().to_rfc3339();
    let started_at = if st == "running" {
        Some(now.as_str())
    } else {
        None
    };
    let completed_at = if matches!(st.as_str(), "completed" | "failed" | "cancelled") {
        Some(now.as_str())
    } else {
        None
    };

    batch_job_repo::update_job_item(
        ctx.db.pool(),
        &existing.id,
        &st,
        input.increment_attempt,
        input.result_version_id.as_deref(),
        input.error_code.as_deref(),
        input.error_message.as_deref(),
        started_at,
        completed_at,
        &now,
    )
    .await?;

    let job = batch_job_repo::refresh_job_counters(ctx.db.pool(), &existing.job_id, &now).await?;
    let updated_item = batch_job_repo::get_job_item(ctx.db.pool(), &existing.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Job item missing after update".to_string()))?;

    ctx.events.emit(
        "BATCH_JOB_PROGRESS",
        json!({
            "job_id": job.id,
            "item_id": updated_item.id,
            "video_id": updated_item.video_id,
            "channel_id": updated_item.channel_id,
            "item_status": updated_item.status,
            "completed_items": job.completed_items,
            "failed_items": job.failed_items,
            "cancelled_items": job.cancelled_items,
            "total_items": job.total_items
        }),
    );

    Ok((job, updated_item))
}

pub async fn retry_failed_items(
    ctx: &AppContext,
    job_id: &str,
    include_interrupted: bool,
) -> Result<DescriptionJobDetail, ServiceError> {
    let _existing = batch_job_repo::get_job(ctx.db.pool(), job_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Batch job not found: {job_id}")))?;
    let now = Utc::now().to_rfc3339();
    let reset_count =
        batch_job_repo::reset_items_for_retry(ctx.db.pool(), job_id, include_interrupted, &now)
            .await?;
    if reset_count > 0 {
        batch_job_repo::update_job_status(ctx.db.pool(), job_id, "pending", None, None, &now)
            .await?;
    }
    batch_job_repo::refresh_job_counters(ctx.db.pool(), job_id, &now).await?;
    let detail = get_job_detail(ctx, job_id).await?;
    ctx.events.emit(
        "BATCH_JOB_UPDATED",
        json!({
            "job_id": detail.job.id,
            "status": detail.job.status,
            "reset_items": reset_count
        }),
    );
    Ok(detail)
}

pub async fn recover_interrupted_jobs(ctx: &AppContext) -> Result<u64, ServiceError> {
    let count = ctx
        .db
        .recover_interrupted_jobs_on_startup()
        .await
        .map_err(|e| ServiceError::Validation(e.to_string()))?;
    Ok(count)
}
