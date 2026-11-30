use crate::file_scanner::{
    canonical_path_string, is_supported_video_file, normalize_stem, parse_caption_file,
};
use crate::hashing::compute_sha256_async;
use crate::quick_upload::models::{QuickScanSummary, QuickScanVideoItem};
use crate::repositories::video_repo;
use crate::services::{AppContext, ServiceError};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::{Path, PathBuf};
use walkdir::WalkDir;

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

/// Inspect `.srt` file cleanly without modifying it: verifies valid UTF-8/BOM text and `-->` cue markers.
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
    let cue_count = normalized
        .lines()
        .filter(|line| line.contains("-->"))
        .count();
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

pub async fn scan_quick_upload_folder(
    ctx: &AppContext,
    folder_path: &str,
    recursive: bool,
    stability_ms: u64,
) -> Result<QuickScanSummary, ServiceError> {
    let dir = PathBuf::from(folder_path.trim());
    if !dir.is_dir() {
        return Err(ServiceError::Validation(format!(
            "Selected folder does not exist or is not a directory: {}",
            dir.display()
        )));
    }

    let mut video_files: Vec<PathBuf> = Vec::new();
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
        WalkDir::new(&dir).follow_links(false)
    } else {
        WalkDir::new(&dir).max_depth(1).follow_links(false)
    };

    for entry in walker.into_iter().filter_map(Result::ok) {
        let p = entry.path().to_path_buf();
        if !p.is_file() {
            continue;
        }
        total_files += 1;
        if is_temp_or_ignored(&p) {
            ignored_temp_files.push(canonical_path_string(&p));
            continue;
        }

        let parent = p.parent().unwrap_or(&dir).to_path_buf();
        let key = normalize_stem(&p).to_lowercase();
        if is_supported_video_file(&p) {
            video_files.push(p);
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
            // Group primarily by exact normalized stem; also allow <video_stem>.<lang>.srt when no conflict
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
            unsupported_files.push(p.file_name().and_then(|n| n.to_str()).unwrap_or("").to_string());
        }
    }

    video_files.sort();

    // Check file size/mtime stability across configured delay so copying files are never hashed prematurely
    let bounded_wait = stability_ms.clamp(50, 3000);
    let mut initial_stats: Vec<(u64, Option<std::time::SystemTime>)> = Vec::with_capacity(video_files.len());
    for vp in &video_files {
        let meta = std::fs::metadata(vp).ok();
        initial_stats.push(match meta {
            Some(m) => (m.len(), m.modified().ok()),
            None => (0, None),
        });
    }
    if !video_files.is_empty() {
        tokio::time::sleep(std::time::Duration::from_millis(bounded_wait)).await;
    }

    // Track duplicate filenames (same normalized stem within the same folder)
    let mut stem_counts: BTreeMap<(PathBuf, String), usize> = BTreeMap::new();
    for vp in &video_files {
        let parent = vp.parent().unwrap_or(&dir).to_path_buf();
        let k = normalize_stem(vp).to_lowercase();
        *stem_counts.entry((parent, k)).or_insert(0) += 1;
    }

    let mut seen_hashes_in_folder: HashSet<String> = HashSet::new();
    let mut items: Vec<QuickScanVideoItem> = Vec::with_capacity(video_files.len());
    let mut thumbs_matched_count = 0usize;
    let mut txt_matched_count = 0usize;
    let mut srt_matched_count = 0usize;
    let mut duplicates_count = 0usize;
    let mut ambiguous_count = 0usize;
    let mut warnings_count = 0usize;
    let mut invalid_count = 0usize;

    for (idx, vp) in video_files.iter().enumerate() {
        let canon = canonical_path_string(vp);
        let filename = vp
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("")
            .to_string();
        let norm_stem = normalize_stem(vp);
        let key = norm_stem.to_lowercase();
        let ext = vp
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();

        let mut warnings: Vec<String> = Vec::new();
        let mut errors: Vec<String> = Vec::new();

        // Confirm stability and readable file handle
        let post_meta = std::fs::metadata(vp).ok();
        let (init_len, init_mod) = initial_stats[idx];
        let (file_size, is_stable, stability_note) = match post_meta {
            Some(m) => {
                let changed = m.len() != init_len || m.modified().ok() != init_mod;
                if changed {
                    errors.push("Video file appears to still be copying or changing on disk.".to_string());
                    (m.len() as i64, false, "Unstable (copying)".to_string())
                } else if m.len() == 0 {
                    errors.push("Video file is 0 bytes (empty).".to_string());
                    (0, true, "Empty file".to_string())
                } else if std::fs::File::open(vp).is_err() {
                    errors.push("Video file cannot be opened for reading (locked or permission denied).".to_string());
                    (m.len() as i64, false, "Read-locked".to_string())
                } else {
                    (m.len() as i64, true, "Stable".to_string())
                }
            }
            None => {
                errors.push("Video file disappeared during scan.".to_string());
                (0, false, "Missing".to_string())
            }
        };

        let mut sha256 = String::new();
        let mut dup_lib = false;
        let mut existing_video_id: Option<String> = None;
        let mut dup_folder = false;
        let mut duration_seconds: Option<f64> = None;
        let mut width: Option<i64> = None;
        let mut height: Option<i64> = None;
        let mut is_short = false;

        if is_stable && file_size > 0 && errors.is_empty() {
            let meta = crate::file_scanner::extract_video_metadata_optional(vp);
            duration_seconds = meta.duration_seconds;
            width = meta.width;
            height = meta.height;
            if let (Some(w), Some(h), Some(dur)) = (width, height, duration_seconds) {
                if w > 0 && h > 0 && dur > 0.0 && h >= w && dur <= 180.5 {
                    is_short = true;
                }
            }
            match compute_sha256_async(vp.clone(), false).await {
                Ok(h) => {
                    sha256 = h.sha256;
                    if !seen_hashes_in_folder.insert(sha256.clone()) {
                        dup_folder = true;
                        warnings.push("Duplicate video SHA-256 content within selected folder.".to_string());
                    }
                    let existing = video_repo::find_by_sha256(ctx.db.pool(), &sha256).await?;
                    if let Some(first) = existing.first() {
                        dup_lib = true;
                        existing_video_id = Some(first.id.clone());
                        warnings.push(format!(
                            "Already imported in Video Library (video ID {}).",
                            &first.id[..8.min(first.id.len())]
                        ));
                    }
                }
                Err(e) => {
                    errors.push(format!("Failed computing streaming SHA-256: {e}"));
                }
            }
        }

        let parent = vp.parent().unwrap_or(&dir).to_path_buf();
        if stem_counts.get(&(parent.clone(), key.clone())).copied().unwrap_or(0) > 1 {
            warnings.push(format!(
                "Multiple video files share basename '{}' in this folder.",
                norm_stem
            ));
        }

        // Thumbnails: prefer same subfolder match, fallback to cross-subfolder stem match; never silently pick if > 1
        let mut thumb_candidates: Vec<String> = local_thumb_map
            .get(&(parent.clone(), key.clone()))
            .or_else(|| thumb_map.get(&key))
            .map(|v| v.iter().map(|p| canonical_path_string(p)).collect())
            .unwrap_or_default();
        thumb_candidates.sort();
        let thumbnail_ambiguous = thumb_candidates.len() > 1;
        let matched_thumbnail = if thumb_candidates.len() == 1 {
            thumbs_matched_count += 1;
            Some(thumb_candidates[0].clone())
        } else {
            if thumbnail_ambiguous {
                ambiguous_count += 1;
                warnings.push(format!(
                    "Multiple matching thumbnails found ({}); select one explicitly.",
                    thumb_candidates.len()
                ));
            }
            None
        };

        // TXT Descriptions: prefer same subfolder match, fallback to cross-subfolder stem match; never silently pick if > 1
        let mut txt_candidates: Vec<String> = local_txt_map
            .get(&(parent.clone(), key.clone()))
            .or_else(|| txt_map.get(&key))
            .map(|v| v.iter().map(|p| canonical_path_string(p)).collect())
            .unwrap_or_default();
        txt_candidates.sort();
        let txt_ambiguous = txt_candidates.len() > 1;
        let mut txt_preview = String::new();
        let mut txt_full = String::new();
        let mut txt_chars = 0usize;
        let matched_txt = if txt_candidates.len() == 1 {
            let parsed = parse_caption_file(Path::new(&txt_candidates[0]));
            if !parsed.is_invalid && !parsed.is_empty {
                txt_matched_count += 1;
                txt_chars = parsed.full_content.chars().count();
                txt_full = parsed.full_content.clone();
                txt_preview = parsed.content_preview.clone();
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
                ambiguous_count += 1;
                warnings.push(format!(
                    "Multiple TXT description files found ({}); select one explicitly.",
                    txt_candidates.len()
                ));
            }
            None
        };

        // SRT Subtitles: prefer same subfolder match, fallback to cross-subfolder stem match; never silently pick if > 1
        let raw_srt_list = local_srt_map
            .get(&(parent, key.clone()))
            .or_else(|| srt_map.get(&key))
            .cloned()
            .unwrap_or_default();
        let mut seen_srt = HashSet::new();
        let mut srt_cands: Vec<(String, Option<String>)> = Vec::new();
        for (sp, hint) in raw_srt_list {
            let cs = canonical_path_string(&sp);
            if seen_srt.insert(cs.clone()) {
                srt_cands.push((cs, hint));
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
            if ok {
                srt_matched_count += 1;
            } else if let Some(em) = err {
                warnings.push(format!("Invalid SRT file: {em}"));
            }
            Some(s_path.clone())
        } else {
            if srt_ambiguous {
                ambiguous_count += 1;
                warnings.push(format!(
                    "Multiple SRT subtitle files found ({}); select one explicitly.",
                    srt_candidates.len()
                ));
            }
            None
        };

        let status = if !errors.is_empty() {
            invalid_count += 1;
            "INVALID"
        } else if dup_lib || dup_folder {
            duplicates_count += 1;
            "DUPLICATE"
        } else if !warnings.is_empty() {
            warnings_count += 1;
            "WARNING"
        } else {
            "READY"
        }
        .to_string();

        items.push(QuickScanVideoItem {
            item_key: format!("{key}#{idx}"),
            video_path: canon,
            filename,
            normalized_stem: norm_stem,
            extension: ext,
            file_size,
            sha256,
            duration_seconds,
            width,
            height,
            is_short,
            is_stable,
            stability_note,
            duplicate_in_library: dup_lib,
            existing_video_id,
            duplicate_in_folder: dup_folder,
            status,
            warnings,
            errors,
            matched_thumbnail,
            thumbnail_candidates: thumb_candidates,
            thumbnail_ambiguous,
            matched_txt,
            txt_candidates,
            txt_ambiguous,
            txt_content_preview: txt_preview,
            txt_full_content: txt_full,
            txt_char_count: txt_chars,
            matched_srt,
            srt_candidates,
            srt_ambiguous,
            srt_valid,
            srt_cue_count,
            srt_preview,
            srt_language_hint,
            srt_error,
        });
    }

    Ok(QuickScanSummary {
        folder_path: canonical_path_string(&dir),
        total_files_enumerated: total_files,
        videos_found: items.len(),
        thumbnails_matched: thumbs_matched_count,
        txt_matched: txt_matched_count,
        srt_matched: srt_matched_count,
        duplicates_count,
        ambiguous_count,
        warnings_count,
        invalid_count,
        unsupported_files,
        ignored_temp_files,
        items,
    })
}
