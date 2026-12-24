# BatchPilot v1.1.2 Release Notes

**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.1.2_windows_x64_setup.exe`

v1.1.2 makes repeating the same type of upload much faster, lets you schedule automatic uploads in the background, and brings noticeable improvements to speed, stability, and visual clarity—especially in Dark Mode.

---

## What's New

### 1. Batch Presets & Reuse from Recent Uploads
- **Replaced the old Draft menu with Batch Presets.** Save your favorite setup for each video category—channel, title rename rules, description template, playlists, tags, audience, subtitles, AI disclosure, visibility, schedule, and auto-upload time—so you can apply it to a brand-new folder in seconds without replacing your newly scanned videos.
- **Pick exactly what to reuse.** Check or uncheck any setting before applying, choose whether tags replace or add to your current ones, and pin your most-used presets to the top.
- **Reuse directly from Recent Uploads.** Forgot to save a preset? Open **Batch Presets → Recent Uploads** to copy settings from a video you already uploaded—including choosing whether to reuse its **Description Template** or its exact description text.
- **Workspace Drafts still available.** Switch to **Session Draft** when saving if you want to pause halfway and come back to the exact same folder and per-video edits later.
- **Safer saving.** Saving while a preset is loaded defaults to **Save as New** so you never overwrite an older preset by mistake. Presets also stay reusable after you upload.

### 2. Auto-Upload Start Time
- **Start uploading automatically.** Set a local date and time in **Batch Upload → Visibility** or **Upload Queue** to have BatchPilot begin uploading automatically in the background (just keep your computer on and BatchPilot running, including in the system tray).
- **Quiet by default.** Scheduled uploads run silently without popping up windows, and you can adjust the browser window mode, missed-time behavior, sleep prevention, and system tray option in **Settings**.
- **Updated interactive Tutorial.** The walkthrough now includes a dedicated step showing how to set up Auto-Upload Start Time.

### 3. Live Upload Progress in Upload Queue
- Clicking **Upload Selected** in **Upload Queue** now opens a dedicated **Upload Progress** view matching **Batch Upload → Publish**, complete with live progress bars, activity logs, and task controls.

### 4. Linked Delete for History & Calendar
- You can now delete one or multiple records from **Upload History**—and when you delete an entry in either **Upload History** or **Publishing Calendar**, the matching record in the other screen is removed automatically so both stay in sync.

### 5. Cleaner Upload Queue
- Removed the redundant **Simulated Task** and **Dispatch Due** buttons and extra **Mode** column to keep the queue focused on real uploads.

---

## Improvements & Fixes
- **Much faster page switching.** Moving between **Upload Queue**, **Upload History**, **Batch Upload**, **Publishing Calendar**, and **Settings** is noticeably faster and smoother with far less lag.
- **More reliable minimized uploads.** Improved background handling so uploads keep running smoothly even when the browser window is minimized.
- **Redesigned checkboxes & radio buttons.** All checkmarks, unselected boxes, and radio circles across the app have been redesigned so you can immediately tell what is selectable and what is checked—especially in Dark Mode.
- **Fixed Dark Mode tutorial buttons.** Buttons inside the Batch Upload tutorial overlay now match Dark Mode properly instead of appearing bright white.
- **Updated Chinese translations.** Added Simplified Chinese wording for all new presets, Auto-Upload, and progress controls.

---

## Install or Upgrade
1. Make sure **Google Chrome** or **Microsoft Edge** is installed.
2. Download and run **`BatchPilot_v1.1.2_windows_x64_setup.exe`**.
3. Follow the installer prompts. If you already have BatchPilot installed, it upgrades in place and keeps all of your channels, settings, presets, and history.

---

---

# BatchPilot v1.1.2 发布说明

**适用平台：** Windows 10 / 11 (x64)  
**安装包：** `BatchPilot_v1.1.2_windows_x64_setup.exe`

v1.1.2 让重复上传同一品类视频变得更快更省心，新增了到点自动开始上传功能，并大幅提升了界面切换流畅度、后台上传稳定性以及深色模式下的显示清晰度。

---

## 主要更新

### 一、全新 Batch Presets（批量模板）与近期上传复用
- **升级原 Save Draft 为 Batch Presets（批量模板）。** 可以把同一品类视频常用的设置打包保存为模板——包含频道、标题重命名规则、繁简转换、简介模板、播放列表、标签、受众、字幕、AI 声明、可见性、排期策略和自动上传时间。下次换一批新视频时一键套用，不会冲掉你刚扫描好的视频列表。
- **按需勾选要套用的项目。** 套用前可以自由勾选或取消每一项设置，标签支持「替换」或「追加」，常用模板还能置顶显示。
- **支持从近期上传记录直接复用。** 忘记保存模板也没关系，在 **批量模板 → 近期上传记录** 中可以直接挑选以前上传过的视频来复制设置，并且当原视频使用了简介模板时，可以自由选择**沿用原简介模板**还是**套用简介原文**。
- **保留工作区草稿功能。** 编辑到一半想暂存时，可以在保存弹窗里切换到「工作区草稿」，完整保存当前文件夹和单条视频的修改。
- **防误覆盖更安心。** 再次保存时默认「另存为新项」，不会不小心覆盖掉旧模板；提交上传后，模板也依然可以反复使用。

### 二、本地自动开始上传时间（Auto-Upload Start Time）
- **到点自动后台开传。** 在 **Batch Upload → Visibility** 或 **Upload Queue** 中设置一个本地时间，只要电脑未关机且软件保持运行（可最小化到系统托盘），到了时间就会自动开始上传。
- **默认安静无打扰。** 自动上传默认在后台静默运行，不弹窗口打扰工作；你也可以在 **Settings** 里调整窗口显示模式、错过时间后的处理方式、防休眠以及关闭时最小化到托盘等选项。
- **教程同步更新。** 新手引导中新增了 Auto-Upload Start Time 的使用说明步骤。

### 三、Upload Queue 新增实时上传进度页面
- 在 **Upload Queue** 点击 **Upload Selected** 后，会自动跳转到专门的上传进度页面（与 **Batch Upload → Publish** 一致），实时查看每条视频的进度和动态记录。

### 四、Upload History 与 Publishing Calendar 联动删除
- 现在可以在 **Upload History** 中单独或批量删除记录；无论是在上传记录还是发布日历里删除某条视频，另一边对应的记录都会一并同步删除。

### 五、Upload Queue 界面精简
- 移除了多余的 **Simulated Task**、**Dispatch Due** 按钮和冗余列，让上传队列更简洁清晰。

---

## 修复与体验优化
- **切换页面明显更流畅。** 大幅减少了在上传队列、上传记录、批量上传、发布日历和设置等页面之间切换时的卡顿和延迟。
- **最小化浏览器上传更稳定。** 优化了后台上传时的识别稳定性，避免把浏览器最小化后出现识别变差或异常抖动。
- **全局勾选框与单选框重新设计。** 重新设计了软件内所有的勾选图标和单选圆点，无论深色还是浅色模式，都能一眼看清哪些项目可以自由勾选、哪些已经选中。
- **修复深色模式下教程按钮发白的问题。** 现在引导弹窗里的按钮在深色模式下也能正常显示。
- **补全简体中文翻译。** 新增了批量模板、自动上传和进度页面相关的全部中文界面文字。

---

## 安装与升级
1. 请确保电脑上已安装 **Google Chrome** 或 **Microsoft Edge**。
2. 下载并运行 **`BatchPilot_v1.1.2_windows_x64_setup.exe`**。
3. 按提示完成安装即可。已安装旧版的用户会直接原地升级，所有频道、设置、模板和历史记录都会完整保留。
