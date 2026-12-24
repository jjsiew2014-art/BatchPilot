use crate::quick_upload::models::{
    ChannelPlaylistRecord, QuickUploadDraftRecord, TagTemplateRecord,
};
use sqlx::SqlitePool;

pub async fn list_tag_templates(
    pool: &SqlitePool,
    channel_id: Option<&str>,
) -> Result<Vec<TagTemplateRecord>, sqlx::Error> {
    if let Some(cid) = channel_id.filter(|s| !s.trim().is_empty()) {
        sqlx::query_as::<_, TagTemplateRecord>(
            "SELECT * FROM tag_templates WHERE channel_id IS NULL OR channel_id = ? ORDER BY name ASC",
        )
        .bind(cid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, TagTemplateRecord>("SELECT * FROM tag_templates ORDER BY name ASC")
            .fetch_all(pool)
            .await
    }
}

pub async fn get_tag_template(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<TagTemplateRecord>, sqlx::Error> {
    sqlx::query_as::<_, TagTemplateRecord>("SELECT * FROM tag_templates WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn insert_tag_template(
    pool: &SqlitePool,
    rec: &TagTemplateRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO tag_templates (id, name, channel_id, tags_json, notes, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.channel_id)
    .bind(&rec.tags_json)
    .bind(&rec.notes)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_tag_template(
    pool: &SqlitePool,
    rec: &TagTemplateRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE tag_templates
         SET name = ?, channel_id = ?, tags_json = ?, notes = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.name)
    .bind(&rec.channel_id)
    .bind(&rec.tags_json)
    .bind(&rec.notes)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_tag_template(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM tag_templates WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn list_channel_playlists(
    pool: &SqlitePool,
    channel_id: &str,
) -> Result<Vec<ChannelPlaylistRecord>, sqlx::Error> {
    sqlx::query_as::<_, ChannelPlaylistRecord>(
        "SELECT * FROM channel_playlists WHERE channel_id = ? ORDER BY sort_order ASC, created_at DESC, title ASC",
    )
    .bind(channel_id)
    .fetch_all(pool)
    .await
}

pub async fn shift_channel_playlist_sort_orders(
    pool: &SqlitePool,
    channel_id: &str,
    delta: i64,
) -> Result<(), sqlx::Error> {
    if delta <= 0 {
        return Ok(());
    }
    sqlx::query("UPDATE channel_playlists SET sort_order = sort_order + ? WHERE channel_id = ?")
        .bind(delta)
        .bind(channel_id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn upsert_channel_playlist(
    pool: &SqlitePool,
    rec: &ChannelPlaylistRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO channel_playlists (
            id, channel_id, youtube_playlist_id, title, visibility, source, sort_order, last_synced_at, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id, title) DO UPDATE SET
            youtube_playlist_id = COALESCE(excluded.youtube_playlist_id, channel_playlists.youtube_playlist_id),
            visibility = excluded.visibility,
            source = excluded.source,
            sort_order = excluded.sort_order,
            last_synced_at = excluded.last_synced_at,
            updated_at = excluded.updated_at",
    )
    .bind(&rec.id)
    .bind(&rec.channel_id)
    .bind(&rec.youtube_playlist_id)
    .bind(&rec.title)
    .bind(&rec.visibility)
    .bind(&rec.source)
    .bind(rec.sort_order)
    .bind(&rec.last_synced_at)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_drafts(pool: &SqlitePool) -> Result<Vec<QuickUploadDraftRecord>, sqlx::Error> {
    sqlx::query_as::<_, QuickUploadDraftRecord>(
        "SELECT * FROM quick_upload_drafts
         ORDER BY
             CASE WHEN kind = 'preset' THEN 0 ELSE 1 END,
             is_pinned DESC,
             COALESCE(last_used_at, updated_at) DESC
         LIMIT 200",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_draft(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<QuickUploadDraftRecord>, sqlx::Error> {
    sqlx::query_as::<_, QuickUploadDraftRecord>("SELECT * FROM quick_upload_drafts WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn upsert_draft(
    pool: &SqlitePool,
    rec: &QuickUploadDraftRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO quick_upload_drafts (
            id, name, folder_path, channel_id, config_json, items_json, status,
            kind, category, notes, is_pinned, use_count, last_used_at,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            folder_path = excluded.folder_path,
            channel_id = excluded.channel_id,
            config_json = excluded.config_json,
            items_json = excluded.items_json,
            status = excluded.status,
            kind = excluded.kind,
            category = excluded.category,
            notes = excluded.notes,
            is_pinned = excluded.is_pinned,
            updated_at = excluded.updated_at",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.folder_path)
    .bind(&rec.channel_id)
    .bind(&rec.config_json)
    .bind(&rec.items_json)
    .bind(&rec.status)
    .bind(&rec.kind)
    .bind(&rec.category)
    .bind(&rec.notes)
    .bind(rec.is_pinned)
    .bind(rec.use_count)
    .bind(&rec.last_used_at)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn mark_draft_used(
    pool: &SqlitePool,
    id: &str,
    now: &str,
) -> Result<Option<QuickUploadDraftRecord>, sqlx::Error> {
    sqlx::query(
        "UPDATE quick_upload_drafts
         SET use_count = use_count + 1, last_used_at = ?
         WHERE id = ?",
    )
    .bind(now)
    .bind(id)
    .execute(pool)
    .await?;
    get_draft(pool, id).await
}

pub async fn set_draft_pinned(
    pool: &SqlitePool,
    id: &str,
    is_pinned: bool,
    now: &str,
) -> Result<Option<QuickUploadDraftRecord>, sqlx::Error> {
    sqlx::query(
        "UPDATE quick_upload_drafts
         SET is_pinned = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(is_pinned)
    .bind(now)
    .bind(id)
    .execute(pool)
    .await?;
    get_draft(pool, id).await
}

pub async fn delete_draft(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM quick_upload_drafts WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}
