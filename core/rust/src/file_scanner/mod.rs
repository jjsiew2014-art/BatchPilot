use notify::{Event as NotifyEvent, RecommendedWatcher, RecursiveMode, Watcher};
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::process::Command;
use thiserror::Error;
use unicode_normalization::UnicodeNormalization;
use walkdir::WalkDir;

pub const SUPPORTED_VIDEO_EXTENSIONS: &[&str] = &["mp4", "mov", "mkv", "avi", "webm"];

#[derive(Debug, Error)]
pub enum ScannerError {
    #[error("path does not exist: {0}")]
    PathNotFound(String),
    #[error("unsupported video format '{ext}' for file {path}")]
    UnsupportedFormat { ext: String, path: String },
    #[error("I/O error on {path}: {source}")]
    Io {
        path: String,
        #[source]
        source: std::io::Error,
    },
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct VideoMetadata {
    pub duration_seconds: Option<f64>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub format_name: Option<String>,
}

#[derive(Debug, Clone)]
pub struct ParsedCaptionFile {
    pub filename: String,
    pub normalized_stem: String,
    pub file_path: String,
    pub encoding: String,
    pub line_ending: String,
    pub full_content: String,
    pub content_preview: String,
    pub is_empty: bool,
    pub is_invalid: bool,
    pub error_message: Option<String>,
}

/// Returns true if the given path has one of the supported Phase 1 video extensions.
pub fn is_supported_video_file(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|ext| SUPPORTED_VIDEO_EXTENSIONS.contains(&ext.to_ascii_lowercase().as_str()))
        .unwrap_or(false)
}

/// Returns true if the given path is a `.txt` caption file.
pub fn is_caption_file(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|ext| ext.eq_ignore_ascii_case("txt"))
        .unwrap_or(false)
}

/// Normalizes a filename stem using Unicode NFC + trimmed lowercase for reliable cross-platform
/// matching across Windows (NFC) and macOS (NFD) with Chinese, Malay, and English filenames.
pub fn normalize_stem(path: &Path) -> String {
    let raw = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    raw.nfc().collect::<String>().trim().to_lowercase()
}

/// Extracts canonical absolute path string, preserving Unicode characters cleanly.
pub fn canonical_path_string(path: &Path) -> String {
    let resolved = std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    let s = resolved.to_string_lossy().to_string();
    // Strip Windows extended-length prefix \\?\ for clean display & cross-tool compatibility
    s.strip_prefix(r"\\?\").unwrap_or(&s).to_string()
}

/// Scans a directory for supported video files and `.txt` caption files.
pub fn scan_directory(dir: &Path, recursive: bool) -> Result<(Vec<PathBuf>, Vec<PathBuf>), ScannerError> {
    if !dir.exists() {
        return Err(ScannerError::PathNotFound(dir.display().to_string()));
    }
    let mut videos = Vec::new();
    let mut captions = Vec::new();

    let walker = if recursive {
        WalkDir::new(dir)
    } else {
        WalkDir::new(dir).max_depth(1)
    };

    for entry in walker.into_iter().filter_map(Result::ok) {
        let p = entry.path();
        if !p.is_file() {
            continue;
        }
        if is_supported_video_file(p) {
            videos.push(p.to_path_buf());
        } else if is_caption_file(p) {
            captions.push(p.to_path_buf());
        }
    }

    videos.sort();
    captions.sort();
    Ok((videos, captions))
}

/// Fast pure-Rust ISO-BMFF (`.mp4`, `.mov`, `.m4v`) header parser that reads `moov/mvhd`
/// (duration) and `moov/trak` (`tkhd` dimensions + rotation matrix + `mdia/hdlr` == `vide`)
/// while seeking directly over `mdat` payload bytes. Takes < 1ms and spawns zero subprocesses.
pub fn extract_mp4_mov_metadata_fast(path: &Path) -> Option<VideoMetadata> {
    use std::fs::File;
    use std::io::{Read, Seek, SeekFrom};

    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())?;
    if !matches!(ext.as_str(), "mp4" | "mov" | "m4v") {
        return None;
    }

    let mut file = File::open(path).ok()?;
    let file_len = file.metadata().ok()?.len();
    if file_len < 32 {
        return None;
    }

    // Locate top-level `moov` box by seeking over `mdat` and other boxes.
    let mut pos: u64 = 0;
    let mut moov_range: Option<(u64, u64)> = None;
    let mut header = [0u8; 8];
    for _ in 0..512 {
        if pos + 8 > file_len {
            break;
        }
        file.seek(SeekFrom::Start(pos)).ok()?;
        file.read_exact(&mut header).ok()?;
        let size32 = u32::from_be_bytes([header[0], header[1], header[2], header[3]]) as u64;
        let box_type = [header[4], header[5], header[6], header[7]];
        let (box_size, hdr_len) = if size32 == 1 {
            if pos + 16 > file_len {
                break;
            }
            let mut ext_sz = [0u8; 8];
            file.read_exact(&mut ext_sz).ok()?;
            let sz64 = u64::from_be_bytes(ext_sz);
            if sz64 < 16 {
                break;
            }
            (sz64, 16u64)
        } else if size32 == 0 {
            (file_len - pos, 8u64)
        } else {
            if size32 < 8 {
                break;
            }
            (size32, 8u64)
        };

        let box_end = pos.saturating_add(box_size).min(file_len);
        if &box_type == b"moov" {
            moov_range = Some((pos + hdr_len, box_end));
            break;
        }
        if box_end <= pos {
            break;
        }
        pos = box_end;
    }

    let (moov_start, moov_end) = moov_range?;
    let moov_len = moov_end.saturating_sub(moov_start);
    // Cap in-memory `moov` read at 16 MiB so low-RAM machines never allocate excessively
    if moov_len == 0 || moov_len > 16 * 1024 * 1024 {
        return None;
    }

    let mut moov_buf = vec![0u8; moov_len as usize];
    file.seek(SeekFrom::Start(moov_start)).ok()?;
    file.read_exact(&mut moov_buf).ok()?;

    fn next_box(buf: &[u8], offset: usize) -> Option<([u8; 4], usize, usize)> {
        if offset + 8 > buf.len() {
            return None;
        }
        let size32 = u32::from_be_bytes([
            buf[offset],
            buf[offset + 1],
            buf[offset + 2],
            buf[offset + 3],
        ]) as usize;
        let btype = [
            buf[offset + 4],
            buf[offset + 5],
            buf[offset + 6],
            buf[offset + 7],
        ];
        let (box_size, hdr_len) = if size32 == 1 {
            if offset + 16 > buf.len() {
                return None;
            }
            let sz64 = u64::from_be_bytes([
                buf[offset + 8],
                buf[offset + 9],
                buf[offset + 10],
                buf[offset + 11],
                buf[offset + 12],
                buf[offset + 13],
                buf[offset + 14],
                buf[offset + 15],
            ]);
            let sz = usize::try_from(sz64).ok()?;
            if sz < 16 {
                return None;
            }
            (sz, 16)
        } else if size32 == 0 {
            (buf.len() - offset, 8)
        } else {
            if size32 < 8 {
                return None;
            }
            (size32, 8)
        };
        let end = offset.saturating_add(box_size).min(buf.len());
        if end <= offset + hdr_len {
            return Some((btype, offset + hdr_len, end));
        }
        Some((btype, offset + hdr_len, end))
    }

    fn read_u32_be(b: &[u8], off: usize) -> Option<u32> {
        let s = b.get(off..off + 4)?;
        Some(u32::from_be_bytes([s[0], s[1], s[2], s[3]]))
    }

    fn read_i32_be(b: &[u8], off: usize) -> Option<i32> {
        let s = b.get(off..off + 4)?;
        Some(i32::from_be_bytes([s[0], s[1], s[2], s[3]]))
    }

    fn read_u64_be(b: &[u8], off: usize) -> Option<u64> {
        let s = b.get(off..off + 8)?;
        Some(u64::from_be_bytes([
            s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7],
        ]))
    }

    let mut meta = VideoMetadata {
        format_name: Some(ext),
        ..Default::default()
    };
    let mut fallback_dims: Option<(i64, i64)> = None;

    let mut cur = 0usize;
    while let Some((btype, body_start, box_end)) = next_box(&moov_buf, cur) {
        let body = &moov_buf[body_start..box_end];
        if &btype == b"mvhd" && !body.is_empty() {
            let version = body[0];
            if version == 0 {
                if let (Some(ts), Some(dur)) = (read_u32_be(body, 12), read_u32_be(body, 16)) {
                    if ts > 0 && dur > 0 {
                        meta.duration_seconds = Some(dur as f64 / ts as f64);
                    }
                }
            } else if version == 1 {
                if let (Some(ts), Some(dur)) = (read_u32_be(body, 20), read_u64_be(body, 24)) {
                    if ts > 0 && dur > 0 {
                        meta.duration_seconds = Some(dur as f64 / ts as f64);
                    }
                }
            }
        } else if &btype == b"trak" && meta.width.is_none() {
            let mut tk_dims: Option<(i64, i64)> = None;
            let mut is_video_track = false;
            let mut tcur = 0usize;
            while let Some((ttype, tbody_start, tend)) = next_box(body, tcur) {
                let tbody = &body[tbody_start..tend];
                if &ttype == b"tkhd" && !tbody.is_empty() {
                    let version = tbody[0];
                    let matrix_off = if version == 1 { 52 } else { 40 };
                    let dims_off = matrix_off + 36;
                    if let (Some(w_fp), Some(h_fp)) =
                        (read_u32_be(tbody, dims_off), read_u32_be(tbody, dims_off + 4))
                    {
                        let mut w = (w_fp >> 16) as i64;
                        let mut h = (h_fp >> 16) as i64;
                        if w > 0 && h > 0 {
                            // Check 90/270-degree rotation matrix (a, b, u, c, d, v, x, y, w)
                            if let (Some(a), Some(b), Some(c), Some(d)) = (
                                read_i32_be(tbody, matrix_off),
                                read_i32_be(tbody, matrix_off + 4),
                                read_i32_be(tbody, matrix_off + 12),
                                read_i32_be(tbody, matrix_off + 16),
                            ) {
                                if a == 0 && d == 0 && (b != 0 || c != 0) {
                                    std::mem::swap(&mut w, &mut h);
                                }
                            }
                            tk_dims = Some((w, h));
                        }
                    }
                } else if &ttype == b"mdia" {
                    let mut mcur = 0usize;
                    while let Some((mtype, mbody_start, mend)) = next_box(tbody, mcur) {
                        if &mtype == b"hdlr" {
                            let mbody = &tbody[mbody_start..mend];
                            if mbody.len() >= 12 && &mbody[8..12] == b"vide" {
                                is_video_track = true;
                            }
                            break;
                        }
                        if mend <= mcur {
                            break;
                        }
                        mcur = mend;
                    }
                }
                if tend <= tcur {
                    break;
                }
                tcur = tend;
            }
            if let Some((w, h)) = tk_dims {
                if is_video_track {
                    meta.width = Some(w);
                    meta.height = Some(h);
                } else if fallback_dims.is_none() {
                    fallback_dims = Some((w, h));
                }
            }
        }
        if box_end <= cur {
            break;
        }
        cur = box_end;
    }

    if meta.width.is_none() {
        if let Some((w, h)) = fallback_dims {
            meta.width = Some(w);
            meta.height = Some(h);
        }
    }

    if meta.duration_seconds.is_some() && meta.width.is_some() && meta.height.is_some() {
        Some(meta)
    } else {
        None
    }
}

/// Best-effort optional video metadata extractor.
/// Uses the fast pure-Rust MP4/MOV header parser first (<1ms, zero subprocesses) and only falls
/// back to `ffprobe` for other containers (`.mkv`, `.webm`, `.avi`) or incomplete headers.
/// Never fails video import if `ffprobe` is absent, errors out, or receives a synthetic test file.
pub fn extract_video_metadata_optional(path: &Path) -> VideoMetadata {
    // Skip tiny placeholder files (< 256 bytes cannot hold a valid media container)
    if std::fs::metadata(path).map(|m| m.len()).unwrap_or(0) < 256 {
        return VideoMetadata::default();
    }

    // Fast path: pure-Rust MP4/MOV container header parse (no ffprobe process spawn!)
    if let Some(fast_meta) = extract_mp4_mov_metadata_fast(path) {
        return fast_meta;
    }

    static FFPROBE_AVAILABLE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    let available = *FFPROBE_AVAILABLE.get_or_init(|| {
        let mut cmd = Command::new("ffprobe");
        cmd.arg("-version");
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000);
        }
        cmd.output()
            .map(|o| o.status.success())
            .unwrap_or(false)
    });
    if !available {
        return VideoMetadata::default();
    }

    let mut probe_cmd = Command::new("ffprobe");
    probe_cmd
        .args([
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_type,width,height:format=duration,format_name",
            "-probesize",
            "500000",
            "-analyzeduration",
            "500000",
        ])
        .arg(path);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        probe_cmd.creation_flags(0x0800_0000);
    }
    let output = probe_cmd.output();

    let Ok(out) = output else {
        return VideoMetadata::default();
    };
    if !out.status.success() {
        return VideoMetadata::default();
    }

    let Ok(json): Result<serde_json::Value, _> = serde_json::from_slice(&out.stdout) else {
        return VideoMetadata::default();
    };

    let mut meta = VideoMetadata::default();
    if let Some(format) = json.get("format") {
        meta.duration_seconds = format
            .get("duration")
            .and_then(|v| v.as_str())
            .and_then(|s| s.parse::<f64>().ok());
        meta.format_name = format
            .get("format_name")
            .and_then(|v| v.as_str())
            .map(ToString::to_string);
    }
    if let Some(streams) = json.get("streams").and_then(|v| v.as_array()) {
        for stream in streams {
            if stream.get("codec_type").and_then(|v| v.as_str()) == Some("video") {
                meta.width = stream.get("width").and_then(|v| v.as_i64());
                meta.height = stream.get("height").and_then(|v| v.as_i64());
                break;
            }
        }
    }
    meta
}

/// Reads and decodes a `.txt` caption file supporting UTF-8, UTF-8 BOM, UTF-16 LE BOM,
/// and UTF-16 BE BOM, normalizing CRLF/LF while preserving Chinese, Malay, and English text.
/// Never panics on invalid or binary files; instead marks `is_invalid = true` with an error message.
pub fn parse_caption_file(path: &Path) -> ParsedCaptionFile {
    let filename = path
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or_default()
        .to_string();
    let stem = normalize_stem(path);
    let abs_path = canonical_path_string(path);

    let bytes = match std::fs::read(path) {
        Ok(b) => b,
        Err(e) => {
            return ParsedCaptionFile {
                filename,
                normalized_stem: stem,
                file_path: abs_path,
                encoding: "unknown".to_string(),
                line_ending: "lf".to_string(),
                full_content: String::new(),
                content_preview: String::new(),
                is_empty: false,
                is_invalid: true,
                error_message: Some(format!("Failed to read caption file: {e}")),
            };
        }
    };

    let decoded = decode_caption_bytes(&bytes);
    match decoded {
        Ok((text, encoding)) => {
            let line_ending = if text.contains("\r\n") {
                "crlf".to_string()
            } else if text.contains('\r') {
                "cr".to_string()
            } else {
                "lf".to_string()
            };
            let normalized_text = text.replace("\r\n", "\n").replace('\r', "\n");
            let trimmed = normalized_text.trim();
            let is_empty = trimmed.is_empty();
            let preview: String = trimmed.chars().take(240).collect();

            ParsedCaptionFile {
                filename,
                normalized_stem: stem,
                file_path: abs_path,
                encoding,
                line_ending,
                full_content: normalized_text,
                content_preview: preview,
                is_empty,
                is_invalid: false,
                error_message: None,
            }
        }
        Err(err_msg) => ParsedCaptionFile {
            filename,
            normalized_stem: stem,
            file_path: abs_path,
            encoding: "invalid".to_string(),
            line_ending: "unknown".to_string(),
            full_content: String::new(),
            content_preview: String::new(),
            is_empty: false,
            is_invalid: true,
            error_message: Some(err_msg),
        },
    }
}

fn decode_caption_bytes(bytes: &[u8]) -> Result<(String, String), String> {
    if bytes.is_empty() {
        return Ok((String::new(), "utf-8".to_string()));
    }

    // UTF-8 BOM
    if bytes.starts_with(&[0xEF, 0xBB, 0xBF]) {
        let s = std::str::from_utf8(&bytes[3..])
            .map_err(|e| format!("Invalid UTF-8 content after BOM: {e}"))?;
        return Ok((s.to_string(), "utf-8-bom".to_string()));
    }

    // UTF-16 LE BOM
    if bytes.starts_with(&[0xFF, 0xFE]) {
        let body = &bytes[2..];
        if body.len() % 2 != 0 {
            return Err("Invalid UTF-16 LE byte length".to_string());
        }
        let u16s: Vec<u16> = body
            .chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]]))
            .collect();
        let s = String::from_utf16(&u16s).map_err(|e| format!("Invalid UTF-16 LE sequence: {e}"))?;
        return Ok((s, "utf-16-le".to_string()));
    }

    // UTF-16 BE BOM
    if bytes.starts_with(&[0xFE, 0xFF]) {
        let body = &bytes[2..];
        if body.len() % 2 != 0 {
            return Err("Invalid UTF-16 BE byte length".to_string());
        }
        let u16s: Vec<u16> = body
            .chunks_exact(2)
            .map(|c| u16::from_be_bytes([c[0], c[1]]))
            .collect();
        let s = String::from_utf16(&u16s).map_err(|e| format!("Invalid UTF-16 BE sequence: {e}"))?;
        return Ok((s, "utf-16-be".to_string()));
    }

    // Reject obvious NUL-heavy binary files
    if bytes.contains(&0x00) {
        return Err("File contains NUL bytes and is not valid UTF-8/UTF-16 text".to_string());
    }

    let s = std::str::from_utf8(bytes).map_err(|e| format!("Invalid UTF-8 text: {e}"))?;
    Ok((s.to_string(), "utf-8".to_string()))
}

/// Creates a cross-platform filesystem watcher for a local watch folder using `notify`.
pub fn create_folder_watcher<F>(
    dir: &Path,
    recursive: bool,
    mut on_change: F,
) -> Result<RecommendedWatcher, ScannerError>
where
    F: FnMut(NotifyEvent) + Send + 'static,
{
    if !dir.exists() {
        return Err(ScannerError::PathNotFound(dir.display().to_string()));
    }
    let mut watcher = notify::recommended_watcher(move |res: notify::Result<NotifyEvent>| {
        if let Ok(event) = res {
            on_change(event);
        }
    })
    .map_err(|e| ScannerError::Io {
        path: dir.display().to_string(),
        source: std::io::Error::new(std::io::ErrorKind::Other, e.to_string()),
    })?;

    let mode = if recursive {
        RecursiveMode::Recursive
    } else {
        RecursiveMode::NonRecursive
    };
    watcher.watch(dir, mode).map_err(|e| ScannerError::Io {
        path: dir.display().to_string(),
        source: std::io::Error::new(std::io::ErrorKind::Other, e.to_string()),
    })?;
    Ok(watcher)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use tempfile::NamedTempFile;

    #[test]
    fn parses_utf8_bom_unicode_and_crlf() {
        let mut f = NamedTempFile::new().unwrap();
        f.write_all(&[0xEF, 0xBB, 0xBF]).unwrap();
        f.write_all("夜晚的星光\r\nCahaya Malam\r\nStarlight".as_bytes())
            .unwrap();
        let parsed = parse_caption_file(f.path());
        assert!(!parsed.is_invalid);
        assert!(!parsed.is_empty);
        assert_eq!(parsed.encoding, "utf-8-bom");
        assert_eq!(parsed.line_ending, "crlf");
        assert!(parsed.full_content.contains("夜晚的星光"));
        assert!(parsed.full_content.contains("Cahaya Malam"));
    }

    #[test]
    fn parses_utf16_le_and_detects_empty_and_invalid() {
        let mut f16 = NamedTempFile::new().unwrap();
        let mut bytes = vec![0xFFu8, 0xFEu8];
        for unit in "你好 Malay Hello".encode_utf16() {
            bytes.extend_from_slice(&unit.to_le_bytes());
        }
        f16.write_all(&bytes).unwrap();
        let parsed = parse_caption_file(f16.path());
        assert!(!parsed.is_invalid);
        assert_eq!(parsed.encoding, "utf-16-le");
        assert_eq!(parsed.full_content, "你好 Malay Hello");

        let mut empty = NamedTempFile::new().unwrap();
        empty.write_all(b"   \r\n  ").unwrap();
        let parsed_empty = parse_caption_file(empty.path());
        assert!(parsed_empty.is_empty);
        assert!(!parsed_empty.is_invalid);

        let mut bin = NamedTempFile::new().unwrap();
        bin.write_all(&[0x00, 0xFF, 0x80, 0x00, 0xFE]).unwrap();
        let parsed_bin = parse_caption_file(bin.path());
        assert!(parsed_bin.is_invalid);
    }

    fn mp4_box(btype: &[u8; 4], payload: &[u8]) -> Vec<u8> {
        let len = (8 + payload.len()) as u32;
        let mut out = Vec::with_capacity(len as usize);
        out.extend_from_slice(&len.to_be_bytes());
        out.extend_from_slice(btype);
        out.extend_from_slice(payload);
        out
    }

    #[test]
    fn fast_mp4_parser_reads_duration_dimensions_and_rotation_skipping_mdat() {
        let dir = tempfile::TempDir::new().unwrap();
        let mp4_path = dir.path().join("short_rotated.mp4");

        // ftyp + 64 KiB mdat + moov(mvhd + trak(tkhd rotated 90 deg + mdia(hdlr vide)))
        let ftyp = mp4_box(b"ftyp", b"isom\x00\x00\x02\x00isommp41");
        let mdat = mp4_box(b"mdat", &vec![0u8; 65536]);

        // mvhd v0: version(1)+flags(3)+creation(4)+mod(4)+timescale(4=1000)+duration(4=45000 => 45.0s)
        let mut mvhd_body = vec![0u8; 100];
        mvhd_body[12..16].copy_from_slice(&1000u32.to_be_bytes());
        mvhd_body[16..20].copy_from_slice(&45000u32.to_be_bytes());
        let mvhd = mp4_box(b"mvhd", &mvhd_body);

        // tkhd v0: matrix at offset 40 (90 deg rotation: a=0, b=0x00010000, c=-0x00010000, d=0),
        // raw width=1920, height=1080 -> rotated should be 1080x1920!
        let mut tkhd_body = vec![0u8; 84];
        tkhd_body[40..44].copy_from_slice(&0i32.to_be_bytes()); // a
        tkhd_body[44..48].copy_from_slice(&0x0001_0000i32.to_be_bytes()); // b
        tkhd_body[52..56].copy_from_slice(&(-0x0001_0000i32).to_be_bytes()); // c
        tkhd_body[56..60].copy_from_slice(&0i32.to_be_bytes()); // d
        tkhd_body[76..80].copy_from_slice(&(1920u32 << 16).to_be_bytes());
        tkhd_body[80..84].copy_from_slice(&(1080u32 << 16).to_be_bytes());
        let tkhd = mp4_box(b"tkhd", &tkhd_body);

        let mut hdlr_body = vec![0u8; 24];
        hdlr_body[8..12].copy_from_slice(b"vide");
        let mdia = mp4_box(b"mdia", &mp4_box(b"hdlr", &hdlr_body));

        let mut trak_payload = Vec::new();
        trak_payload.extend_from_slice(&tkhd);
        trak_payload.extend_from_slice(&mdia);
        let trak = mp4_box(b"trak", &trak_payload);

        let mut moov_payload = Vec::new();
        moov_payload.extend_from_slice(&mvhd);
        moov_payload.extend_from_slice(&trak);
        let moov = mp4_box(b"moov", &moov_payload);

        let mut file_bytes = Vec::new();
        file_bytes.extend_from_slice(&ftyp);
        file_bytes.extend_from_slice(&mdat);
        file_bytes.extend_from_slice(&moov);
        std::fs::write(&mp4_path, &file_bytes).unwrap();

        let meta = extract_mp4_mov_metadata_fast(&mp4_path).expect("should parse MP4 fast");
        assert_eq!(meta.duration_seconds, Some(45.0));
        assert_eq!(meta.width, Some(1080));
        assert_eq!(meta.height, Some(1920));
    }
}
