# BatchPilot v1.0.6 Release Notes

**Release Date:** 2026-12-16  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.6_windows_x64_setup.exe`

---

### New Features
- **Quick Upload Multi-Playlist Selection & Studio-Style Dropdown (`04 Playlist`)**: Redesigned the **04 Playlist** selector in Quick Upload to match YouTube Studio's compact dropdown UX (`Select` / `<Title>` / `N playlists`), opening a floating popover with a search pill, checkable playlist list, `New playlist`, `Clear`, and `Done`. Users can now check any number of playlists per batch across UI, drafts, per-channel settings, SQLite/Rust Core, and Playwright automation (`ytcp-playlist-dialog`).
- **Playlist Search & Exact Studio Ordering**: Added a live playlist name search box in **04 Playlist**, and preserved the exact YouTube Studio display order (`sort_order`) across refreshes and newly created playlists.
- **Manual Completion for `Requires Attention` Videos in Publishing Calendar**: Added a **Mark as Completed** action in the Publishing Calendar details drawer and context menu for uploaded videos in `Requires Attention` status, allowing users to manually confirm completion and atomically synchronize both the calendar schedule and linked upload task.

### Improvements & Refactors
- **Description Template Workspace Overhaul**: Clarified and separated **New** (`Cancel` / `Create Template`) vs. **Edit** (`Revert` / `Save as New…` / `Save Changes`) workflows, added dirty-state tracking with an `Unsaved` badge and discard-changes guard, explicit overwrite confirmation on name collisions, scope filtering (`All Scopes` / `Global Only` / `Channel`), version restore hints, and cleaned up the top-right `New Template` button label.
- **Upload Queue Filtering & Display Optimization**: Defaulted the **Upload Queue** filter to `Pending & Active` (showing queued, active, and attention-required tasks) so completed and cancelled tasks—including immediate `Start Batch Upload` runs—cleanly archive into **Upload History** while remaining accessible via the `Completed (History)` and `All Stages` filters.
- **Rust Core Backend Enhancement**: Standardized SQLite `UNIQUE` constraint violations in `DescriptionService::update_template()` into explicit `ServiceError::Conflict` errors for cleaner UI conflict handling.

### Bug Fixes
- **Create in Studio `"Oops, something went wrong"` Hang & Persistence Fix**: Fixed an issue where YouTube Studio showing `"Oops, something went wrong"` after creating a playlist in **Create in Studio** caused Playwright to hang and fail to save the playlist locally. Playwright now confirms creation via `/youtubei/v1/playlist/create`, recovers from post-navigation error screens, and immediately prepends the new playlist to local storage.
- **Refresh Playlists Ordering & Missing New Playlist Fix**: Fixed disordered playlist lists and missing newly created playlists after **Refresh Playlists** by harvesting visible DOM rows in top-to-bottom visual order instead of alphabetical sorting.

---

### 新增功能
- **Quick Upload `04 Playlist` 多选播放列表与 YouTube Studio 同款下拉框**：重构 **04 Playlist** 交互为与 YouTube Studio 一致的折叠下拉触发器（`Select` / `<标题>` / `N playlists`），点击展开悬浮弹窗（内置圆角搜索框、多选勾选列表、`New playlist`、`Clear`、`Done`）。支持在 Quick Upload 中为批次影片直接勾选任意数量的播放列表，并贯通草稿、频道设置、Rust Core/SQLite 与 Playwright 自动勾选流程。
- **播放列表搜索与 YouTube Studio 一致排序**：新增播放列表名称实时搜索框，并在数据库与 UI 层保留 YouTube Studio 原生展示顺序，确保刷新后最新创建的播放列表与列表顺序与 Studio 完全一致。
- **Publishing Calendar `Requires Attention` 已上传影片人工确认**：在 Publishing Calendar 的详情抽屉与右键菜单中为 `Requires Attention` 状态的已上传影片新增 **Mark as Completed（标记为已完成）** 操作，人工确认后同步更新日历排期与关联上传任务状态。

### 优化与重构
- **Description Template 工作区重构**：明确区分 **新建**（`Cancel` / `Create Template`）与 **编辑**（`Revert` / `Save as New…` / `Save Changes`）模式，新增未保存状态检测（`Unsaved` 徽章与离开/切换提示）、重名覆盖确认弹窗、作用域筛选（`All Scopes` / `Global Only` / `Channel`）、版本恢复提示，并移除右上角 `New Template` 按钮多余的 `+`。
- **优化 Upload Queue（上传队列）页面的任务展示与更新机制**：将 **Upload Queue** 默认筛选视图调整为 **Pending & Active（待上传与进行中）**，使已完成/已取消的任务（包括立即点击 `Start Batch Upload` 的任务）自动归档至 **Upload History**，不再堆积在上传队列中；同时仍可通过下拉筛选切换查看 `Completed (History)` 或 `All Stages`。
- **Rust Core 后端小幅增强**：规范化模板更新时的重名冲突处理，将 SQLite `UNIQUE` 约束错误统一映射为 `ServiceError::Conflict`。

### 修复
- **修复 Create in Studio 创建播放列表后页面刷新出现 `"Oops, something went wrong"` 导致 Playwright 卡死且未入库的问题**：改为直接监听 `/youtubei/v1/playlist/create` API 确认创建结果并立即入库置顶，同时增加页面异常恢复与超时保护，避免卡死或漏存。
- **修复 Refresh Playlists 后排序混乱、最新创建播放列表未显示的问题**：修正抓取与入库排序逻辑，按页面实际从上到下的视觉顺序保存并展示，确保与 YouTube Studio 排序完全一致。

---

## Installation / Upgrade (Windows 10 / 11 x64) | 安装与升级
1. Ensure **Google Chrome** or **Microsoft Edge** is installed. / 请确保已安装 **Google Chrome** 或 **Microsoft Edge**。
2. Download and run **`BatchPilot_v1.0.6_windows_x64_setup.exe`**. / 下载并运行 **`BatchPilot_v1.0.6_windows_x64_setup.exe`**。
3. Follow the installer prompts to install or upgrade in-place (existing settings, channels, and database are preserved). / 按安装向导提示完成全新安装或原地升级（现有配置、频道与数据库将被保留）。
