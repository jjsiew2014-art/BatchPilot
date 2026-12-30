# BatchPilot v1.1.3 Release Notes

**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.1.3_windows_x64_setup.exe`

v1.1.3 lets you edit videos directly inside the **Upload Queue** before uploading—no more deleting a task and starting over just to fix a title, swap a thumbnail, or adjust a publish time.

---

## What's New

### 1. Edit Any Queued Video Before Upload
- Spotted a typo in a title or picked the wrong thumbnail? You can now edit waiting, failed, cancelled, or paused-for-attention videos right inside **Upload Queue**.
- Open the editor in whichever way feels easiest: **double-click** a video row, click **Edit…** in the toolbar, click **Edit Details** in the right-hand panel, or **right-click → Edit Task…**.
- Everything is neatly organized into three tabs:
  - **Details & Metadata:** Update the target channel, title (with quick Traditional/Simplified Chinese conversion), description (or apply a saved description template), tags (or append a tag template), playlists, audience setting, and AI content disclosure.
  - **Media Assets:** Preview, replace, or clear the custom thumbnail, and turn subtitles (`.srt`) on/off, choose a file, or change the language.
  - **Publishing & Schedule:** Change visibility (**Private / Unlisted / Public / Scheduled**), adjust the publish date, time, time zone, or **Premiere** setting, and switch between manual confirmation and automatic publish.

### 2. Batch Edit Multiple Videos at Once
- Select two or more queued videos and click **Batch Edit…** (or right-click) to update them together.
- Each setting has its own checkbox, so **only the items you tick are changed**—your individual titles and thumbnails stay completely untouched.
- For **Tags** and **Playlists**, you can choose to either **Replace** the existing list or **Append** new items to it.

### 3. Easier Retries for Failed Videos
- When editing a failed, cancelled, or attention-needed video, you can fix the issue and tick **Reset back to Queued** in the same window so it is immediately ready for your next batch upload.

### 4. Automatic Publishing Calendar Sync
- If a video is already linked to your **Publishing Calendar**, changing its title, channel, visibility, or scheduled publish time in the queue automatically updates the calendar entry too—no manual cleanup needed.

---

## Improvements & Safeguards
- **At-a-glance details in the side panel.** The **Upload Queue** right-hand panel now displays each video's **Playlists**, **Tags**, and **Thumbnail / Subtitle** status so you can double-check everything before clicking upload.
- **Protects videos that are already uploading or finished.** You cannot accidentally edit a video that is currently uploading or already completed. If a video already has a draft created on YouTube, its target channel is also locked to prevent mixing up channels.
- **Helpful built-in checks.** The editor warns you right away if a title is empty or too long, a thumbnail is over YouTube's 2 MB limit, a subtitle file is missing, or a scheduled publish time is too close to your Auto-Upload start time.
- **Simplified Chinese support.** Added clear Simplified Chinese wording for all new edit menus, tabs, buttons, and hints.

---

## Install or Upgrade
1. Make sure **Google Chrome** or **Microsoft Edge** is installed.
2. Download and run **`BatchPilot_v1.1.3_windows_x64_setup.exe`**.
3. Follow the installer prompts. If you already have BatchPilot installed, it upgrades in place and keeps all of your channels, settings, presets, and history.

---

---

# BatchPilot v1.1.3 发布说明

**适用平台：** Windows 10 / 11 (x64)  
**安装包：** `BatchPilot_v1.1.3_windows_x64_setup.exe`

v1.1.3 新增了 **Upload Queue（上传队列）编辑功能**。现在视频加入队列后、正式批量上传前，你可以随时直接修改任何信息——再也不用为了改个标题、换张封面或调整发布时间而删掉任务重新添加。

---

## 主要更新

### 一、在上传队列里直接编辑单条视频
- 发现标题打错字、封面选错或想临时调整发布时间？现在只要是**等待上传、上传失败、已取消或需要处理**的视频，都可以直接在 **Upload Queue** 里修改。
- 多种打开方式都很顺手：**双击**视频行、点击工具栏的 **Edit…**、点击右侧详情栏的 **Edit Details**，或者**右键 → Edit Task…**。
- 编辑窗口分成三个清晰的标签页：
  - **详情与元数据（Details & Metadata）：** 修改目标频道、标题（支持一键繁简转换）、简介（可直接套用已保存的简介模板）、标签（支持追加标签模板）、播放列表、受众设置（COPPA）以及 AI 生成/修改内容声明。
  - **封面与字幕（Media Assets）：** 预览、更换或清除自定义封面；开关 `.srt` 字幕、重新选择字幕文件和字幕语言，并可直接预览字幕内容。
  - **发布与排期（Publishing & Schedule）：** 随时切换 **私享 / 不公开 / 公开 / 定时发布**，修改发布日期、时间、时区、是否设为**首映（Premiere）**，以及手动确认或自动完成发布。

### 二、一次批量编辑多条视频
- 按住 `Ctrl` 或 `Shift` 选中两条及以上等待上传的视频，点击 **Batch Edit…**（或右键）即可批量修改。
- 每一项设置都有独立的勾选框，**只有你勾选的项目才会被修改**，未勾选的内容（以及每条视频各自的标题和封面）都会完整保留。
- 修改**标签**和**播放列表**时，可以自由选择**替换原有内容**还是**在原有基础上追加**。

### 三、失败任务修改后一键重新排队
- 编辑失败、已取消或需处理的视频时，可以在保存修改的同时勾选**重置为排队中（Queued）**，改完立刻就能重新参与批量上传。

### 四、与发布日历自动同步
- 如果队列里的视频已经出现在 **Publishing Calendar（发布日历）** 中，你在队列里修改标题、频道、可见性或定时发布时间后，日历上的对应记录会自动同步更新，两边始终保持一致。

---

## 体验优化与防误操作保护
- **右侧面板一眼看全关键信息。** Upload Queue 右侧详情栏新增了**播放列表（Playlists）**、**标签（Tags）**和**封面/字幕状态（Assets）**摘要，上传前核对更方便。
- **自动保护正在上传或已完成的视频。** 上传中或已经上传完成的视频不允许编辑，避免误操作；如果某个失败任务已经在 YouTube 后台生成了草稿，系统也会锁定目标频道，防止串台到别的频道。
- **贴心的实时提醒。** 标题为空或超长、封面超过 2 MB、字幕文件找不到、或者定时发布时间与自动上传时间太接近时，弹窗底部会直接用中文/英文提示你，避免传一半才报错。
- **完整简体中文支持。** 所有新增的编辑按钮、标签页、提示语都已补齐自然易懂的简体中文。

---

## 安装与升级
1. 请确保电脑上已安装 **Google Chrome** 或 **Microsoft Edge**。
2. 下载并运行 **`BatchPilot_v1.1.3_windows_x64_setup.exe`**。
3. 按提示完成安装即可。已安装旧版的用户会直接原地升级，所有频道、设置、模板和历史记录都会完整保留。
