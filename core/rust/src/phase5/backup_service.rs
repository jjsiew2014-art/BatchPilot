use crate::database::Database;
use crate::phase5::models::ApplicationBackupRecord;
use crate::phase5::repo as p5_repo;
use crate::services::{AppContext, ServiceError};
use serde_json::{json, Value};
use std::path::Path;

pub async fn check_database_integrity(ctx: &AppContext) -> Result<Value, ServiceError> {
    let (ok, messages) = ctx
        .db
        .check_integrity()
        .await
        .map_err(|e| ServiceError::Validation(e.to_string()))?;
    Ok(json!({
        "integrity_ok": ok,
        "messages": messages,
        "database_file": ctx.paths.database_file
    }))
}

pub async fn list_backups(
    ctx: &AppContext,
    limit: i64,
) -> Result<Vec<ApplicationBackupRecord>, ServiceError> {
    Ok(p5_repo::list_application_backups(ctx.db.pool(), limit).await?)
}

pub async fn verify_and_restore_backup_to_temp(
    _ctx: &AppContext,
    backup_path: &str,
    target_path: &str,
) -> Result<Value, ServiceError> {
    let bp = Path::new(backup_path.trim());
    let tp = Path::new(target_path.trim());
    if tp.as_os_str().is_empty() {
        return Err(ServiceError::Validation(
            "target_path cannot be empty".to_string(),
        ));
    }
    let (ok, schema_version) = Database::restore_backup_to(bp, tp)
        .await
        .map_err(|e| ServiceError::Validation(e.to_string()))?;
    Ok(json!({
        "restored_ok": ok,
        "backup_path": backup_path,
        "restored_path": target_path,
        "schema_version": schema_version
    }))
}
