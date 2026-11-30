use crate::models::ChannelWithProfile;
use sqlx::SqlitePool;

pub async fn list_all(pool: &SqlitePool) -> Result<Vec<ChannelWithProfile>, sqlx::Error> {
    sqlx::query_as::<_, ChannelWithProfile>(
        "SELECT
            c.id, c.name, c.url, c.is_enabled, c.notes, c.default_template_id,
            c.account_group, c.created_at, c.updated_at,
            bp.id AS profile_id, COALESCE(sap.profile_dir, bp.profile_dir) AS profile_dir,
            bp.status AS profile_status,
            bp.last_checked_at AS profile_last_checked_at
         FROM channels c
         LEFT JOIN browser_profiles bp ON bp.channel_id = c.id
         LEFT JOIN shared_account_profiles sap ON sap.account_group = c.account_group AND c.account_group != ''
         ORDER BY c.created_at ASC",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_by_id(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<ChannelWithProfile>, sqlx::Error> {
    sqlx::query_as::<_, ChannelWithProfile>(
        "SELECT
            c.id, c.name, c.url, c.is_enabled, c.notes, c.default_template_id,
            c.account_group, c.created_at, c.updated_at,
            bp.id AS profile_id, COALESCE(sap.profile_dir, bp.profile_dir) AS profile_dir,
            bp.status AS profile_status,
            bp.last_checked_at AS profile_last_checked_at
         FROM channels c
         LEFT JOIN browser_profiles bp ON bp.channel_id = c.id
         LEFT JOIN shared_account_profiles sap ON sap.account_group = c.account_group AND c.account_group != ''
         WHERE c.id = ?",
    )
    .bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn get_shared_account_profile_dir(
    pool: &SqlitePool,
    account_group: &str,
) -> Result<Option<String>, sqlx::Error> {
    let row: Option<(String,)> = sqlx::query_as(
        "SELECT profile_dir FROM shared_account_profiles WHERE account_group = ?",
    )
    .bind(account_group)
    .fetch_optional(pool)
    .await?;
    Ok(row.map(|r| r.0))
}

pub async fn upsert_shared_account_profile(
    pool: &SqlitePool,
    account_group: &str,
    profile_dir: &str,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO shared_account_profiles (account_group, profile_dir, created_at, updated_at)
         VALUES (?, ?, ?, ?)
         ON CONFLICT(account_group) DO UPDATE SET profile_dir = excluded.profile_dir, updated_at = excluded.updated_at",
    )
    .bind(account_group)
    .bind(profile_dir)
    .bind(now)
    .bind(now)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn profile_dir_in_use(
    pool: &SqlitePool,
    profile_dir: &str,
    exclude_channel_id: Option<&str>,
) -> Result<bool, sqlx::Error> {
    let count_bp: (i64,) = if let Some(cid) = exclude_channel_id {
        sqlx::query_as(
            "SELECT COUNT(*) FROM browser_profiles WHERE profile_dir = ? AND channel_id != ?",
        )
        .bind(profile_dir)
        .bind(cid)
        .fetch_one(pool)
        .await?
    } else {
        sqlx::query_as("SELECT COUNT(*) FROM browser_profiles WHERE profile_dir = ?")
            .bind(profile_dir)
            .fetch_one(pool)
            .await?
    };
    let count_sap: (i64,) = sqlx::query_as(
        "SELECT COUNT(*) FROM shared_account_profiles WHERE profile_dir = ?",
    )
    .bind(profile_dir)
    .fetch_one(pool)
    .await?;
    Ok(count_bp.0 > 0 || count_sap.0 > 0)
}

pub async fn profile_dir_used_outside_group(
    pool: &SqlitePool,
    profile_dir: &str,
    account_group: &str,
) -> Result<bool, sqlx::Error> {
    let count_bp: (i64,) = sqlx::query_as(
        "SELECT COUNT(*) FROM browser_profiles bp
         INNER JOIN channels c ON c.id = bp.channel_id
         WHERE bp.profile_dir = ? AND c.account_group != ?",
    )
    .bind(profile_dir)
    .bind(account_group)
    .fetch_one(pool)
    .await?;
    let count_sap: (i64,) = sqlx::query_as(
        "SELECT COUNT(*) FROM shared_account_profiles WHERE profile_dir = ? AND account_group != ?",
    )
    .bind(profile_dir)
    .bind(account_group)
    .fetch_one(pool)
    .await?;
    Ok(count_bp.0 > 0 || count_sap.0 > 0)
}

#[allow(clippy::too_many_arguments)]
pub async fn insert_channel_with_profile(
    pool: &SqlitePool,
    channel_id: &str,
    name: &str,
    url: &str,
    is_enabled: bool,
    notes: &str,
    default_template_id: Option<&str>,
    account_group: &str,
    profile_id: &str,
    profile_dir: &str,
    profile_status: &str,
    now: &str,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query(
        "INSERT INTO channels (id, name, url, is_enabled, notes, default_template_id, account_group, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(channel_id)
    .bind(name)
    .bind(url)
    .bind(if is_enabled { 1 } else { 0 })
    .bind(notes)
    .bind(default_template_id)
    .bind(account_group)
    .bind(now)
    .bind(now)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO browser_profiles (id, channel_id, profile_dir, status, last_checked_at, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(profile_id)
    .bind(channel_id)
    .bind(profile_dir)
    .bind(profile_status)
    .bind(now)
    .bind(now)
    .bind(now)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
pub async fn update_channel(
    pool: &SqlitePool,
    channel_id: &str,
    name: &str,
    url: &str,
    is_enabled: bool,
    notes: &str,
    default_template_id: Option<&str>,
    account_group: &str,
    profile_dir: &str,
    profile_status: &str,
    now: &str,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query(
        "UPDATE channels
         SET name = ?, url = ?, is_enabled = ?, notes = ?, default_template_id = ?, account_group = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(name)
    .bind(url)
    .bind(if is_enabled { 1 } else { 0 })
    .bind(notes)
    .bind(default_template_id)
    .bind(account_group)
    .bind(now)
    .bind(channel_id)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        "UPDATE browser_profiles
         SET profile_dir = ?, status = ?, last_checked_at = ?, updated_at = ?
         WHERE channel_id = ?",
    )
    .bind(profile_dir)
    .bind(profile_status)
    .bind(now)
    .bind(now)
    .bind(channel_id)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(())
}

pub async fn update_profile_status(
    pool: &SqlitePool,
    channel_id: &str,
    status: &str,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE browser_profiles SET status = ?, last_checked_at = ?, updated_at = ? WHERE channel_id = ?",
    )
    .bind(status)
    .bind(now)
    .bind(now)
    .bind(channel_id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_by_id(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM channels WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn count_all(pool: &SqlitePool) -> Result<i64, sqlx::Error> {
    let (count,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM channels")
        .fetch_one(pool)
        .await?;
    Ok(count)
}
