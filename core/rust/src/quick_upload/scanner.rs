use crate::file_scanner::{
    canonical_path_string, extract_video_metadata_optional, is_supported_video_file,
    normalize_stem, parse_caption_file, VideoMetadata,
};
use crate::hashing::compute_sha256_streaming;
use crate::quick_upload::models::{
    CheckChannelDuplicateItemResult, CheckChannelDuplicatesInput, QuickScanSummary,
    QuickScanVideoItem,
};
use crate::repositories::video_repo;
use crate::services::{AppContext, ServiceError};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};
use tokio::sync::Semaphore;
use walkdir::WalkDir;

const MAX_SCAN_CACHE_ENTRIES: usize = 2048;
const QUICK_FINGERPRINT_CHUNK_BYTES: usize = 64 * 1024;

#[derive(Debug, Clone, Default)]
struct CachedVideoScanInfo {
    sha256: Option<String>,
    duration_seconds: Option<f64>,
    width: Option<i64>,
    height: Option<i64>,
}

type ScanCacheKey = (String, u64, i128);

fn scan_cache() -> &'static Mutex<HashMap<ScanCacheKey, CachedVideoScanInfo>> {
    static CACHE: OnceLock<Mutex<HashMap<ScanCacheKey, CachedVideoScanInfo>>> = OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(HashMap::new()))
}

fn system_time_to_nanos(t: Option<SystemTime>) -> i128 {
    match t {
        Some(st) => match st.duration_since(UNIX_EPOCH) {
            Ok(d) => d.as_nanos() as i128,
            Err(e) => -(e.duration().as_nanos() as i128),
        },
        None => 0,
    }
}

fn task_io_err(msg: String) -> ServiceError {
    ServiceError::Io(std::io::Error::new(std::io::ErrorKind::Other, msg))
}

fn fast_path_string(path: &Path) -> String {
    let s = path.to_string_lossy();
    s.strip_prefix(r"\\?\").unwrap_or(&s).to_string()
}

/// Computes a lightweight 128 KiB (first 64 KiB + last 64 KiB + size) fingerprint
/// to eliminate false size-only collisions within a folder before ever reading multi-GB files.
fn compute_quick_fingerprint(path: &Path, file_size: u64) -> Option<String> {
    let mut file = File::open(path).ok()?;
    let mut hasher = Sha256::new();
    hasher.update(file_size.to_le_bytes());

    let mut buf = vec![0u8; QUICK_FINGERPRINT_CHUNK_BYTES];
    let head_len = (file_size as usize).min(QUICK_FINGERPRINT_CHUNK_BYTES);
    file.read_exact(&mut buf[..head_len]).ok()?;
    hasher.update(&buf[..head_len]);

    if file_size > QUICK_FINGERPRINT_CHUNK_BYTES as u64 {
        let tail_start = file_size - QUICK_FINGERPRINT_CHUNK_BYTES as u64;
        file.seek(SeekFrom::Start(tail_start)).ok()?;
        file.read_exact(&mut buf).ok()?;
        hasher.update(&buf);
    }

    Some(hex::encode(hasher.finalize()))
}

const TEMP_EXTENSIONS: &[&str] = &[
    "part",
    "tmp",
    "crdownload",
    "download",
    "partial",
    "swp",
    "bak",
];

const IGNORED_FILENAMES: &[&str] = &[".ds_store", "thumbs.db", "desktop.ini"];

const KNOWN_SRT_LANG_CODES: &[&str] = &[
    "en", "en-us", "en-gb", "es", "fr", "de", "pt", "pt-br", "ja", "ko", "zh", "zh-cn", "zh-tw",
    "ms", "id", "hi", "ar", "ru", "it", "nl", "pl", "tr", "vi", "th",
];

fn is_temp_or_ignored(path: &Path) -> bool {
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
    let lower = name.to_ascii_lowercase();
    if IGNORED_FILENAMES.contains(&lower.as_str())
        || name.starts_with("~$")
        || name.starts_with("._")
        || name.starts_with('.')
    {
        return true;
    }
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    TEMP_EXTENSIONS.contains(&ext.as_str())
}

fn is_thumbnail_file(path: &Path) -> bool {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    matches!(ext.as_str(), "jpg" | "jpeg" | "png" | "webp")
}

fn is_srt_file(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| e.eq_ignore_ascii_case("srt"))
        .unwrap_or(false)
}

fn is_txt_file(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| e.eq_ignore_ascii_case("txt"))
        .unwrap_or(false)
}

/// Extract optional SRT stem key and advisory language suffix (e.g. `Song_A.en.srt` -> key `song_a`, hint `Some("en")`).
fn parse_srt_stem_and_hint(path: &Path) -> (String, Option<String>) {
    let full_stem = normalize_stem(path);
    let key = full_stem.to_lowercase();
    if let Some((base, suffix)) = full_stem.rsplit_once('.') {
        let suf_low = suffix.trim().to_ascii_lowercase();
        if KNOWN_SRT_LANG_CODES.contains(&suf_low.as_str()) && !base.trim().is_empty() {
            return (base.trim().to_lowercase(), Some(suf_low));
        }
    }
    (key, None)
}

fn parse_srt_timestamp_ms(raw: &str) -> Result<u64, String> {
    let token = raw.split_whitespace().next().unwrap_or("").trim();
    let (hms, ms_str) = token
        .split_once(',')
        .or_else(|| token.split_once('.'))
        .ok_or_else(|| format!("Invalid SRT timestamp '{token}'"))?;
    if ms_str.len() != 3 || !ms_str.bytes().all(|b| b.is_ascii_digit()) {
        return Err(format!("Invalid SRT milliseconds in '{token}'"));
    }
    let parts: Vec<&str> = hms.split(':').collect();
    if parts.len() != 3 {
        return Err(format!("Invalid SRT HH:MM:SS timestamp '{token}'"));
    }
    let hh: u64 = parts[0]
        .parse()
        .map_err(|_| format!("Invalid SRT hour in '{token}'"))?;
    let mm: u64 = parts[1]
        .parse()
        .map_err(|_| format!("Invalid SRT minute in '{token}'"))?;
    let ss: u64 = parts[2]
        .parse()
        .map_err(|_| format!("Invalid SRT second in '{token}'"))?;
    let ms: u64 = ms_str
        .parse()
        .map_err(|_| format!("Invalid SRT millisecond in '{token}'"))?;
    if mm >= 60 || ss >= 60 {
        return Err(format!(
            "SRT cue timing '{token}' has out-of-range minutes or seconds"
        ));
    }
    Ok(((hh * 3600) + (mm * 60) + ss) * 1000 + ms)
}

fn parse_srt_timing_line(line: &str) -> Result<bool, String> {
    if !line.contains("-->") {
        return Ok(false);
    }
    let Some((lhs, rhs)) = line.split_once("-->") else {
        return Err("Malformed SRT cue timing line".to_string());
    };
    let start_ms = parse_srt_timestamp_ms(lhs.trim())?;
    let end_ms = parse_srt_timestamp_ms(rhs.trim())?;
    if end_ms <= start_ms {
        return Err("SRT cue end time must be strictly after start time".to_string());
    }
    Ok(true)
}

/// Inspect `.srt` file cleanly without modifying it: verifies valid UTF-8/BOM text and strict `-->` cue timings.
pub fn inspect_srt_file(path: &Path) -> (bool, usize, String, Option<String>) {
    let raw = match std::fs::read(path) {
        Ok(b) => b,
        Err(e) => return (false, 0, String::new(), Some(format!("Cannot read SRT: {e}"))),
    };
    if raw.is_empty() {
        return (false, 0, String::new(), Some("SRT file is empty".to_string()));
    }
    let decoded = if raw.starts_with(&[0xEF, 0xBB, 0xBF]) {
        String::from_utf8_lossy(&raw[3..]).into_owned()
    } else if raw.starts_with(&[0xFF, 0xFE]) && raw.len() >= 4 {
        let u16s: Vec<u16> = raw[2..]
            .chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]]))
            .collect();
        String::from_utf16_lossy(&u16s)
    } else {
        match std::str::from_utf8(&raw) {
            Ok(s) => s.to_string(),
            Err(_) => raw.iter().map(|&b| b as char).collect(),
        }
    };

    let normalized = decoded.replace("\r\n", "\n");
    let mut cue_count = 0usize;
    for line in normalized.lines() {
        match parse_srt_timing_line(line.trim()) {
            Ok(true) => cue_count += 1,
            Ok(false) => {}
            Err(err) => return (false, 0, String::new(), Some(err)),
        }
    }
    if cue_count == 0 {
        return (
            false,
            0,
            String::new(),
            Some("No valid SRT timestamp cues ('-->') detected".to_string()),
        );
    }

    let preview: String = normalized
        .lines()
        .take(12)
        .collect::<Vec<_>>()
        .join("\n");
    (true, cue_count, preview, None)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum HashNeed {
    Skip,
    QuickFingerprintFirst,
    FullHash,
}

struct WalkedFolderData {
    canon_dir: PathBuf,
    canon_dir_str: String,
    video_entries: Vec<(PathBuf, u64, Option<SystemTime>)>,
    thumb_map: HashMap<String, Vec<PathBuf>>,
    txt_map: HashMap<String, Vec<PathBuf>>,
    srt_map: HashMap<String, Vec<(PathBuf, Option<String>)>>,
    local_thumb_map: HashMap<(PathBuf, String), Vec<PathBuf>>,
    local_txt_map: HashMap<(PathBuf, String), Vec<PathBuf>>,
    local_srt_map: HashMap<(PathBuf, String), Vec<(PathBuf, Option<String>)>>,
    unsupported_files: Vec<String>,
    ignored_temp_files: Vec<String>,
    total_files: usize,
}

struct InspectedVideoWork {
    idx: usize,
    canon: String,
    filename: String,
    norm_stem: String,
    ext: String,
    file_size: i64,
    mtime_ns: i128,
    is_stable: bool,
    stability_note: String,
    warnings: Vec<String>,
    errors: Vec<String>,
    duration_seconds: Option<f64>,
    width: Option<i64>,
    height: Option<i64>,
    is_short: bool,
    sha256: String,
    quick_fingerprint: Option<String>,
    thumb_candidates: Vec<String>,
    thumbnail_ambiguous: bool,
    matched_thumbnail: Option<String>,
    txt_candidates: Vec<String>,
    txt_ambiguous: bool,
    matched_txt: Option<String>,
    txt_preview: String,
    txt_full: String,
    txt_chars: usize,
    txt_matched_ok: bool,
    srt_candidates: Vec<String>,
    srt_ambiguous: bool,
    matched_srt: Option<String>,
    srt_valid: bool,
    srt_cue_count: usize,
    srt_preview: String,
    srt_language_hint: Option<String>,
    srt_error: Option<String>,
}

pub async fn scan_quick_upload_folder(
    ctx: &AppContext,
    folder_path: &str,
    recursive: bool,
    stability_ms: u64,
) -> Result<QuickScanSummary, ServiceError> {
    scan_quick_upload_folder_for_channel(ctx, folder_path, recursive, stability_ms, None).await
}

pub async fn scan_quick_upload_folder_for_channel(
    ctx: &AppContext,
    folder_path: &str,
    recursive: bool,
    stability_ms: u64,
    channel_id: Option<&str>,
) -> Result<QuickScanSummary, ServiceError> {
    let raw_dir = PathBuf::from(folder_path.trim());
    if !raw_dir.is_dir() {
        return Err(ServiceError::Validation(format!(
            "Selected folder does not exist or is not a directory: {}",
            raw_dir.display()
        )));
    }

    // 1. Canonicalize root ONCE and run WalkDir off the Tokio async executor.
    //    Using entry.file_type() and entry.metadata() avoids redundant Windows stat/canonicalize syscalls.
    let walked = tokio::task::spawn_blocking(move || -> WalkedFolderData {
        let canon_dir_str = canonical_path_string(&raw_dir);
        let canon_dir = PathBuf::from(&canon_dir_str);

        let mut video_entries: Vec<(PathBuf, u64, Option<SystemTime>)> = Vec::new();
        let mut thumb_map: HashMap<String, Vec<PathBuf>> = HashMap::new();
        let mut txt_map: HashMap<String, Vec<PathBuf>> = HashMap::new();
        let mut srt_map: HashMap<String, Vec<(PathBuf, Option<String>)>> = HashMap::new();
        let mut local_thumb_map: HashMap<(PathBuf, String), Vec<PathBuf>> = HashMap::new();
        let mut local_txt_map: HashMap<(PathBuf, String), Vec<PathBuf>> = HashMap::new();
        let mut local_srt_map: HashMap<(PathBuf, String), Vec<(PathBuf, Option<String>)>> =
            HashMap::new();
        let mut unsupported_files: Vec<String> = Vec::new();
        let mut ignored_temp_files: Vec<String> = Vec::new();
        let mut total_files = 0usize;

        let walker = if recursive {
            WalkDir::new(&canon_dir).follow_links(false)
        } else {
            WalkDir::new(&canon_dir).max_depth(1).follow_links(false)
        };

        for entry in walker.into_iter().filter_map(Result::ok) {
            if !entry.file_type().is_file() {
                continue;
            }
            let p = entry.path().to_path_buf();
            total_files += 1;
            if is_temp_or_ignored(&p) {
                ignored_temp_files.push(fast_path_string(&p));
                continue;
            }

            let parent = p.parent().unwrap_or(&canon_dir).to_path_buf();
            let key = normalize_stem(&p).to_lowercase();
            if is_supported_video_file(&p) {
                let meta = entry.metadata().ok();
                let (len, mtime) = match meta {
                    Some(m) => (m.len(), m.modified().ok()),
                    None => (0, None),
                };
                video_entries.push((p, len, mtime));
            } else if is_thumbnail_file(&p) {
                local_thumb_map
                    .entry((parent, key.clone()))
                    .or_default()
                    .push(p.clone());
                thumb_map.entry(key).or_default().push(p);
            } else if is_txt_file(&p) {
                local_txt_map
                    .entry((parent, key.clone()))
                    .or_default()
                    .push(p.clone());
                txt_map.entry(key).or_default().push(p);
            } else if is_srt_file(&p) {
                let (base_key, hint) = parse_srt_stem_and_hint(&p);
                local_srt_map
                    .entry((parent.clone(), base_key.clone()))
                    .or_default()
                    .push((p.clone(), hint.clone()));
                srt_map
                    .entry(base_key.clone())
                    .or_default()
                    .push((p.clone(), hint.clone()));
                if key != base_key {
                    local_srt_map
                        .entry((parent, key.clone()))
                        .or_default()
                        .push((p.clone(), hint.clone()));
                    srt_map.entry(key).or_default().push((p, hint));
                }
            } else {
                unsupported_files.push(
                    p.file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or("")
                        .to_string(),
                );
            }
        }

        video_entries.sort_by(|a, b| a.0.cmp(&b.0));

        WalkedFolderData {
            canon_dir,
            canon_dir_str,
            video_entries,
            thumb_map,
            txt_map,
            srt_map,
            local_thumb_map,
            local_txt_map,
            local_srt_map,
            unsupported_files,
            ignored_temp_files,
            total_files,
        }
    })
    .await
    .map_err(|e| task_io_err(format!("Folder walk task failed: {e}")))?;

    let video_count = walked.video_entries.len();

    // 2. Single folder-level stability wait so actively copying files are detected cleanly
    let bounded_wait = stability_ms.clamp(50, 3000);
    if video_count > 0 {
        tokio::time::sleep(std::time::Duration::from_millis(bounded_wait)).await;
    }

    // 3. Single batched DB query for potential library duplicates by exact file_size.
    //    Videos whose file_size is unique in the folder AND absent from the DB can NEVER be duplicates,
    //    eliminating multi-GB SHA-256 disk reads completely!
    let mut folder_size_counts: HashMap<u64, usize> = HashMap::with_capacity(video_count);
    let mut unique_sizes_i64: Vec<i64> = Vec::with_capacity(video_count);
    let mut stem_counts: BTreeMap<(PathBuf, String), usize> = BTreeMap::new();

    for (vp, init_len, _) in &walked.video_entries {
        if *init_len > 0 {
            let entry = folder_size_counts.entry(*init_len).or_insert(0);
            if *entry == 0 {
                unique_sizes_i64.push(*init_len as i64);
            }
            *entry += 1;
        }
        let parent = vp.parent().unwrap_or(&walked.canon_dir).to_path_buf();
        let k = normalize_stem(vp).to_lowercase();
        *stem_counts.entry((parent, k)).or_insert(0) += 1;
    }

    let db_candidates =
        video_repo::find_duplicate_candidates_by_sizes(ctx.db.pool(), &unique_sizes_i64).await?;
    let mut db_by_size: HashSet<u64> = HashSet::with_capacity(db_candidates.len());
    let mut db_by_sha256: HashMap<String, String> = HashMap::with_capacity(db_candidates.len());
    let mut db_meta_by_path_size: HashMap<(String, u64), VideoMetadata> = HashMap::new();

    for cand in db_candidates {
        if cand.file_size > 0 {
            db_by_size.insert(cand.file_size as u64);
        }
        db_by_sha256
            .entry(cand.sha256.clone())
            .or_insert_with(|| cand.id.clone());
        if cand.duration_seconds.is_some() || cand.width.is_some() || cand.height.is_some() {
            db_meta_by_path_size.insert(
                (cand.file_path, cand.file_size.max(0) as u64),
                VideoMetadata {
                    duration_seconds: cand.duration_seconds,
                    width: cand.width,
                    height: cand.height,
                    format_name: None,
                },
            );
        }
    }

    // 4. Bounded low-resource concurrency for per-video inspection (metadata, TXT, SRT, lazy hash).
    //    Capped at 1..=3 workers so low-end CPUs and HDDs stay responsive without thrashing.
    let logical_cpus = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(2);
    let max_workers = (logical_cpus / 2).clamp(1, 3);
    let sem = Arc::new(Semaphore::new(max_workers));

    let walked_arc = Arc::new(walked);
    let stem_counts_arc = Arc::new(stem_counts);
    let db_meta_arc = Arc::new(db_meta_by_path_size);

    let mut handles = Vec::with_capacity(video_count);
    for idx in 0..video_count {
        let (vp, init_len, init_mod) = walked_arc.video_entries[idx].clone();
        let hash_need = if init_len == 0 {
            HashNeed::Skip
        } else if db_by_size.contains(&init_len) {
            HashNeed::FullHash
        } else if folder_size_counts.get(&init_len).copied().unwrap_or(0) > 1 {
            if init_len <= (QUICK_FINGERPRINT_CHUNK_BYTES as u64) * 4 {
                HashNeed::FullHash
            } else {
                HashNeed::QuickFingerprintFirst
            }
        } else {
            HashNeed::Skip
        };

        let sem_clone = Arc::clone(&sem);
        let walked_ref = Arc::clone(&walked_arc);
        let stem_counts_ref = Arc::clone(&stem_counts_arc);
        let db_meta_ref = Arc::clone(&db_meta_arc);

        handles.push(tokio::spawn(async move {
            let _permit = sem_clone
                .acquire_owned()
                .await
                .map_err(|e| task_io_err(format!("Scanner semaphore closed: {e}")))?;

            tokio::task::spawn_blocking(move || {
                let canon = fast_path_string(&vp);
                let filename = vp
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or("")
                    .to_string();
                let norm_stem = normalize_stem(&vp);
                let key = norm_stem.to_lowercase();
                let ext = vp
                    .extension()
                    .and_then(|e| e.to_str())
                    .unwrap_or("")
                    .to_ascii_lowercase();

                let mut warnings: Vec<String> = Vec::new();
                let mut errors: Vec<String> = Vec::new();

                // Confirm stability and readable file handle
                let post_meta = std::fs::metadata(&vp).ok();
                let (file_size, mtime_ns, is_stable, stability_note) = match post_meta {
                    Some(m) => {
                        let post_mod = m.modified().ok();
                        let changed = m.len() != init_len || post_mod != init_mod;
                        let ns = system_time_to_nanos(post_mod);
                        if changed {
                            errors.push(
                                "Video file appears to still be copying or changing on disk."
                                    .to_string(),
                            );
                            (m.len() as i64, ns, false, "Unstable (copying)".to_string())
                        } else if m.len() == 0 {
                            errors.push("Video file is 0 bytes (empty).".to_string());
                            (0, ns, true, "Empty file".to_string())
                        } else if File::open(&vp).is_err() {
                            errors.push(
                                "Video file cannot be opened for reading (locked or permission denied)."
                                    .to_string(),
                            );
                            (m.len() as i64, ns, false, "Read-locked".to_string())
                        } else {
                            (m.len() as i64, ns, true, "Stable".to_string())
                        }
                    }
                    None => {
                        errors.push("Video file disappeared during scan.".to_string());
                        (0, 0, false, "Missing".to_string())
                    }
                };

                let mut sha256 = String::new();
                let mut quick_fingerprint: Option<String> = None;
                let mut duration_seconds: Option<f64> = None;
                let mut width: Option<i64> = None;
                let mut height: Option<i64> = None;
                let mut is_short = false;

                if is_stable && file_size > 0 && errors.is_empty() {
                    let cache_key = (canon.clone(), file_size as u64, mtime_ns);
                    let cached = scan_cache()
                        .lock()
                        .ok()
                        .and_then(|c| c.get(&cache_key).cloned());

                    // Resolve video metadata (in-memory cache -> DB cache -> fast MP4/MOV parser -> ffprobe)
                    if let Some(ref c) = cached {
                        duration_seconds = c.duration_seconds;
                        width = c.width;
                        height = c.height;
                    } else if let Some(db_m) = db_meta_ref.get(&(canon.clone(), file_size as u64)) {
                        duration_seconds = db_m.duration_seconds;
                        width = db_m.width;
                        height = db_m.height;
                    } else {
                        let meta = extract_video_metadata_optional(&vp);
                        duration_seconds = meta.duration_seconds;
                        width = meta.width;
                        height = meta.height;
                    }

                    if let (Some(w), Some(h), Some(dur)) = (width, height, duration_seconds) {
                        if w > 0 && h > 0 && dur > 0.0 && h >= w && dur <= 180.5 {
                            is_short = true;
                        }
                    }

                    // Lazy hashing: only compute SHA-256 when a duplicate is actually possible!
                    let mut cached_sha = cached.as_ref().and_then(|c| c.sha256.clone());
                    match hash_need {
                        HashNeed::Skip => {
                            if let Some(ref s) = cached_sha {
                                sha256 = s.clone();
                            }
                        }
                        HashNeed::QuickFingerprintFirst => {
                            if let Some(ref s) = cached_sha {
                                sha256 = s.clone();
                            } else {
                                quick_fingerprint =
                                    compute_quick_fingerprint(&vp, file_size as u64);
                            }
                        }
                        HashNeed::FullHash => {
                            if let Some(ref s) = cached_sha {
                                sha256 = s.clone();
                            } else {
                                match compute_sha256_streaming(&vp) {
                                    Ok(h) => {
                                        sha256 = h.sha256;
                                        cached_sha = Some(sha256.clone());
                                    }
                                    Err(e) => {
                                        errors.push(format!(
                                            "Failed computing streaming SHA-256: {e}"
                                        ));
                                    }
                                }
                            }
                        }
                    }

                    // Update bounded in-memory cache
                    if let Ok(mut cache) = scan_cache().lock() {
                        if cache.len() >= MAX_SCAN_CACHE_ENTRIES {
                            cache.clear();
                        }
                        cache.insert(
                            cache_key,
                            CachedVideoScanInfo {
                                sha256: cached_sha,
                                duration_seconds,
                                width,
                                height,
                            },
                        );
                    }
                }

                let parent = vp.parent().unwrap_or(&walked_ref.canon_dir).to_path_buf();
                if stem_counts_ref
                    .get(&(parent.clone(), key.clone()))
                    .copied()
                    .unwrap_or(0)
                    > 1
                {
                    warnings.push(format!(
                        "Multiple video files share basename '{}' in this folder.",
                        norm_stem
                    ));
                }

                // Thumbnails
                let mut thumb_candidates: Vec<String> = walked_ref
                    .local_thumb_map
                    .get(&(parent.clone(), key.clone()))
                    .or_else(|| walked_ref.thumb_map.get(&key))
                    .map(|v| v.iter().map(|p| fast_path_string(p)).collect())
                    .unwrap_or_default();
                thumb_candidates.sort();
                let thumbnail_ambiguous = thumb_candidates.len() > 1;
                let matched_thumbnail = if thumb_candidates.len() == 1 {
                    Some(thumb_candidates[0].clone())
                } else {
                    if thumbnail_ambiguous {
                        warnings.push(format!(
                            "Multiple matching thumbnails found ({}); select one explicitly.",
                            thumb_candidates.len()
                        ));
                    }
                    None
                };

                // TXT Descriptions
                let mut txt_candidates: Vec<String> = walked_ref
                    .local_txt_map
                    .get(&(parent.clone(), key.clone()))
                    .or_else(|| walked_ref.txt_map.get(&key))
                    .map(|v| v.iter().map(|p| fast_path_string(p)).collect())
                    .unwrap_or_default();
                txt_candidates.sort();
                let txt_ambiguous = txt_candidates.len() > 1;
                let mut txt_preview = String::new();
                let mut txt_full = String::new();
                let mut txt_chars = 0usize;
                let mut txt_matched_ok = false;
                let matched_txt = if txt_candidates.len() == 1 {
                    let parsed = parse_caption_file(Path::new(&txt_candidates[0]));
                    if !parsed.is_invalid && !parsed.is_empty {
                        txt_matched_ok = true;
                        txt_chars = parsed.full_content.chars().count();
                        txt_full = parsed.full_content;
                        txt_preview = parsed.content_preview;
                    } else {
                        let st_label = if parsed.is_empty { "empty" } else { "invalid" };
                        warnings.push(format!(
                            "Matched TXT file status is '{}': {}",
                            st_label,
                            parsed.error_message.unwrap_or_default()
                        ));
                    }
                    Some(txt_candidates[0].clone())
                } else {
                    if txt_ambiguous {
                        warnings.push(format!(
                            "Multiple TXT description files found ({}); select one explicitly.",
                            txt_candidates.len()
                        ));
                    }
                    None
                };

                // SRT Subtitles
                let raw_srt_list: &[(PathBuf, Option<String>)] = walked_ref
                    .local_srt_map
                    .get(&(parent, key.clone()))
                    .or_else(|| walked_ref.srt_map.get(&key))
                    .map(|v| v.as_slice())
                    .unwrap_or(&[]);
                let mut seen_srt = HashSet::new();
                let mut srt_cands: Vec<(String, Option<String>)> = Vec::new();
                for (sp, hint) in raw_srt_list {
                    let cs = fast_path_string(sp);
                    if seen_srt.insert(cs.clone()) {
                        srt_cands.push((cs, hint.clone()));
                    }
                }
                srt_cands.sort_by(|a, b| a.0.cmp(&b.0));
                let srt_candidates: Vec<String> = srt_cands.iter().map(|(c, _)| c.clone()).collect();
                let srt_ambiguous = srt_candidates.len() > 1;
                let mut srt_valid = false;
                let mut srt_cue_count = 0usize;
                let mut srt_preview = String::new();
                let mut srt_language_hint: Option<String> = None;
                let mut srt_error: Option<String> = None;
                let matched_srt = if srt_cands.len() == 1 {
                    let (ref s_path, ref hint) = srt_cands[0];
                    let (ok, cues, prev, err) = inspect_srt_file(Path::new(s_path));
                    srt_valid = ok;
                    srt_cue_count = cues;
                    srt_preview = prev;
                    srt_language_hint = hint.clone();
                    srt_error = err.clone();
                    if !ok {
                        if let Some(em) = err {
                            warnings.push(format!("Invalid SRT file: {em}"));
                        }
                    }
                    Some(s_path.clone())
                } else {
                    if srt_ambiguous {
                        warnings.push(format!(
                            "Multiple SRT subtitle files found ({}); select one explicitly.",
                            srt_candidates.len()
                        ));
                    }
                    None
                };

                InspectedVideoWork {
                    idx,
                    canon,
                    filename,
                    norm_stem,
                    ext,
                    file_size,
                    mtime_ns,
                    is_stable,
                    stability_note,
                    warnings,
                    errors,
                    duration_seconds,
                    width,
                    height,
                    is_short,
                    sha256,
                    quick_fingerprint,
                    thumb_candidates,
                    thumbnail_ambiguous,
                    matched_thumbnail,
                    txt_candidates,
                    txt_ambiguous,
                    matched_txt,
                    txt_preview,
                    txt_full,
                    txt_chars,
                    txt_matched_ok,
                    srt_candidates,
                    srt_ambiguous,
                    matched_srt,
                    srt_valid,
                    srt_cue_count,
                    srt_preview,
                    srt_language_hint,
                    srt_error,
                }
            })
            .await
            .map_err(|e| task_io_err(format!("Video inspect task failed: {e}")))
        }));
    }

    let mut inspected: Vec<InspectedVideoWork> = Vec::with_capacity(video_count);
    for h in handles {
        let w = h
            .await
            .map_err(|e| task_io_err(format!("Scanner join error: {e}")))??;
        inspected.push(w);
    }
    inspected.sort_by_key(|w| w.idx);

    // 5. Upgrade ONLY genuine quick-fingerprint collisions within the folder to full SHA-256
    let mut fp_counts: HashMap<String, usize> = HashMap::new();
    for w in &inspected {
        if w.sha256.is_empty() {
            if let Some(ref fp) = w.quick_fingerprint {
                *fp_counts.entry(fp.clone()).or_insert(0) += 1;
            }
        }
    }
    let colliding_indices: Vec<usize> = inspected
        .iter()
        .enumerate()
        .filter(|(_, w)| {
            w.sha256.is_empty()
                && w.quick_fingerprint
                    .as_ref()
                    .map(|fp| fp_counts.get(fp).copied().unwrap_or(0) > 1)
                    .unwrap_or(false)
        })
        .map(|(i, _)| i)
        .collect();

    if !colliding_indices.is_empty() {
        let mut upgrade_handles = Vec::with_capacity(colliding_indices.len());
        for i in colliding_indices {
            let p = PathBuf::from(&inspected[i].canon);
            let canon = inspected[i].canon.clone();
            let file_size = inspected[i].file_size as u64;
            let mtime_ns = inspected[i].mtime_ns;
            let sem_clone = Arc::clone(&sem);
            upgrade_handles.push(tokio::spawn(async move {
                let _permit = sem_clone
                    .acquire_owned()
                    .await
                    .map_err(|e| task_io_err(format!("Hash semaphore closed: {e}")))?;
                tokio::task::spawn_blocking(move || {
                    let res = compute_sha256_streaming(&p);
                    if let Ok(ref h) = res {
                        if let Ok(mut cache) = scan_cache().lock() {
                            if let Some(entry) = cache.get_mut(&(canon, file_size, mtime_ns)) {
                                entry.sha256 = Some(h.sha256.clone());
                            }
                        }
                    }
                    (i, res)
                })
                .await
                .map_err(|e| task_io_err(format!("Hash upgrade task failed: {e}")))
            }));
        }
        for uh in upgrade_handles {
            let (i, res) = uh
                .await
                .map_err(|e| task_io_err(format!("Hash upgrade join error: {e}")))??;
            match res {
                Ok(h) => inspected[i].sha256 = h.sha256,
                Err(e) => inspected[i]
                    .errors
                    .push(format!("Failed computing streaming SHA-256: {e}")),
            }
        }
    }

    // 6. Batch-query real (non-simulated) per-channel upload/schedule activity for all hashed videos
    let target_channel_id = channel_id.map(str::trim).filter(|s| !s.is_empty());
    let hashed_sha256s: Vec<String> = inspected
        .iter()
        .filter(|w| !w.sha256.is_empty())
        .map(|w| w.sha256.clone())
        .collect::<HashSet<_>>()
        .into_iter()
        .collect();
    let channel_activities =
        video_repo::find_channel_upload_activity_by_sha256s(ctx.db.pool(), &hashed_sha256s).await?;
    let mut activity_by_sha256: HashMap<String, Vec<video_repo::Sha256ChannelActivity>> =
        HashMap::new();
    for act in channel_activities {
        activity_by_sha256
            .entry(act.sha256.clone())
            .or_default()
            .push(act);
    }

    // 7. Deterministic assembly in sorted order
    let mut seen_hashes_in_folder: HashSet<String> = HashSet::new();
    let mut items: Vec<QuickScanVideoItem> = Vec::with_capacity(video_count);
    let mut thumbs_matched_count = 0usize;
    let mut txt_matched_count = 0usize;
    let mut srt_matched_count = 0usize;
    let mut duplicates_count = 0usize;
    let mut ambiguous_count = 0usize;
    let mut warnings_count = 0usize;
    let mut invalid_count = 0usize;

    for mut w in inspected {
        let mut dup_lib = false;
        let mut existing_video_id: Option<String> = None;
        let mut dup_folder = false;
        let mut uploaded_on_channel = false;
        let mut queued_on_channel = false;
        let mut failed_previously_on_channel = false;
        let mut uploaded_channel_names: Vec<String> = Vec::new();

        if !w.sha256.is_empty() {
            if !seen_hashes_in_folder.insert(w.sha256.clone()) {
                dup_folder = true;
                w.warnings
                    .push("Duplicate video SHA-256 content within selected folder.".to_string());
            }
            if let Some(first_id) = db_by_sha256.get(&w.sha256) {
                dup_lib = true;
                existing_video_id = Some(first_id.clone());
            }
            if let Some(acts) = activity_by_sha256.get(&w.sha256) {
                let mut seen_ch_names: HashSet<String> = HashSet::new();
                for act in acts {
                    if act.activity_kind == "uploaded" || act.activity_kind == "queued" {
                        if seen_ch_names.insert(act.channel_name.clone()) {
                            uploaded_channel_names.push(act.channel_name.clone());
                        }
                    }
                    if let Some(tcid) = target_channel_id {
                        if act.channel_id == tcid {
                            match act.activity_kind.as_str() {
                                "uploaded" => uploaded_on_channel = true,
                                "queued" => queued_on_channel = true,
                                "failed_previously" => failed_previously_on_channel = true,
                                _ => {}
                            }
                        }
                    }
                }
                uploaded_channel_names.sort();
            }
            if uploaded_on_channel {
                w.warnings
                    .push("Already uploaded to the selected channel.".to_string());
            } else if queued_on_channel {
                w.warnings
                    .push("Already queued or scheduled for the selected channel.".to_string());
            }
        }

        let channel_upload_status = if uploaded_on_channel {
            "uploaded"
        } else if queued_on_channel {
            "queued"
        } else if failed_previously_on_channel {
            "failed_previously"
        } else {
            "none"
        }
        .to_string();

        if w.matched_thumbnail.is_some() {
            thumbs_matched_count += 1;
        } else if w.thumbnail_ambiguous {
            ambiguous_count += 1;
        }
        if w.txt_matched_ok {
            txt_matched_count += 1;
        } else if w.txt_ambiguous {
            ambiguous_count += 1;
        }
        if w.matched_srt.is_some() && w.srt_valid {
            srt_matched_count += 1;
        } else if w.srt_ambiguous {
            ambiguous_count += 1;
        }

        let is_blocking_dup = uploaded_on_channel || queued_on_channel || dup_folder;
        let status = if !w.errors.is_empty() {
            invalid_count += 1;
            "INVALID"
        } else if is_blocking_dup {
            duplicates_count += 1;
            "DUPLICATE"
        } else if !w.warnings.is_empty() {
            warnings_count += 1;
            "WARNING"
        } else {
            "READY"
        }
        .to_string();

        items.push(QuickScanVideoItem {
            // Stable item_key tied to canonical video path so rescanning after folder edits never shifts state
            item_key: w.canon.clone(),
            video_path: w.canon,
            filename: w.filename,
            normalized_stem: w.norm_stem,
            extension: w.ext,
            file_size: w.file_size,
            sha256: w.sha256,
            duration_seconds: w.duration_seconds,
            width: w.width,
            height: w.height,
            is_short: w.is_short,
            is_stable: w.is_stable,
            stability_note: w.stability_note,
            duplicate_in_library: dup_lib,
            existing_video_id,
            duplicate_in_folder: dup_folder,
            uploaded_on_channel,
            queued_on_channel,
            channel_upload_status,
            uploaded_channel_names,
            status,
            warnings: w.warnings,
            errors: w.errors,
            matched_thumbnail: w.matched_thumbnail,
            thumbnail_candidates: w.thumb_candidates,
            thumbnail_ambiguous: w.thumbnail_ambiguous,
            matched_txt: w.matched_txt,
            txt_candidates: w.txt_candidates,
            txt_ambiguous: w.txt_ambiguous,
            txt_content_preview: w.txt_preview,
            txt_full_content: w.txt_full,
            txt_char_count: w.txt_chars,
            matched_srt: w.matched_srt,
            srt_candidates: w.srt_candidates,
            srt_ambiguous: w.srt_ambiguous,
            srt_valid: w.srt_valid,
            srt_cue_count: w.srt_cue_count,
            srt_preview: w.srt_preview,
            srt_language_hint: w.srt_language_hint,
            srt_error: w.srt_error,
        });
    }

    Ok(QuickScanSummary {
        folder_path: walked_arc.canon_dir_str.clone(),
        total_files_enumerated: walked_arc.total_files,
        videos_found: items.len(),
        thumbnails_matched: thumbs_matched_count,
        txt_matched: txt_matched_count,
        srt_matched: srt_matched_count,
        duplicates_count,
        ambiguous_count,
        warnings_count,
        invalid_count,
        unsupported_files: walked_arc.unsupported_files.clone(),
        ignored_temp_files: walked_arc.ignored_temp_files.clone(),
        items,
    })
}

/// Lightweight channel-switch re-check: evaluates per-channel upload/queue status for already-scanned
/// Quick Upload items without re-walking the folder. Only hashes files whose byte size matches a DB video.
pub async fn check_quick_upload_channel_duplicates(
    ctx: &AppContext,
    input: CheckChannelDuplicatesInput,
) -> Result<Vec<CheckChannelDuplicateItemResult>, ServiceError> {
    let target_channel_id = input
        .channel_id
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty());

    let unique_sizes: Vec<i64> = input
        .items
        .iter()
        .filter(|i| i.file_size > 0)
        .map(|i| i.file_size)
        .collect::<HashSet<_>>()
        .into_iter()
        .collect();

    let db_candidates =
        video_repo::find_duplicate_candidates_by_sizes(ctx.db.pool(), &unique_sizes).await?;
    let mut db_by_size: HashSet<i64> = HashSet::with_capacity(db_candidates.len());
    let mut db_by_sha256: HashMap<String, String> = HashMap::with_capacity(db_candidates.len());
    for cand in db_candidates {
        if cand.file_size > 0 {
            db_by_size.insert(cand.file_size);
        }
        db_by_sha256
            .entry(cand.sha256)
            .or_insert(cand.id);
    }

    // Resolve SHA-256 only for items that either already have a hash or match a DB file_size
    let mut resolved_hashes: Vec<String> = Vec::with_capacity(input.items.len());
    for item in &input.items {
        if !item.sha256.trim().is_empty() {
            resolved_hashes.push(item.sha256.trim().to_string());
        } else if item.file_size > 0 && db_by_size.contains(&item.file_size) {
            let p = PathBuf::from(&item.video_path);
            let fsz = item.file_size as u64;
            let hashed = tokio::task::spawn_blocking(move || -> String {
                let canon = fast_path_string(&p);
                let mtime_ns = std::fs::metadata(&p)
                    .ok()
                    .and_then(|m| m.modified().ok());
                let mtime_val = system_time_to_nanos(mtime_ns);
                let cache_key = (canon, fsz, mtime_val);
                if let Ok(cache) = scan_cache().lock() {
                    if let Some(Some(s)) = cache.get(&cache_key).map(|c| c.sha256.clone()) {
                        return s;
                    }
                }
                match compute_sha256_streaming(&p) {
                    Ok(h) => {
                        if let Ok(mut cache) = scan_cache().lock() {
                            cache
                                .entry(cache_key)
                                .or_default()
                                .sha256 = Some(h.sha256.clone());
                        }
                        h.sha256
                    }
                    Err(_) => String::new(),
                }
            })
            .await
            .unwrap_or_default();
            resolved_hashes.push(hashed);
        } else {
            resolved_hashes.push(String::new());
        }
    }

    let non_empty_hashes: Vec<String> = resolved_hashes
        .iter()
        .filter(|h| !h.is_empty())
        .cloned()
        .collect::<HashSet<_>>()
        .into_iter()
        .collect();
    let acts =
        video_repo::find_channel_upload_activity_by_sha256s(ctx.db.pool(), &non_empty_hashes)
            .await?;
    let mut activity_by_sha256: HashMap<String, Vec<video_repo::Sha256ChannelActivity>> =
        HashMap::new();
    for a in acts {
        activity_by_sha256
            .entry(a.sha256.clone())
            .or_default()
            .push(a);
    }

    let mut out = Vec::with_capacity(input.items.len());
    for (item, sha) in input.items.into_iter().zip(resolved_hashes.into_iter()) {
        let mut dup_lib = false;
        let mut existing_video_id = None;
        let mut uploaded_on_channel = false;
        let mut queued_on_channel = false;
        let mut failed_previously = false;
        let mut uploaded_channel_names: Vec<String> = Vec::new();

        if !sha.is_empty() {
            if let Some(vid_id) = db_by_sha256.get(&sha) {
                dup_lib = true;
                existing_video_id = Some(vid_id.clone());
            }
            if let Some(list) = activity_by_sha256.get(&sha) {
                let mut seen: HashSet<String> = HashSet::new();
                for a in list {
                    if a.activity_kind == "uploaded" || a.activity_kind == "queued" {
                        if seen.insert(a.channel_name.clone()) {
                            uploaded_channel_names.push(a.channel_name.clone());
                        }
                    }
                    if let Some(tcid) = target_channel_id {
                        if a.channel_id == tcid {
                            match a.activity_kind.as_str() {
                                "uploaded" => uploaded_on_channel = true,
                                "queued" => queued_on_channel = true,
                                "failed_previously" => failed_previously = true,
                                _ => {}
                            }
                        }
                    }
                }
                uploaded_channel_names.sort();
            }
        }

        let channel_upload_status = if uploaded_on_channel {
            "uploaded"
        } else if queued_on_channel {
            "queued"
        } else if failed_previously {
            "failed_previously"
        } else {
            "none"
        }
        .to_string();

        let warning_message = if uploaded_on_channel {
            Some("Already uploaded to the selected channel.".to_string())
        } else if queued_on_channel {
            Some("Already queued or scheduled for the selected channel.".to_string())
        } else {
            None
        };

        out.push(CheckChannelDuplicateItemResult {
            item_key: item.item_key,
            sha256: sha,
            duplicate_in_library: dup_lib,
            existing_video_id,
            uploaded_on_channel,
            queued_on_channel,
            channel_upload_status,
            uploaded_channel_names,
            warning_message,
        });
    }

    Ok(out)
}
