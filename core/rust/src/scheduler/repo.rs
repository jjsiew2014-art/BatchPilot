use crate::scheduler::models::{
    ChannelScheduleProfile, PublishingPlanRecord, RecurringRuleRecord, ScheduleConflictRecord,
    ScheduleExecutionLogRecord, ScheduleTemplateRecord, ScheduleValidationRecord,
    ScheduledPublicationRecord, ScheduledPublicationView,
};
use sqlx::{Sqlite, SqlitePool, Transaction};

// --- Channel Schedule Profiles ---

pub async fn get_channel_profile(
    pool: &SqlitePool,
    channel_id: &str,
) -> Result<Option<ChannelScheduleProfile>, sqlx::Error> {
    sqlx::query_as::<_, ChannelScheduleProfile>(
        "SELECT * FROM channel_schedule_profiles WHERE channel_id = ?",
    )
    .bind(channel_id)
    .fetch_optional(pool)
    .await
}

pub async fn list_channel_profiles(
    pool: &SqlitePool,
) -> Result<Vec<ChannelScheduleProfile>, sqlx::Error> {
    sqlx::query_as::<_, ChannelScheduleProfile>(
        "SELECT * FROM channel_schedule_profiles ORDER BY updated_at DESC",
    )
    .fetch_all(pool)
    .await
}

pub async fn upsert_channel_profile(
    pool: &SqlitePool,
    p: &ChannelScheduleProfile,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO channel_schedule_profiles (
            id, channel_id, timezone, allowed_days_json, preferred_times_json,
            max_per_day, max_per_week, min_interval_minutes,
            blackout_dates_json, priority_dates_json,
            default_visibility, default_publishing_mode,
            dst_ambiguous_policy, dst_nonexistent_policy,
            require_approved_description, missing_caption_policy, empty_caption_policy,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            timezone = excluded.timezone,
            allowed_days_json = excluded.allowed_days_json,
            preferred_times_json = excluded.preferred_times_json,
            max_per_day = excluded.max_per_day,
            max_per_week = excluded.max_per_week,
            min_interval_minutes = excluded.min_interval_minutes,
            blackout_dates_json = excluded.blackout_dates_json,
            priority_dates_json = excluded.priority_dates_json,
            default_visibility = excluded.default_visibility,
            default_publishing_mode = excluded.default_publishing_mode,
            dst_ambiguous_policy = excluded.dst_ambiguous_policy,
            dst_nonexistent_policy = excluded.dst_nonexistent_policy,
            require_approved_description = excluded.require_approved_description,
            missing_caption_policy = excluded.missing_caption_policy,
            empty_caption_policy = excluded.empty_caption_policy,
            updated_at = excluded.updated_at",
    )
    .bind(&p.id)
    .bind(&p.channel_id)
    .bind(&p.timezone)
    .bind(&p.allowed_days_json)
    .bind(&p.preferred_times_json)
    .bind(p.max_per_day)
    .bind(p.max_per_week)
    .bind(p.min_interval_minutes)
    .bind(&p.blackout_dates_json)
    .bind(&p.priority_dates_json)
    .bind(&p.default_visibility)
    .bind(&p.default_publishing_mode)
    .bind(&p.dst_ambiguous_policy)
    .bind(&p.dst_nonexistent_policy)
    .bind(if p.require_approved_description { 1 } else { 0 })
    .bind(&p.missing_caption_policy)
    .bind(&p.empty_caption_policy)
    .bind(&p.created_at)
    .bind(&p.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

// --- Scheduled Publications ---

const VIEW_SELECT: &str = "
    SELECT
        sp.id, sp.video_id, v.filename AS video_filename, v.file_path AS video_file_path,
        sp.channel_id, c.name AS channel_name,
        sp.plan_id, sp.rule_id, sp.description_id, sp.description_version_id,
        COALESCE(vd.status, 'not_generated') AS description_status,
        sp.title, sp.visibility, sp.publishing_mode,
        sp.scheduled_at_utc, sp.timezone, sp.intended_local_datetime, sp.dst_resolution_note,
        sp.status, sp.validation_status, sp.is_manually_modified,
        (SELECT COUNT(*) FROM schedule_conflicts sc WHERE sc.publication_id = sp.id AND sc.is_resolved = 0) AS conflict_count,
        (SELECT COUNT(*) FROM schedule_conflicts sc WHERE sc.publication_id = sp.id AND sc.is_resolved = 0 AND sc.severity = 'BLOCKED') AS blocked_conflict_count,
        (SELECT ut.id FROM upload_tasks ut WHERE ut.scheduled_publication_id = sp.id ORDER BY ut.created_at DESC LIMIT 1) AS linked_upload_task_id,
        (SELECT ut.upload_stage FROM upload_tasks ut WHERE ut.scheduled_publication_id = sp.id ORDER BY ut.created_at DESC LIMIT 1) AS linked_upload_stage,
        (SELECT ut.youtube_video_url FROM upload_tasks ut WHERE ut.scheduled_publication_id = sp.id ORDER BY ut.created_at DESC LIMIT 1) AS youtube_video_url,
        sp.notes, sp.created_at, sp.updated_at
    FROM scheduled_publications sp
    INNER JOIN videos v ON v.id = sp.video_id
    INNER JOIN channels c ON c.id = sp.channel_id
    LEFT JOIN video_descriptions vd ON vd.video_id = sp.video_id AND vd.channel_id = sp.channel_id
";

pub async fn insert_publication_tx(
    tx: &mut Transaction<'_, Sqlite>,
    rec: &ScheduledPublicationRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO scheduled_publications (
            id, video_id, channel_id, plan_id, rule_id, description_id, description_version_id,
            title, visibility, publishing_mode, scheduled_at_utc, timezone,
            intended_local_datetime, dst_resolution_note, status, validation_status,
            is_manually_modified, allow_duplicate_nonce, lock_owner, locked_at,
            last_validated_at, due_detected_at, notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.video_id)
    .bind(&rec.channel_id)
    .bind(&rec.plan_id)
    .bind(&rec.rule_id)
    .bind(&rec.description_id)
    .bind(&rec.description_version_id)
    .bind(&rec.title)
    .bind(&rec.visibility)
    .bind(&rec.publishing_mode)
    .bind(&rec.scheduled_at_utc)
    .bind(&rec.timezone)
    .bind(&rec.intended_local_datetime)
    .bind(&rec.dst_resolution_note)
    .bind(&rec.status)
    .bind(&rec.validation_status)
    .bind(if rec.is_manually_modified { 1 } else { 0 })
    .bind(&rec.allow_duplicate_nonce)
    .bind(&rec.lock_owner)
    .bind(&rec.locked_at)
    .bind(&rec.last_validated_at)
    .bind(&rec.due_detected_at)
    .bind(&rec.notes)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn update_publication_tx(
    tx: &mut Transaction<'_, Sqlite>,
    rec: &ScheduledPublicationRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE scheduled_publications
         SET channel_id = ?, description_id = ?, description_version_id = ?,
             title = ?, visibility = ?, publishing_mode = ?,
             scheduled_at_utc = ?, timezone = ?, intended_local_datetime = ?, dst_resolution_note = ?,
             status = ?, validation_status = ?, is_manually_modified = ?,
             last_validated_at = ?, due_detected_at = ?, notes = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.channel_id)
    .bind(&rec.description_id)
    .bind(&rec.description_version_id)
    .bind(&rec.title)
    .bind(&rec.visibility)
    .bind(&rec.publishing_mode)
    .bind(&rec.scheduled_at_utc)
    .bind(&rec.timezone)
    .bind(&rec.intended_local_datetime)
    .bind(&rec.dst_resolution_note)
    .bind(&rec.status)
    .bind(&rec.validation_status)
    .bind(if rec.is_manually_modified { 1 } else { 0 })
    .bind(&rec.last_validated_at)
    .bind(&rec.due_detected_at)
    .bind(&rec.notes)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn get_publication(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<ScheduledPublicationRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduledPublicationRecord>(
        "SELECT * FROM scheduled_publications WHERE id = ?",
    )
    .bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn get_publication_view(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<ScheduledPublicationView>, sqlx::Error> {
    let sql = format!("{VIEW_SELECT} WHERE sp.id = ?");
    sqlx::query_as::<_, ScheduledPublicationView>(&sql)
        .bind(id)
        .fetch_optional(pool)
        .await
}

#[allow(clippy::too_many_arguments)]
pub async fn list_publication_views(
    pool: &SqlitePool,
    channel_id: Option<&str>,
    status_filter: Option<&str>,
    description_status_filter: Option<&str>,
    search: Option<&str>,
    start_utc: Option<&str>,
    end_utc: Option<&str>,
    limit: i64,
    offset: i64,
) -> Result<(Vec<ScheduledPublicationView>, i64), sqlx::Error> {
    let ch = channel_id.map(str::trim).filter(|s| !s.is_empty() && *s != "all");
    let st = status_filter.map(str::trim).filter(|s| !s.is_empty() && *s != "all");
    let dst = description_status_filter
        .map(str::trim)
        .filter(|s| !s.is_empty() && *s != "all");
    let pat = search
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(|s| format!("%{}%", s.to_lowercase()));
    let s_utc = start_utc.map(str::trim).filter(|s| !s.is_empty());
    let e_utc = end_utc.map(str::trim).filter(|s| !s.is_empty());

    let where_clause = "
        WHERE (?1 IS NULL OR sp.channel_id = ?1)
          AND (?2 IS NULL OR sp.status = ?2)
          AND (?3 IS NULL OR COALESCE(vd.status, 'not_generated') = ?3)
          AND (?4 IS NULL OR LOWER(sp.title) LIKE ?4 OR LOWER(v.filename) LIKE ?4 OR LOWER(c.name) LIKE ?4)
          AND (?5 IS NULL OR sp.scheduled_at_utc >= ?5)
          AND (?6 IS NULL OR sp.scheduled_at_utc <= ?6)
    ";

    let count_sql = format!(
        "SELECT COUNT(*) FROM scheduled_publications sp
         INNER JOIN videos v ON v.id = sp.video_id
         INNER JOIN channels c ON c.id = sp.channel_id
         LEFT JOIN video_descriptions vd ON vd.video_id = sp.video_id AND vd.channel_id = sp.channel_id
         {where_clause}"
    );
    let (total,): (i64,) = sqlx::query_as(&count_sql)
        .bind(ch)
        .bind(st)
        .bind(dst)
        .bind(&pat)
        .bind(s_utc)
        .bind(e_utc)
        .fetch_one(pool)
        .await?;

    let list_sql = format!(
        "{VIEW_SELECT} {where_clause} ORDER BY sp.scheduled_at_utc ASC LIMIT ?7 OFFSET ?8"
    );
    let rows = sqlx::query_as::<_, ScheduledPublicationView>(&list_sql)
        .bind(ch)
        .bind(st)
        .bind(dst)
        .bind(&pat)
        .bind(s_utc)
        .bind(e_utc)
        .bind(limit.clamp(1, 2000))
        .bind(offset.max(0))
        .fetch_all(pool)
        .await?;

    Ok((rows, total))
}

pub async fn list_active_for_channel(
    pool: &SqlitePool,
    channel_id: &str,
    exclude_publication_id: Option<&str>,
) -> Result<Vec<ScheduledPublicationRecord>, sqlx::Error> {
    if let Some(ex) = exclude_publication_id {
        sqlx::query_as::<_, ScheduledPublicationRecord>(
            "SELECT * FROM scheduled_publications
             WHERE channel_id = ? AND status NOT IN ('cancelled') AND id != ?
             ORDER BY scheduled_at_utc ASC",
        )
        .bind(channel_id)
        .bind(ex)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, ScheduledPublicationRecord>(
            "SELECT * FROM scheduled_publications
             WHERE channel_id = ? AND status NOT IN ('cancelled')
             ORDER BY scheduled_at_utc ASC",
        )
        .bind(channel_id)
        .fetch_all(pool)
        .await
    }
}

pub async fn has_active_duplicate(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
    exclude_publication_id: Option<&str>,
) -> Result<bool, sqlx::Error> {
    let (cnt,): (i64,) = if let Some(ex) = exclude_publication_id {
        sqlx::query_as(
            "SELECT COUNT(*)
             FROM scheduled_publications sp
             INNER JOIN videos v ON v.id = sp.video_id
             WHERE sp.channel_id = ?
               AND sp.allow_duplicate_nonce = ''
               AND sp.status NOT IN ('cancelled', 'execution_failed')
               AND sp.id != ?
               AND (
                   sp.video_id = ?
                   OR (v.sha256 != '' AND v.sha256 = (SELECT sha256 FROM videos WHERE id = ?))
               )",
        )
        .bind(channel_id)
        .bind(ex)
        .bind(video_id)
        .bind(video_id)
        .fetch_one(pool)
        .await?
    } else {
        sqlx::query_as(
            "SELECT COUNT(*)
             FROM scheduled_publications sp
             INNER JOIN videos v ON v.id = sp.video_id
             WHERE sp.channel_id = ?
               AND sp.allow_duplicate_nonce = ''
               AND sp.status NOT IN ('cancelled', 'execution_failed')
               AND (
                   sp.video_id = ?
                   OR (v.sha256 != '' AND v.sha256 = (SELECT sha256 FROM videos WHERE id = ?))
               )",
        )
        .bind(channel_id)
        .bind(video_id)
        .bind(video_id)
        .fetch_one(pool)
        .await?
    };
    Ok(cnt > 0)
}

pub async fn delete_publication(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM scheduled_publications WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

// --- Conflicts, Validation Results, Execution Logs ---

pub async fn replace_conflicts_tx(
    tx: &mut Transaction<'_, Sqlite>,
    publication_id: &str,
    conflicts: &[ScheduleConflictRecord],
) -> Result<(), sqlx::Error> {
    sqlx::query("DELETE FROM schedule_conflicts WHERE publication_id = ?")
        .bind(publication_id)
        .execute(&mut **tx)
        .await?;
    for c in conflicts {
        sqlx::query(
            "INSERT INTO schedule_conflicts (
                id, publication_id, conflict_code, severity, message, suggested_resolution,
                is_resolved, resolved_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        )
        .bind(&c.id)
        .bind(&c.publication_id)
        .bind(&c.conflict_code)
        .bind(&c.severity)
        .bind(&c.message)
        .bind(&c.suggested_resolution)
        .bind(if c.is_resolved { 1 } else { 0 })
        .bind(&c.resolved_at)
        .bind(&c.created_at)
        .execute(&mut **tx)
        .await?;
    }
    Ok(())
}

pub async fn replace_validations_tx(
    tx: &mut Transaction<'_, Sqlite>,
    publication_id: &str,
    checks: &[ScheduleValidationRecord],
) -> Result<(), sqlx::Error> {
    sqlx::query("DELETE FROM schedule_validation_results WHERE publication_id = ?")
        .bind(publication_id)
        .execute(&mut **tx)
        .await?;
    for v in checks {
        sqlx::query(
            "INSERT INTO schedule_validation_results (
                id, publication_id, check_group, validation_code, severity, message,
                video_id, channel_id, suggested_resolution, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        )
        .bind(&v.id)
        .bind(&v.publication_id)
        .bind(&v.check_group)
        .bind(&v.validation_code)
        .bind(&v.severity)
        .bind(&v.message)
        .bind(&v.video_id)
        .bind(&v.channel_id)
        .bind(&v.suggested_resolution)
        .bind(&v.checked_at)
        .execute(&mut **tx)
        .await?;
    }
    Ok(())
}

pub async fn insert_log_tx(
    tx: &mut Transaction<'_, Sqlite>,
    log: &ScheduleExecutionLogRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO schedule_execution_logs (
            id, publication_id, event_type, from_status, to_status, message, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&log.id)
    .bind(&log.publication_id)
    .bind(&log.event_type)
    .bind(&log.from_status)
    .bind(&log.to_status)
    .bind(&log.message)
    .bind(&log.details_json)
    .bind(&log.created_at)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn list_conflicts(
    pool: &SqlitePool,
    publication_id: Option<&str>,
) -> Result<Vec<ScheduleConflictRecord>, sqlx::Error> {
    if let Some(pid) = publication_id {
        sqlx::query_as::<_, ScheduleConflictRecord>(
            "SELECT * FROM schedule_conflicts WHERE publication_id = ? ORDER BY created_at DESC",
        )
        .bind(pid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, ScheduleConflictRecord>(
            "SELECT * FROM schedule_conflicts WHERE is_resolved = 0 ORDER BY created_at DESC LIMIT 500",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn list_validation_results(
    pool: &SqlitePool,
    publication_id: &str,
) -> Result<Vec<ScheduleValidationRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduleValidationRecord>(
        "SELECT * FROM schedule_validation_results WHERE publication_id = ? ORDER BY checked_at DESC",
    )
    .bind(publication_id)
    .fetch_all(pool)
    .await
}

pub async fn list_execution_logs(
    pool: &SqlitePool,
    publication_id: Option<&str>,
    limit: i64,
) -> Result<Vec<ScheduleExecutionLogRecord>, sqlx::Error> {
    if let Some(pid) = publication_id {
        sqlx::query_as::<_, ScheduleExecutionLogRecord>(
            "SELECT * FROM schedule_execution_logs WHERE publication_id = ? ORDER BY created_at DESC LIMIT ?",
        )
        .bind(pid)
        .bind(limit.clamp(1, 500))
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, ScheduleExecutionLogRecord>(
            "SELECT * FROM schedule_execution_logs ORDER BY created_at DESC LIMIT ?",
        )
        .bind(limit.clamp(1, 500))
        .fetch_all(pool)
        .await
    }
}

// --- Plans, Recurring Rules, Templates ---

pub async fn insert_plan_tx(
    tx: &mut Transaction<'_, Sqlite>,
    plan: &PublishingPlanRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO publishing_plans (
            id, name, strategy, start_date, end_date, timezone,
            total_items, created_items, rejected_items, status, notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&plan.id)
    .bind(&plan.name)
    .bind(&plan.strategy)
    .bind(&plan.start_date)
    .bind(&plan.end_date)
    .bind(&plan.timezone)
    .bind(plan.total_items)
    .bind(plan.created_items)
    .bind(plan.rejected_items)
    .bind(&plan.status)
    .bind(&plan.notes)
    .bind(&plan.created_at)
    .bind(&plan.updated_at)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn list_plans(pool: &SqlitePool) -> Result<Vec<PublishingPlanRecord>, sqlx::Error> {
    sqlx::query_as::<_, PublishingPlanRecord>(
        "SELECT * FROM publishing_plans ORDER BY created_at DESC LIMIT 100",
    )
    .fetch_all(pool)
    .await
}

pub async fn list_recurring_rules(
    pool: &SqlitePool,
    channel_id: Option<&str>,
) -> Result<Vec<RecurringRuleRecord>, sqlx::Error> {
    if let Some(cid) = channel_id {
        sqlx::query_as::<_, RecurringRuleRecord>(
            "SELECT r.*, c.name AS channel_name FROM schedule_rules r
             LEFT JOIN channels c ON c.id = r.channel_id
             WHERE r.channel_id = ? ORDER BY r.created_at DESC",
        )
        .bind(cid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, RecurringRuleRecord>(
            "SELECT r.*, c.name AS channel_name FROM schedule_rules r
             LEFT JOIN channels c ON c.id = r.channel_id
             ORDER BY r.created_at DESC",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn get_recurring_rule(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<RecurringRuleRecord>, sqlx::Error> {
    sqlx::query_as::<_, RecurringRuleRecord>(
        "SELECT r.*, c.name AS channel_name FROM schedule_rules r
         LEFT JOIN channels c ON c.id = r.channel_id
         WHERE r.id = ?",
    )
    .bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn list_rule_exceptions(
    pool: &SqlitePool,
    rule_id: &str,
) -> Result<Vec<String>, sqlx::Error> {
    let rows: Vec<(String,)> = sqlx::query_as(
        "SELECT exception_date FROM schedule_rule_exceptions WHERE rule_id = ? ORDER BY exception_date ASC",
    )
    .bind(rule_id)
    .fetch_all(pool)
    .await?;
    Ok(rows.into_iter().map(|r| r.0).collect())
}

pub async fn list_schedule_templates(
    pool: &SqlitePool,
) -> Result<Vec<ScheduleTemplateRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduleTemplateRecord>(
        "SELECT * FROM schedule_templates ORDER BY name ASC",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_schedule_template(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<ScheduleTemplateRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduleTemplateRecord>("SELECT * FROM schedule_templates WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn insert_schedule_template(
    pool: &SqlitePool,
    tpl: &ScheduleTemplateRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO schedule_templates (id, name, description, config_json, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(&tpl.id)
    .bind(&tpl.name)
    .bind(&tpl.description)
    .bind(&tpl.config_json)
    .bind(&tpl.created_at)
    .bind(&tpl.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_schedule_template(
    pool: &SqlitePool,
    tpl: &ScheduleTemplateRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE schedule_templates SET name = ?, description = ?, config_json = ?, updated_at = ? WHERE id = ?",
    )
    .bind(&tpl.name)
    .bind(&tpl.description)
    .bind(&tpl.config_json)
    .bind(&tpl.updated_at)
    .bind(&tpl.id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_schedule_template(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM schedule_templates WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

// --- Atomic Locking & Due Task Query for Local Scheduler Service ---

pub async fn list_due_candidates(
    pool: &SqlitePool,
    now_utc: &str,
    limit: i64,
) -> Result<Vec<ScheduledPublicationRecord>, sqlx::Error> {
    sqlx::query_as::<_, ScheduledPublicationRecord>(
        "SELECT * FROM scheduled_publications
         WHERE status IN ('scheduled', 'ready')
           AND scheduled_at_utc <= ?
           AND lock_owner IS NULL
         ORDER BY scheduled_at_utc ASC
         LIMIT ?",
    )
    .bind(now_utc)
    .bind(limit.clamp(1, 100))
    .fetch_all(pool)
    .await
}

pub async fn try_acquire_lock(
    pool: &SqlitePool,
    publication_id: &str,
    owner: &str,
    now_utc: &str,
) -> Result<bool, sqlx::Error> {
    let res = sqlx::query(
        "UPDATE scheduled_publications
         SET lock_owner = ?, locked_at = ?, updated_at = ?
         WHERE id = ? AND lock_owner IS NULL AND status IN ('scheduled', 'ready')",
    )
    .bind(owner)
    .bind(now_utc)
    .bind(now_utc)
    .bind(publication_id)
    .execute(pool)
    .await?;
    Ok(res.rows_affected() == 1)
}

pub async fn release_lock(
    pool: &SqlitePool,
    publication_id: &str,
    owner: &str,
    now_utc: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE scheduled_publications
         SET lock_owner = NULL, locked_at = NULL, updated_at = ?
         WHERE id = ? AND lock_owner = ?",
    )
    .bind(now_utc)
    .bind(publication_id)
    .bind(owner)
    .execute(pool)
    .await?;
    Ok(())
}
