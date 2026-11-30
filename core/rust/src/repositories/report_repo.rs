use crate::models::ReportRecord;
use sqlx::SqlitePool;

pub async fn insert(pool: &SqlitePool, report: &ReportRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO reports (id, report_type, format, file_path, summary_json, created_at)
         VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(&report.id)
    .bind(&report.report_type)
    .bind(&report.format)
    .bind(&report.file_path)
    .bind(&report.summary_json)
    .bind(&report.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_all(pool: &SqlitePool) -> Result<Vec<ReportRecord>, sqlx::Error> {
    sqlx::query_as::<_, ReportRecord>("SELECT * FROM reports ORDER BY created_at DESC LIMIT 100")
        .fetch_all(pool)
        .await
}
