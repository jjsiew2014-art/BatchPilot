# BatchPilot v1.0.4 Release Notes

**Release Date:** 2026-12-08  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.4_setup.exe`

---

### New Features
- **Simplified Chinese UI Support**: Added a Simplified Chinese (`zh_CN`) language option with full localization across Overview, Quick Upload, Video Library, Upload Queue, Upload History, Channels, Watch Folders, Diagnostics, Settings, and modal dialogs.
- **Set as Premiere**: Added a **Set as Premiere** checkbox below the Quick Upload Schedule card (backed by database migration `015_upload_task_premiere.sql`). When checked, the Playwright YouTube Studio uploader automatically ticks **Set as Premiere** in the Visibility step after configuring the scheduled date and time.
- **Follow System Timezone & Expanded IANA Timezone List**: Added a **Follow System Timezone** option and expanded the international standard IANA timezone selector with explicit UTC offset labels.

### Bug Fixes
- **Schedule Time Offset Fix**:
  - **System Local IANA Timezone Utilities**: Added local IANA timezone resolution utilities to eliminate schedule time drift.
  - **Desktop UI Defaults, Per-Channel Persistence & Mismatch Warning**: Persisted timezone preferences per channel, improved UI defaults, and added mismatch warnings when the selected timezone differs from the system timezone.
  - **Persistent CDP Session for `BrowserManager.ensure_page_timezone()`**: Used a persistent CDP session in `BrowserManager.ensure_page_timezone()` to align browser page timezone emulation reliably with the target schedule timezone.
  - **YouTube Studio Upload Service & Verification Auditing**: Updated YouTube Studio upload scheduling and verification auditing to validate scheduled timestamps against the configured timezone.
  - **Timezone Arrow Button & Local Display Fixes**: Fixed the up/down arrow button display on the right side of the Timezone control, and updated Upload Queue and Upload History to render timestamps in the local timezone.
- **IPC Lagged Stream Recovery**: Fixed `RecvError::Lagged` stream drops in the IPC layer so bursts of progress or log events no longer interrupt active listeners.
- **`BrowserResourceManager` Semaphore Replacement Bug**: Fixed a semaphore replacement race/bug in `BrowserResourceManager` during concurrent browser resource management.
- **Removed Rust Production `.unwrap()` Calls**: Replaced `.unwrap()` calls in Rust Core production code paths with explicit error handling.
- **Strict Remote Video ID Verification**: Enforced strict validation of remote YouTube video IDs before marking uploads as verified.
- **`retry_upload_task` State Guard**: Added state validation guards in `retry_upload_task` to prevent invalid retries from non-retryable task states.
- **Strict SRT Time Range Validation**: Enforced strict SRT timestamp and start/end time range validation when parsing caption files.
- **Global `QComboBox` Dropdown Arrow Styling**: Fixed global `QComboBox` dropdown arrow rendering across views and themes.
- **`pytest-asyncio` Warning & Stale Assertion Cleanup**: Eliminated `pytest-asyncio` warnings and cleaned up outdated test assertions.

### Improvements
- **Rust Core Validation Gate & Atomic Transactions**: Hardened Rust Core pre-execution validation gates and atomic SQLite transactions.
- **Modularized Quick Upload Widgets & Dialogs**: Split Quick Upload UI widgets and dialogs into clean, focused modules.
- **Default Maximized Window on First Launch**: Updated desktop startup logic so the application opens in maximized/fullscreen window mode by default on first launch.
- **Video Library Caption Badges & Preview Layout**:
  - Updated Video Library caption status badges to show cyan **`None`** instead of red `Missing Caption` when no caption is provided, and cyan **`Matched SRT found`** when a matching caption file exists in the folder.
  - Enlarged the Video Library video preview without side black bars, expanded horizontal width for the `Caption` table column, and ensured dynamic resizing when adjusting splitter proportions.
- **UI Layout & Proportion Optimization**:
  - Ordered Quick Upload `03 Description` mode cards left-to-right as **`None`**, **`Description Template`**, and **`Individual TXT`** with uniform card sizing and **`None`** selected by default.
  - Optimized Upload Queue table column proportions in maximized window mode so the Queue Task table fills the available horizontal space without trailing blank space.

---

### 新增功能
- **新增简体中文选项**：新增简体中文界面语言支持，全面覆盖概览、快捷上传、视频库、上传队列、上传历史、频道管理、监控文件夹、诊断、设置及相关弹窗。
- **新增 Set as Premiere 功能**：在快捷上传的 Schedule 卡片下方新增 **Set as Premiere** 勾选框（配合数据库迁移 `015_upload_task_premiere.sql`）。勾选后，Playwright 执行批量上传时会在 YouTube Studio 上传页面的 Visibility 步骤中设置好定时日期与时间后自动勾选 **Set as Premiere**，随后照常完成发布。
- **新增跟随系统时区选项并扩充国际标准时区列表**：新增**跟随系统时区**选项，并扩充符合国际标准的 IANA 时区列表且标注对应的 UTC 偏移值。

### 修复
- **修复 Schedule Time Offset（定时时间偏移）**：
  - **System Local IANA Timezone Utilities**：新增本地 IANA 时区解析工具，修正定时时间偏移问题。
  - **Desktop UI Defaults, Per-Channel Persistence & Mismatch Warning**：完善桌面端 UI 默认值、按频道持久化时区配置，并在时区不一致时给出提示警告。
  - **Persistent CDP Session for `BrowserManager.ensure_page_timezone()`**：在 `BrowserManager.ensure_page_timezone()` 中使用持久化 CDP 会话，确保浏览器页面时区与目标定时发布时区保持一致。
  - **YouTube Studio Upload Service & Verification Auditing**：更新 YouTube Studio 上传服务与校验审计逻辑，确保定时时间校验准确。
  - **Timezone 控件与列表本地时区显示修复**：修复 Timezone 控件右侧上下箭头按钮显示问题，并将 Upload Queue 与 Upload History 的时间统一为本地时区显示。
- **修复 IPC Lagged 断流**：修复 IPC 事件流在高频消息下出现 Lagged 断流的问题。
- **修复 `BrowserResourceManager` Semaphore 替换 Bug**：修复并发场景下 `BrowserResourceManager` 信号量替换异常的问题。
- **修复 Rust 生产路径 `.unwrap()`**：清理 Rust Core 生产路径中的 `.unwrap()` 调用，改为安全的错误处理。
- **严格远端视频 ID 验证**：加强远端 YouTube 视频 ID 的严格校验，避免异常 ID 通过完成验证。
- **`retry_upload_task` 状态守卫**：为 `retry_upload_task` 增加任务状态守卫，防止非法的重试状态流转。
- **严格 SRT 时间范围校验**：加强 SRT 字幕解析时的时间戳与起止时间范围校验。
- **全局 `QComboBox` 下拉箭头样式修复**：统一修复全局 `QComboBox` 下拉箭头的渲染样式。
- **消除 `pytest-asyncio` 警告与陈旧断言清理**：消除测试中的 `pytest-asyncio` 警告并清理陈旧断言。

### 优化
- **Rust Core 验证闸门与原子事务**：强化 Rust Core 校验闸门及 SQLite 原子事务一致性保障。
- **模块化拆分 Quick Upload 控件与弹窗**：将快捷上传中的控件与弹窗拆分为更清晰的模块化组件。
- **软件首次启动默认全屏窗口模式**：修复软件启动逻辑，使应用在首次启动后默认以全屏/最大化窗口模式打开。
- **优化 Video Library 里的 Caption 显示与视频预览界面**：
  - 当视频未提供字幕时显示青色 **`None`**（不再显示红色 Missing Caption）；当文件夹中存在匹配字幕时显示青色 **`Matched SRT found`**。
  - 放大全屏窗口模式下 Video Library 的视频预览区域，去除左右黑边，加宽表格中 `Caption` 列的横向空间以完整显示内容，并在拖动调整比例时动态自适应缩放。
- **优化排版界面**：
  - 将快捷上传 `03 Description` 中的三个选项从左到右排列为 **`None`**、**`Description Template`**、**`Individual TXT`**，统一三个卡片尺寸并将默认选项设为 **`None`**。
  - 优化全屏窗口模式下 Upload Queue 中 Queue Task 表格的列宽比例，使其占满整个可用空间，消除右侧留白。

---

## Installation / Upgrade (Windows 10 / 11 x64) | 安装与升级
1. Ensure **Google Chrome** or **Microsoft Edge** is installed. / 请确保已安装 **Google Chrome** 或 **Microsoft Edge**。
2. Download and run **`BatchPilot_v1.0.4_setup.exe`**. / 下载并运行 **`BatchPilot_v1.0.4_setup.exe`**。
3. Follow the installer prompts to install or upgrade in-place (existing settings, channels, and database under `%LOCALAPPDATA%\YTBatchStudio\` are preserved). / 按安装向导提示完成全新安装或原地升级（`%LOCALAPPDATA%\YTBatchStudio\` 下的现有配置、频道与数据库将被保留）。
