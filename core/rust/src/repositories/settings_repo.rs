use serde_json::Value;
use sqlx::{Row, SqlitePool};
use std::collections::BTreeMap;

pub async fn get_all(pool: &SqlitePool) -> Result<BTreeMap<String, Value>, sqlx::Error> {
    let rows = sqlx::query("SELECT key, value_json FROM settings ORDER BY key ASC")
        .fetch_all(pool)
        .await?;
    let mut map = BTreeMap::new();
    for row in rows {
        let key: String = row.get(0);
        let raw: String = row.get(1);
        let val = serde_json::from_str(&raw).unwrap_or(Value::String(raw));
        map.insert(key, val);
    }
    Ok(map)
}

pub async fn set(
    pool: &SqlitePool,
    key: &str,
    value_json: &str,
    updated_at: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)
         ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
    )
    .bind(key)
    .bind(value_json)
    .bind(updated_at)
    .execute(pool)
    .await?;
    Ok(())
}
