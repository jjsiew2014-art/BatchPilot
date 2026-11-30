use crate::models::{BrowserProfileStatus, ChannelWithProfile, CreateChannelInput, UpdateChannelInput};
use crate::repositories::channel_repo;
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use std::path::{Path, PathBuf};
use uuid::Uuid;

/// Evaluates the honest local filesystem status of a channel's browser profile directory.
/// Never claims a YouTube account is authenticated in Phase 1.
pub fn inspect_profile_dir_status(profile_dir: Option<&str>) -> BrowserProfileStatus {
    let Some(raw) = profile_dir else {
        return BrowserProfileStatus::NotConfigured;
    };
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return BrowserProfileStatus::NotConfigured;
    }
    let path = Path::new(trimmed);
    if !path.exists() {
        return BrowserProfileStatus::ProfileMissing;
    }
    if !path.is_dir() {
        return BrowserProfileStatus::RequiresUserAttention;
    }
    // Directory exists: if it already contains browser profile files, login state is still unknown
    // until real verification exists in a later phase; if empty, mark ProfileAvailable.
    let has_entries = std::fs::read_dir(path)
        .map(|mut rd| rd.next().is_some())
        .unwrap_or(false);
    if has_entries {
        BrowserProfileStatus::LoginUnknown
    } else {
        BrowserProfileStatus::ProfileAvailable
    }
}

async fn resolve_effective_profile_status(
    pool: &sqlx::SqlitePool,
    channel_id: &str,
    profile_dir: Option<&str>,
) -> BrowserProfileStatus {
    let disk = inspect_profile_dir_status(profile_dir);
    match disk {
        BrowserProfileStatus::NotConfigured
        | BrowserProfileStatus::ProfileMissing
        | BrowserProfileStatus::RequiresUserAttention => disk,
        BrowserProfileStatus::ProfileAvailable | BrowserProfileStatus::LoginUnknown => {
            let auth: Option<(String,)> =
                sqlx::query_as("SELECT auth_status FROM browser_profiles WHERE channel_id = ?")
                    .bind(channel_id)
                    .fetch_optional(pool)
                    .await
                    .unwrap_or(None);
            match auth.as_ref().map(|a| a.0.as_str()) {
                Some("authenticated") => BrowserProfileStatus::ProfileAvailable,
                Some("session_expired" | "channel_mismatch" | "requires_user_attention") => {
                    BrowserProfileStatus::RequiresUserAttention
                }
                _ => disk,
            }
        }
    }
}

pub async fn list_channels(ctx: &AppContext) -> Result<Vec<ChannelWithProfile>, ServiceError> {
    let mut channels = channel_repo::list_all(ctx.db.pool()).await?;
    let now = Utc::now().to_rfc3339();
    for ch in &mut channels {
        let computed =
            resolve_effective_profile_status(ctx.db.pool(), &ch.id, ch.profile_dir.as_deref())
                .await;
        let computed_str = computed.as_str().to_string();
        if ch.profile_status.as_deref() != Some(&computed_str) {
            let _ = channel_repo::update_profile_status(ctx.db.pool(), &ch.id, &computed_str, &now)
                .await;
            ch.profile_status = Some(computed_str);
            ch.profile_last_checked_at = Some(now.clone());
        }
    }
    Ok(channels)
}

pub async fn get_channel(ctx: &AppContext, id: &str) -> Result<ChannelWithProfile, ServiceError> {
    channel_repo::get_by_id(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {id}")))
}

pub async fn create_channel(
    ctx: &AppContext,
    input: CreateChannelInput,
) -> Result<ChannelWithProfile, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation("Channel name cannot be empty".to_string()));
    }

    let channel_id = Uuid::new_v4().to_string();
    let profile_id = Uuid::new_v4().to_string();
    let now = Utc::now().to_rfc3339();
    let account_group = input.account_group.trim().to_string();

    let short = &channel_id[..8];
    let isolated_fallback_dir = ctx
        .paths
        .default_channel_profile_dir(&format!("channel_{short}"));

    let (bp_profile_dir, effective_profile_dir) = if account_group.is_empty() {
        let profile_path: PathBuf = match input.profile_dir.as_deref().map(str::trim) {
            Some(custom) if !custom.is_empty() => PathBuf::from(custom),
            _ => isolated_fallback_dir,
        };
        let dir_str = profile_path.to_string_lossy().to_string();
        if channel_repo::profile_dir_in_use(ctx.db.pool(), &dir_str, None).await? {
            return Err(ServiceError::Conflict(format!(
                "Browser profile directory is already assigned to another channel: {dir_str}"
            )));
        }
        (dir_str.clone(), dir_str)
    } else {
        let shared_dir = match input
            .profile_dir
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            Some(custom) => custom.to_string(),
            None => match channel_repo::get_shared_account_profile_dir(
                ctx.db.pool(),
                &account_group,
            )
            .await?
            {
                Some(existing_shared) => existing_shared,
                None => {
                    let slug: String = account_group
                        .chars()
                        .map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' { c } else { '_' })
                        .collect();
                    let slug = slug.trim_matches('_');
                    let dir_name = if slug.is_empty() {
                        format!("account_{short}")
                    } else {
                        format!("account_{slug}")
                    };
                    ctx.paths
                        .default_channel_profile_dir(&dir_name)
                        .to_string_lossy()
                        .to_string()
                }
            },
        };
        if channel_repo::profile_dir_used_outside_group(
            ctx.db.pool(),
            &shared_dir,
            &account_group,
        )
        .await?
        {
            return Err(ServiceError::Conflict(format!(
                "Browser profile directory is already used by another account or isolated channel: {shared_dir}"
            )));
        }
        channel_repo::upsert_shared_account_profile(
            ctx.db.pool(),
            &account_group,
            &shared_dir,
            &now,
        )
        .await?;
        let bp_dir_str = isolated_fallback_dir.to_string_lossy().to_string();
        (bp_dir_str, shared_dir)
    };

    std::fs::create_dir_all(&effective_profile_dir)?;
    let status = inspect_profile_dir_status(Some(&effective_profile_dir));

    channel_repo::insert_channel_with_profile(
        ctx.db.pool(),
        &channel_id,
        name,
        input.url.trim(),
        input.is_enabled,
        input.notes.trim(),
        input.default_template_id.as_deref(),
        &account_group,
        &profile_id,
        &bp_profile_dir,
        status.as_str(),
        &now,
    )
    .await?;

    let created = get_channel(ctx, &channel_id).await?;
    ctx.events.emit(
        "CHANNEL_ADDED",
        json!({ "channel_id": created.id, "name": created.name, "account_group": created.account_group }),
    );
    Ok(created)
}

pub async fn update_channel(
    ctx: &AppContext,
    input: UpdateChannelInput,
) -> Result<ChannelWithProfile, ServiceError> {
    let existing = get_channel(ctx, &input.id).await?;
    let name = input
        .name
        .as_deref()
        .map(str::trim)
        .unwrap_or(&existing.name);
    if name.is_empty() {
        return Err(ServiceError::Validation("Channel name cannot be empty".to_string()));
    }

    let url = input.url.as_deref().map(str::trim).unwrap_or(&existing.url);
    let is_enabled = input.is_enabled.unwrap_or(existing.is_enabled);
    let notes = input
        .notes
        .as_deref()
        .map(str::trim)
        .unwrap_or(&existing.notes);
    let default_template_id = input
        .default_template_id
        .as_deref()
        .or(existing.default_template_id.as_deref());
    let account_group = input
        .account_group
        .as_deref()
        .map(str::trim)
        .unwrap_or(&existing.account_group)
        .to_string();

    let now = Utc::now().to_rfc3339();
    let stored_bp_dir: Option<(String,)> =
        sqlx::query_as("SELECT profile_dir FROM browser_profiles WHERE channel_id = ?")
            .bind(&existing.id)
            .fetch_optional(ctx.db.pool())
            .await?;
    let fallback_bp_dir = stored_bp_dir.map(|r| r.0).unwrap_or_else(|| {
        ctx.paths
            .default_channel_profile_dir(&format!("channel_{}", &existing.id[..8]))
            .to_string_lossy()
            .to_string()
    });

    let (bp_profile_dir, effective_profile_dir) = if account_group.is_empty() {
        let requested_dir = input
            .profile_dir
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(ToString::to_string)
            .unwrap_or_else(|| fallback_bp_dir.clone());
        if channel_repo::profile_dir_in_use(ctx.db.pool(), &requested_dir, Some(&existing.id)).await? {
            return Err(ServiceError::Conflict(format!(
                "Browser profile directory is already assigned to another channel: {requested_dir}"
            )));
        }
        (requested_dir.clone(), requested_dir)
    } else {
        let shared_dir = match input
            .profile_dir
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            Some(custom) => custom.to_string(),
            None => match channel_repo::get_shared_account_profile_dir(
                ctx.db.pool(),
                &account_group,
            )
            .await?
            {
                Some(existing_shared) => existing_shared,
                None => {
                    let slug: String = account_group
                        .chars()
                        .map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' { c } else { '_' })
                        .collect();
                    let slug = slug.trim_matches('_');
                    let dir_name = if slug.is_empty() {
                        format!("account_{}", &existing.id[..8])
                    } else {
                        format!("account_{slug}")
                    };
                    ctx.paths
                        .default_channel_profile_dir(&dir_name)
                        .to_string_lossy()
                        .to_string()
                }
            },
        };
        if channel_repo::profile_dir_used_outside_group(
            ctx.db.pool(),
            &shared_dir,
            &account_group,
        )
        .await?
        {
            return Err(ServiceError::Conflict(format!(
                "Browser profile directory is already used by another account or isolated channel: {shared_dir}"
            )));
        }
        channel_repo::upsert_shared_account_profile(
            ctx.db.pool(),
            &account_group,
            &shared_dir,
            &now,
        )
        .await?;
        (fallback_bp_dir, shared_dir)
    };

    std::fs::create_dir_all(&effective_profile_dir)?;
    let status = inspect_profile_dir_status(Some(&effective_profile_dir));

    channel_repo::update_channel(
        ctx.db.pool(),
        &existing.id,
        name,
        url,
        is_enabled,
        notes,
        default_template_id,
        &account_group,
        &bp_profile_dir,
        status.as_str(),
        &now,
    )
    .await?;

    let updated = get_channel(ctx, &existing.id).await?;
    ctx.events.emit(
        "CHANNEL_UPDATED",
        json!({ "channel_id": updated.id, "name": updated.name, "account_group": updated.account_group }),
    );
    Ok(updated)
}

pub async fn delete_channel(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let existing = get_channel(ctx, id).await?;
    let affected = channel_repo::delete_by_id(ctx.db.pool(), id).await?;
    if affected > 0 {
        ctx.events.emit(
            "CHANNEL_REMOVED",
            json!({ "channel_id": existing.id, "name": existing.name }),
        );
        Ok(true)
    } else {
        Ok(false)
    }
}

pub async fn refresh_profile_status(
    ctx: &AppContext,
    channel_id: &str,
) -> Result<ChannelWithProfile, ServiceError> {
    let ch = get_channel(ctx, channel_id).await?;
    let status =
        resolve_effective_profile_status(ctx.db.pool(), channel_id, ch.profile_dir.as_deref()).await;
    let now = Utc::now().to_rfc3339();
    channel_repo::update_profile_status(ctx.db.pool(), channel_id, status.as_str(), &now).await?;
    get_channel(ctx, channel_id).await
}

/// Clears all files inside a channel's local browser profile directory while keeping the
/// directory itself ready for fresh browser initialization. Requires explicit `confirmed = true`.
pub async fn clear_channel_profile(
    ctx: &AppContext,
    channel_id: &str,
    confirmed: bool,
) -> Result<ChannelWithProfile, ServiceError> {
    if !confirmed {
        return Err(ServiceError::Validation(
            "Clearing a browser profile requires explicit confirmation (confirmed=true)".to_string(),
        ));
    }

    let ch = get_channel(ctx, channel_id).await?;
    let Some(dir_str) = ch.profile_dir.as_deref() else {
        return Err(ServiceError::Validation(
            "Channel has no browser profile directory configured".to_string(),
        ));
    };

    let path = Path::new(dir_str);
    if path.exists() && path.is_dir() {
        for entry in std::fs::read_dir(path)? {
            let entry = entry?;
            let p = entry.path();
            if p.is_dir() {
                std::fs::remove_dir_all(&p)?;
            } else {
                std::fs::remove_file(&p)?;
            }
        }
    } else {
        std::fs::create_dir_all(path)?;
    }

    let now = Utc::now().to_rfc3339();
    if ch.account_group.trim().is_empty() {
        channel_repo::update_profile_status(
            ctx.db.pool(),
            channel_id,
            BrowserProfileStatus::ProfileAvailable.as_str(),
            &now,
        )
        .await?;
        let _ = sqlx::query(
            "UPDATE browser_profiles
             SET auth_status = 'profile_available',
                 verified_channel_id = NULL,
                 verified_channel_name = NULL,
                 verified_channel_handle = NULL,
                 verified_at = NULL,
                 auth_message = 'Browser profile cleared; manual sign-in required.',
                 storage_bytes = 0,
                 updated_at = ?
             WHERE channel_id = ?",
        )
        .bind(&now)
        .bind(channel_id)
        .execute(ctx.db.pool())
        .await;
    } else {
        let _ = sqlx::query(
            "UPDATE browser_profiles
             SET status = 'profile_available',
                 auth_status = 'profile_available',
                 verified_channel_id = NULL,
                 verified_channel_name = NULL,
                 verified_channel_handle = NULL,
                 verified_at = NULL,
                 auth_message = 'Shared account browser profile cleared; manual sign-in required.',
                 storage_bytes = 0,
                 last_checked_at = ?,
                 updated_at = ?
             WHERE channel_id IN (SELECT id FROM channels WHERE account_group = ?)",
        )
        .bind(&now)
        .bind(&now)
        .bind(ch.account_group.trim())
        .execute(ctx.db.pool())
        .await;
    }

    tracing::info!(channel_id = %channel_id, "Cleared local browser profile directory");
    get_channel(ctx, channel_id).await
}
