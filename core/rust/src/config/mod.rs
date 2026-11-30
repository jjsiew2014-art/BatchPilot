use std::path::{Path, PathBuf};
use thiserror::Error;

/// Cross-platform application directory configuration for YT Batch Studio.
///
/// Windows default: `%LOCALAPPDATA%/YTBatchStudio/`
/// macOS default: `~/Library/Application Support/YTBatchStudio/`
/// Can be overridden via `--data-dir` CLI flag or `YTBS_DATA_DIR` environment variable.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct AppPaths {
    pub root_dir: PathBuf,
    pub database_dir: PathBuf,
    pub database_file: PathBuf,
    pub profiles_dir: PathBuf,
    pub logs_dir: PathBuf,
    pub cache_dir: PathBuf,
    pub reports_dir: PathBuf,
    pub backups_dir: PathBuf,
}

#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("unable to resolve platform application data directory")]
    DataDirUnavailable,
    #[error("failed to create directory {path}: {source}")]
    CreateDir {
        path: String,
        #[source]
        source: std::io::Error,
    },
}

impl AppPaths {
    /// Resolve application paths from an optional explicit override, the `YTBS_DATA_DIR`
    /// environment variable, or the OS-standard local application data directory.
    pub fn resolve(override_dir: Option<PathBuf>) -> Result<Self, ConfigError> {
        let root_dir = if let Some(dir) = override_dir {
            dir
        } else if let Ok(env_dir) = std::env::var("YTBS_DATA_DIR") {
            if !env_dir.trim().is_empty() {
                PathBuf::from(env_dir)
            } else {
                Self::default_platform_root()?
            }
        } else {
            Self::default_platform_root()?
        };

        let database_dir = root_dir.join("database");
        let database_file = database_dir.join("yt_batch_studio.db");
        let profiles_dir = root_dir.join("profiles");
        let logs_dir = root_dir.join("logs");
        let cache_dir = root_dir.join("cache");
        let reports_dir = root_dir.join("reports");
        let backups_dir = root_dir.join("backups");

        Ok(Self {
            root_dir,
            database_dir,
            database_file,
            profiles_dir,
            logs_dir,
            cache_dir,
            reports_dir,
            backups_dir,
        })
    }

    fn default_platform_root() -> Result<PathBuf, ConfigError> {
        #[cfg(target_os = "macos")]
        let base = dirs::data_dir();
        #[cfg(not(target_os = "macos"))]
        let base = dirs::data_local_dir().or_else(dirs::data_dir);

        base.map(|dir| dir.join("YTBatchStudio"))
            .ok_or(ConfigError::DataDirUnavailable)
    }

    /// Ensure all required application data subdirectories exist on disk.
    pub fn ensure_directories(&self) -> Result<(), ConfigError> {
        let dirs_to_create: [&Path; 7] = [
            &self.root_dir,
            &self.database_dir,
            &self.profiles_dir,
            &self.logs_dir,
            &self.cache_dir,
            &self.reports_dir,
            &self.backups_dir,
        ];
        for path in dirs_to_create {
            std::fs::create_dir_all(path).map_err(|source| ConfigError::CreateDir {
                path: path.display().to_string(),
                source,
            })?;
        }
        Ok(())
    }

    /// Compute the canonical isolated browser profile directory for a given channel slug/id.
    pub fn default_channel_profile_dir(&self, folder_name: &str) -> PathBuf {
        let sanitized: String = folder_name
            .chars()
            .map(|c| {
                if c.is_ascii_alphanumeric() || c == '_' || c == '-' {
                    c
                } else {
                    '_'
                }
            })
            .collect();
        let clean = if sanitized.trim_matches('_').is_empty() {
            "channel_profile".to_string()
        } else {
            sanitized
        };
        self.profiles_dir.join(clean)
    }
}
