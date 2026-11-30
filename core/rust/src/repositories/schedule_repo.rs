use crate::models::{ScheduleRecord, SchedulerRuleRecord};
use sqlx::SqlitePool;

pub async fn list_schedules(pool: &SqlitePool) -> Result<Vec<ScheduleRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduleRecord>(
        "SELECT s.id, s.name, s.channel_id, c.name AS channel_name, s.task_id,
                s.scheduled_at, s.timezone, s.status, s.notes, s.created_at, s.updated_at
         FROM schedules s
         LEFT JOIN channels c ON c.id = s.channel_id
         ORDER BY s.scheduled_at ASC",
    )
    .fetch_all(pool)
    .await
}

pub async fn list_upcoming(
    pool: &SqlitePool,
    limit: i64,
) -> Result<Vec<ScheduleRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduleRecord>(
        "SELECT s.id, s.name, s.channel_id, c.name AS channel_name, s.task_id,
                s.scheduled_at, s.timezone, s.status, s.notes, s.created_at, s.updated_at
         FROM schedules s
         LEFT JOIN channels c ON c.id = s.channel_id
         WHERE s.status IN ('active', 'draft')
         ORDER BY s.scheduled_at ASC
         LIMIT ?",
    )
    .bind(limit)
    .fetch_all(pool)
    .await
}

pub async fn get_schedule(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<ScheduleRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduleRecord>(
        "SELECT s.id, s.name, s.channel_id, c.name AS channel_name, s.task_id,
                s.scheduled_at, s.timezone, s.status, s.notes, s.created_at, s.updated_at
         FROM schedules s
         LEFT JOIN channels c ON c.id = s.channel_id
         WHERE s.id = ?",
    )
    .bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn insert_schedule(
    pool: &SqlitePool,
    rec: &ScheduleRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO schedules (id, name, channel_id, task_id, scheduled_at, timezone, status, notes, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.channel_id)
    .bind(&rec.task_id)
    .bind(&rec.scheduled_at)
    .bind(&rec.timezone)
    .bind(&rec.status)
    .bind(&rec.notes)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_schedule(
    pool: &SqlitePool,
    rec: &ScheduleRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE schedules
         SET name = ?, scheduled_at = ?, timezone = ?, status = ?, notes = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.name)
    .bind(&rec.scheduled_at)
    .bind(&rec.timezone)
    .bind(&rec.status)
    .bind(&rec.notes)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_schedule(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM schedules WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn list_rules(
    pool: &SqlitePool,
    channel_id: Option<&str>,
) -> Result<Vec<SchedulerRuleRecord>, sqlx::Error> {
    if let Some(cid) = channel_id {
        sqlx::query_as::<_, SchedulerRuleRecord>(
            "SELECT * FROM scheduler_rules WHERE channel_id = ? ORDER BY created_at DESC",
        )
        .bind(cid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, SchedulerRuleRecord>(
            "SELECT * FROM scheduler_rules ORDER BY created_at DESC",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn insert_rule(
    pool: &SqlitePool,
    rule: &SchedulerRuleRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO scheduler_rules (
            id, channel_id, rule_name, max_per_day, min_interval_minutes,
            window_start_utc, window_end_utc, is_enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rule.id)
    .bind(&rule.channel_id)
    .bind(&rule.rule_name)
    .bind(rule.max_per_day)
    .bind(rule.min_interval_minutes)
    .bind(&rule.window_start_utc)
    .bind(&rule.window_end_utc)
    .bind(if rule.is_enabled { 1 } else { 0 })
    .bind(&rule.created_at)
    .bind(&rule.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_rule(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM scheduler_rules WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}
