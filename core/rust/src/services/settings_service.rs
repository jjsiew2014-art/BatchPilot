use crate::repositories::settings_repo;
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::{json, Value};
use std::collections::BTreeMap;

const FORBIDDEN_SECRET_KEY_FRAGMENTS: &[&str] = &[
    "password",
    "passwd",
    "cookie",
    "secret",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "auth_token",
    "private_key",
];

pub async fn get_settings(ctx: &AppContext) -> Result<BTreeMap<String, Value>, ServiceError> {
    Ok(settings_repo::get_all(ctx.db.pool()).await?)
}

/// Persists a non-secret application setting in SQLite.
/// Explicitly rejects authentication secrets, passwords, cookies, or API keys.
pub async fn set_setting(
    ctx: &AppContext,
    key: &str,
    value: Value,
) -> Result<BTreeMap<String, Value>, ServiceError> {
    let trimmed = key.trim();
    if trimmed.is_empty() {
        return Err(ServiceError::Validation(
            "Setting key cannot be empty".to_string(),
        ));
    }

    let lower = trimmed.to_ascii_lowercase();
    if FORBIDDEN_SECRET_KEY_FRAGMENTS
        .iter()
        .any(|frag| lower.contains(frag))
    {
        return Err(ServiceError::SecurityViolation(format!(
            "Refusing to store potential authentication secret '{trimmed}' in SQLite"
        )));
    }

    let serialized = serde_json::to_string(&value)
        .map_err(|e| ServiceError::Validation(format!("Invalid JSON setting value: {e}")))?;
    let now = Utc::now().to_rfc3339();
    settings_repo::set(ctx.db.pool(), trimmed, &serialized, &now).await?;
    get_settings(ctx).await
}

pub async fn backup_database(
    ctx: &AppContext,
    label: Option<&str>,
) -> Result<Value, ServiceError> {
    let path = ctx
        .db
        .create_backup(label)
        .await
        .map_err(|e| ServiceError::Io(std::io::Error::new(std::io::ErrorKind::Other, e.to_string())))?;
    let path_str = path.to_string_lossy().to_string();
    ctx.events.emit(
        "DATABASE_BACKED_UP",
        json!({ "backup_path": path_str }),
    );
    Ok(json!({ "backup_path": path_str }))
}
