use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::{BufReader, Read};
use std::path::Path;
use std::time::Duration;
use thiserror::Error;

const HASH_BUFFER_BYTES: usize = 256 * 1024; // 256 KiB streaming buffer

#[derive(Debug, Error)]
pub enum HashError {
    #[error("file does not exist: {0}")]
    NotFound(String),
    #[error("path is not a regular file: {0}")]
    NotAFile(String),
    #[error("file appears to be actively changing or still being copied: {0}")]
    FileInProgress(String),
    #[error("I/O error while reading {path}: {source}")]
    Io {
        path: String,
        #[source]
        source: std::io::Error,
    },
}

/// Result of streaming file inspection and SHA-256 calculation.
#[derive(Debug, Clone)]
pub struct FileHashResult {
    pub sha256: String,
    pub bytes_read: u64,
}

/// Computes SHA-256 incrementally using a fixed-size 256 KiB buffer.
/// Never loads the entire file into memory, making it safe for multi-gigabyte video files.
pub fn compute_sha256_streaming(path: &Path) -> Result<FileHashResult, HashError> {
    if !path.exists() {
        return Err(HashError::NotFound(path.display().to_string()));
    }
    let metadata = std::fs::metadata(path).map_err(|source| HashError::Io {
        path: path.display().to_string(),
        source,
    })?;
    if !metadata.is_file() {
        return Err(HashError::NotAFile(path.display().to_string()));
    }

    let initial_len = metadata.len();
    let file = File::open(path).map_err(|source| HashError::Io {
        path: path.display().to_string(),
        source,
    })?;
    let mut reader = BufReader::with_capacity(HASH_BUFFER_BYTES, file);
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; HASH_BUFFER_BYTES];
    let mut total_read: u64 = 0;

    loop {
        let n = reader.read(&mut buf).map_err(|source| HashError::Io {
            path: path.display().to_string(),
            source,
        })?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
        total_read += n as u64;
    }

    // Verify file size did not grow while hashing (detects files still being copied)
    let final_meta = std::fs::metadata(path).map_err(|source| HashError::Io {
        path: path.display().to_string(),
        source,
    })?;
    if final_meta.len() != initial_len || final_meta.len() != total_read {
        return Err(HashError::FileInProgress(path.display().to_string()));
    }

    Ok(FileHashResult {
        sha256: hex::encode(hasher.finalize()),
        bytes_read: total_read,
    })
}

/// Performs a lightweight stability check before hashing to catch files currently being copied.
pub async fn compute_sha256_async(
    path: std::path::PathBuf,
    check_stability: bool,
) -> Result<FileHashResult, HashError> {
    if check_stability {
        let meta1 = tokio::fs::metadata(&path).await.map_err(|source| {
            if source.kind() == std::io::ErrorKind::NotFound {
                HashError::NotFound(path.display().to_string())
            } else {
                HashError::Io {
                    path: path.display().to_string(),
                    source,
                }
            }
        })?;
        if !meta1.is_file() {
            return Err(HashError::NotAFile(path.display().to_string()));
        }
        let len1 = meta1.len();
        tokio::time::sleep(Duration::from_millis(60)).await;
        let meta2 = tokio::fs::metadata(&path).await.map_err(|source| HashError::Io {
            path: path.display().to_string(),
            source,
        })?;
        if meta2.len() != len1 {
            return Err(HashError::FileInProgress(path.display().to_string()));
        }
    }

    tokio::task::spawn_blocking(move || compute_sha256_streaming(&path))
        .await
        .map_err(|e| HashError::Io {
            path: "spawn_blocking".to_string(),
            source: std::io::Error::new(std::io::ErrorKind::Other, e.to_string()),
        })?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use tempfile::NamedTempFile;

    #[test]
    fn hashes_multi_chunk_file_deterministically() {
        let mut f = NamedTempFile::new().unwrap();
        // Write > 1 MiB to exercise multiple streaming chunks
        let block = vec![0xABu8; 64 * 1024];
        for _ in 0..20 {
            f.write_all(&block).unwrap();
        }
        f.flush().unwrap();

        let res = compute_sha256_streaming(f.path()).unwrap();
        assert_eq!(res.bytes_read, 20 * 64 * 1024);
        assert_eq!(res.sha256.len(), 64);

        let res2 = compute_sha256_streaming(f.path()).unwrap();
        assert_eq!(res.sha256, res2.sha256);
    }
}
