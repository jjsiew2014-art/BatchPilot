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

/// Best-effort optional FFprobe metadata extractor.
/// Never fails video import if `ffprobe` is absent, errors out, or receives a synthetic test file.
pub fn extract_video_metadata_optional(path: &Path) -> VideoMetadata {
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
    // Skip spawning ffprobe on tiny placeholder files (< 256 bytes cannot hold a valid media container)
    if std::fs::metadata(path).map(|m| m.len()).unwrap_or(0) < 256 {
        return VideoMetadata::default();
    }

    let mut probe_cmd = Command::new("ffprobe");
    probe_cmd
        .args([
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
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
}
