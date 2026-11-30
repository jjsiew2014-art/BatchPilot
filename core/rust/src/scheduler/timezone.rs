use chrono::{
    DateTime, Datelike, Duration, NaiveDate, NaiveDateTime, NaiveTime, TimeZone, Utc,
};
use chrono_tz::Tz;
use serde::{Deserialize, Serialize};
use std::str::FromStr;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DstAmbiguousPolicy {
    Earlier,
    Later,
    Reject,
}

impl DstAmbiguousPolicy {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "later" => DstAmbiguousPolicy::Later,
            "reject" => DstAmbiguousPolicy::Reject,
            _ => DstAmbiguousPolicy::Earlier,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DstNonexistentPolicy {
    ShiftForward,
    Reject,
}

impl DstNonexistentPolicy {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "reject" => DstNonexistentPolicy::Reject,
            _ => DstNonexistentPolicy::ShiftForward,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ResolvedLocalTime {
    pub utc: DateTime<Utc>,
    pub utc_rfc3339: String,
    pub timezone: String,
    pub intended_local: String,
    pub resolved_local: String,
    pub was_ambiguous: bool,
    pub was_nonexistent: bool,
    pub dst_resolution_note: Option<String>,
}

/// Validates an IANA timezone string (e.g., `Asia/Kuala_Lumpur`, `UTC`, `America/New_York`).
pub fn parse_iana_timezone(tz_name: &str) -> Result<Tz, String> {
    let trimmed = tz_name.trim();
    if trimmed.is_empty() {
        return Err("Timezone cannot be empty; provide an IANA identifier such as 'UTC' or 'Asia/Kuala_Lumpur'".to_string());
    }
    Tz::from_str(trimmed).map_err(|_| {
        format!(
            "Invalid IANA timezone identifier: '{trimmed}'. Use standard IANA names like 'UTC', 'Asia/Kuala_Lumpur', or 'America/New_York'."
        )
    })
}

/// Parses a `HH:MM` or `HH:MM:SS` time string.
pub fn parse_hhmm(raw: &str) -> Result<NaiveTime, String> {
    let trimmed = raw.trim();
    NaiveTime::parse_from_str(trimmed, "%H:%M")
        .or_else(|_| NaiveTime::parse_from_str(trimmed, "%H:%M:%S"))
        .map_err(|_| format!("Invalid time format '{raw}'; expected HH:MM"))
}

/// Parses a `YYYY-MM-DD` date string.
pub fn parse_ymd(raw: &str) -> Result<NaiveDate, String> {
    NaiveDate::parse_from_str(raw.trim(), "%Y-%m-%d")
        .map_err(|_| format!("Invalid date format '{raw}'; expected YYYY-MM-DD"))
}

/// Resolves a local `NaiveDateTime` inside an IANA timezone into UTC with explicit,
/// deterministic handling of DST ambiguous (fall-back) and nonexistent (spring-forward) times.
/// Never silently shifts a user's intended time without recording `dst_resolution_note`.
pub fn resolve_local_to_utc(
    local_dt: NaiveDateTime,
    tz_name: &str,
    ambiguous_policy: DstAmbiguousPolicy,
    nonexistent_policy: DstNonexistentPolicy,
) -> Result<ResolvedLocalTime, String> {
    let tz = parse_iana_timezone(tz_name)?;
    let intended_str = local_dt.format("%Y-%m-%dT%H:%M:%S").to_string();

    match tz.from_local_datetime(&local_dt) {
        chrono::LocalResult::Single(dt) => {
            let utc = dt.with_timezone(&Utc);
            Ok(ResolvedLocalTime {
                utc,
                utc_rfc3339: utc.to_rfc3339(),
                timezone: tz.name().to_string(),
                intended_local: intended_str,
                resolved_local: dt.format("%Y-%m-%dT%H:%M:%S%:z").to_string(),
                was_ambiguous: false,
                was_nonexistent: false,
                dst_resolution_note: None,
            })
        }
        chrono::LocalResult::Ambiguous(earliest, latest) => match ambiguous_policy {
            DstAmbiguousPolicy::Reject => Err(format!(
                "Ambiguous local time '{intended_str}' in '{}' due to DST fall-back transition (could be {} or {})",
                tz.name(),
                earliest.format("%H:%M %:z"),
                latest.format("%H:%M %:z")
            )),
            DstAmbiguousPolicy::Earlier => {
                let utc = earliest.with_timezone(&Utc);
                Ok(ResolvedLocalTime {
                    utc,
                    utc_rfc3339: utc.to_rfc3339(),
                    timezone: tz.name().to_string(),
                    intended_local: intended_str.clone(),
                    resolved_local: earliest.format("%Y-%m-%dT%H:%M:%S%:z").to_string(),
                    was_ambiguous: true,
                    was_nonexistent: false,
                    dst_resolution_note: Some(format!(
                        "DST fall-back ambiguous local time '{intended_str}' in {} resolved to earlier occurrence ({})",
                        tz.name(),
                        earliest.format("%H:%M %:z")
                    )),
                })
            }
            DstAmbiguousPolicy::Later => {
                let utc = latest.with_timezone(&Utc);
                Ok(ResolvedLocalTime {
                    utc,
                    utc_rfc3339: utc.to_rfc3339(),
                    timezone: tz.name().to_string(),
                    intended_local: intended_str.clone(),
                    resolved_local: latest.format("%Y-%m-%dT%H:%M:%S%:z").to_string(),
                    was_ambiguous: true,
                    was_nonexistent: false,
                    dst_resolution_note: Some(format!(
                        "DST fall-back ambiguous local time '{intended_str}' in {} resolved to later occurrence ({})",
                        tz.name(),
                        latest.format("%H:%M %:z")
                    )),
                })
            }
        },
        chrono::LocalResult::None => match nonexistent_policy {
            DstNonexistentPolicy::Reject => Err(format!(
                "Nonexistent local time '{intended_str}' in '{}' due to DST spring-forward gap",
                tz.name()
            )),
            DstNonexistentPolicy::ShiftForward => {
                // Advance minute-by-minute across the DST gap (at most 180 minutes) to find the first valid instant
                let mut probe = local_dt;
                let mut resolved_dt = None;
                for _ in 0..180 {
                    probe += Duration::minutes(1);
                    if let chrono::LocalResult::Single(valid) = tz.from_local_datetime(&probe) {
                        resolved_dt = Some(valid);
                        break;
                    }
                }
                let valid = resolved_dt.ok_or_else(|| {
                    format!(
                        "Could not resolve nonexistent local time '{intended_str}' in '{}'",
                        tz.name()
                    )
                })?;
                let utc = valid.with_timezone(&Utc);
                Ok(ResolvedLocalTime {
                    utc,
                    utc_rfc3339: utc.to_rfc3339(),
                    timezone: tz.name().to_string(),
                    intended_local: intended_str.clone(),
                    resolved_local: valid.format("%Y-%m-%dT%H:%M:%S%:z").to_string(),
                    was_ambiguous: false,
                    was_nonexistent: true,
                    dst_resolution_note: Some(format!(
                        "DST spring-forward nonexistent local time '{intended_str}' in {} shifted forward to {}",
                        tz.name(),
                        valid.format("%Y-%m-%d %H:%M %:z")
                    )),
                })
            }
        },
    }
}

/// Converts a UTC timestamp into `(local_date_ymd, local_iso_week_key, iso_weekday_1_to_7, local_display)`
/// in the given IANA timezone.
pub fn utc_to_local_parts(
    utc: DateTime<Utc>,
    tz_name: &str,
) -> Result<(String, String, u32, String), String> {
    let tz = parse_iana_timezone(tz_name)?;
    let local = utc.with_timezone(&tz);
    let date_key = local.format("%Y-%m-%d").to_string();
    let iso_week = local.iso_week();
    let week_key = format!("{:04}-W{:02}", iso_week.year(), iso_week.week());
    let weekday = local.weekday().number_from_monday(); // 1=Mon..7=Sun
    let display = local.format("%Y-%m-%d %H:%M %Z").to_string();
    Ok((date_key, week_key, weekday, display))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolves_asia_kuala_lumpur_and_utc_accurately() {
        let dt = NaiveDateTime::parse_from_str("2026-12-01T12:00:00", "%Y-%m-%dT%H:%M:%S").unwrap();
        let kl = resolve_local_to_utc(
            dt,
            "Asia/Kuala_Lumpur",
            DstAmbiguousPolicy::Earlier,
            DstNonexistentPolicy::ShiftForward,
        )
        .unwrap();
        assert_eq!(kl.utc.format("%Y-%m-%dT%H:%M:%SZ").to_string(), "2026-12-01T04:00:00Z");
        assert!(!kl.was_ambiguous && !kl.was_nonexistent);

        let u = resolve_local_to_utc(
            dt,
            "UTC",
            DstAmbiguousPolicy::Earlier,
            DstNonexistentPolicy::ShiftForward,
        )
        .unwrap();
        assert_eq!(u.utc.format("%Y-%m-%dT%H:%M:%SZ").to_string(), "2026-12-01T12:00:00Z");
    }

    #[test]
    fn handles_dst_nonexistent_and_ambiguous_local_times_deterministically() {
        // America/New_York spring forward: 2026-03-08 02:30 does not exist!
        let gap = NaiveDateTime::parse_from_str("2026-03-08T02:30:00", "%Y-%m-%dT%H:%M:%S").unwrap();
        let shifted = resolve_local_to_utc(
            gap,
            "America/New_York",
            DstAmbiguousPolicy::Earlier,
            DstNonexistentPolicy::ShiftForward,
        )
        .unwrap();
        assert!(shifted.was_nonexistent);
        assert!(shifted.dst_resolution_note.is_some());
        assert!(shifted.resolved_local.contains("03:00:00-04:00"));

        let rejected_gap = resolve_local_to_utc(
            gap,
            "America/New_York",
            DstAmbiguousPolicy::Earlier,
            DstNonexistentPolicy::Reject,
        );
        assert!(rejected_gap.is_err());

        // America/New_York fall back: 2026-11-01 01:30 occurs twice!
        let amb = NaiveDateTime::parse_from_str("2026-11-01T01:30:00", "%Y-%m-%dT%H:%M:%S").unwrap();
        let earlier = resolve_local_to_utc(
            amb,
            "America/New_York",
            DstAmbiguousPolicy::Earlier,
            DstNonexistentPolicy::ShiftForward,
        )
        .unwrap();
        let later = resolve_local_to_utc(
            amb,
            "America/New_York",
            DstAmbiguousPolicy::Later,
            DstNonexistentPolicy::ShiftForward,
        )
        .unwrap();
        assert!(earlier.was_ambiguous && later.was_ambiguous);
        assert_eq!(later.utc.signed_duration_since(earlier.utc).num_minutes(), 60);
        assert!(earlier.dst_resolution_note.is_some());

        let rejected_amb = resolve_local_to_utc(
            amb,
            "America/New_York",
            DstAmbiguousPolicy::Reject,
            DstNonexistentPolicy::ShiftForward,
        );
        assert!(rejected_amb.is_err());
    }
}
