# BatchPilot v1.0.5 Release Notes

**Release Date:** 2026-12-15  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.5_setup.exe`

---

### New Features
- **One-Click Simplified / Traditional Chinese Conversion (08 Advanced Settings)**: Added a Simplified/Traditional Chinese conversion section in Quick Upload's left **08 Advanced Settings** panel (`To Traditional (繁)`, `To Simplified (简)`, and `Restore Original`). Users can switch Video Title and Description back and forth between Simplified and Traditional Chinese in memory without modifying local source files, and restore the original text with one click.

### Improvements & Guardrails
- **YouTube 100-Character Title Limit in Quick Upload**: Enforced YouTube's 100-character title limit across Quick Upload, including input capping and a live character counter (`0 / 100 chars`) in the Video Inspector, batch validation blocking for oversized titles, and preview validation in the Batch Rename dialog.
- **Frozen Quick Upload UI During Batch Upload**: When Batch Upload enters the uploading phase, the Quick Upload workspace (left configuration panels, draft controls, video queue, inspector, schedule preview, and action buttons) is frozen to prevent accidental clicks, leaving only the bottom real-time progress bar and the **Stop Upload** button active.

### Bug Fixes
- **Upgrade Database Migration & WAL Persistence Fix**: Fixed an upgrade persistence bug where migrating from pre-v1.0.5 databases could be skipped when an auto-saved setting row existed in `batchpilot.db`. Legacy database migration now uses ACID-safe SQLite `VACUUM INTO` (preserving uncheckpointed `-wal` journal records and keeping the legacy database file intact with a one-time `core.legacy_db_migrated` marker), and clean shutdown executes `PRAGMA wal_checkpoint(TRUNCATE)`.
- **Installer Legacy Process Cleanup Hardening**: Hardened the Windows installer upgrader to terminate lingering `YTBatchStudio.exe` / `ytbs-core.exe` processes in both `%LOCALAPPDATA%\Programs\BatchPilot` and the legacy `%LOCALAPPDATA%\Programs\YTBatchStudio` directory before overwriting files.

---

### 新增功能
- **08 Advanced Settings 新增一键简繁体转换与还原**：在 Quick Upload 左侧 **08 Advanced Settings** 面板中新增简繁体转换功能（**转繁体 (繁)**、**转简体 (简)**、**一键还原**），可将批处理内所有视频的 Video Title 和 Description 在简体与繁体之间来回切换，同时不修改本地源文件，并支持随时一键还原至转换前状态。

### 优化与防呆保护
- **限制 Quick Upload 界面 YouTube Title 不超过 100 个字符**：在 Quick Upload 中强制执行与 YouTube 规则一致的 100 字符标题上限，包含 Inspector 输入长度限制与实时字数统计（`0 / 100 字符`）、超长标题校验拦截，以及批量重命名弹窗的预览超限拦截。
- **Batch Upload 上传阶段冻结 Quick Upload 界面**：进入 Batch Upload 上传阶段后，自动冻结 Quick Upload 界面（包括左侧配置项、草稿操作、视频队列、Inspector、定时预览与提交按钮），仅保留底部进度条实时更新以及 **Stop Upload** 按钮可操作，防止上传过程中误触。

### 修复
- **修复误跳过迁移与 WAL 丢数据问题**：修复从旧版本升级至 v1.0.5 时因 `batchpilot.db` 已存在自动保存设置而误跳过旧库迁移的问题；改为通过 SQLite 原生 ACID 安全的 `VACUUM INTO` 合并迁移主库与未落盘的 `-wal` 日志记录（同时保留旧库文件作为回退备份，并写入一次性幂等标记 `core.legacy_db_migrated`），并在正常退出时执行 `PRAGMA wal_checkpoint(TRUNCATE)` 确保数据完整落盘。
- **安装器旧进程清理加固**：加固 Windows 安装升级程序，在覆盖文件前同时检测并关闭 `%LOCALAPPDATA%\Programs\BatchPilot` 与旧安装目录 `%LOCALAPPDATA%\Programs\YTBatchStudio` 下残留的 `YTBatchStudio.exe` / `ytbs-core.exe` 进程。

---

## Installation / Upgrade (Windows 10 / 11 x64) | 安装与升级
1. Ensure **Google Chrome** or **Microsoft Edge** is installed. / 请确保已安装 **Google Chrome** 或 **Microsoft Edge**。
2. Download and run **`BatchPilot_v1.0.5_setup.exe`**. / 下载并运行 **`BatchPilot_v1.0.5_setup.exe`**。
3. Follow the installer prompts to install or upgrade in-place (existing settings, channels, and database are preserved). / 按安装向导提示完成全新安装或原地升级（现有配置、频道与数据库将被保留）。
