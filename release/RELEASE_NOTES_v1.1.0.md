# BatchPilot v1.1.0 Release Notes

**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.1.0_windows_x64_setup.exe`

v1.1.0 is a big update. YouTube Studio has changed how uploading works, so BatchPilot's upload engine has been rebuilt to follow it. The main upload page has also been redesigned from the ground up.

---

## 1. Core upgrade: a state-driven upload wizard (built for the new YouTube Studio)

**What changed.** YouTube Studio's upload dialog is no longer a fixed list of steps. Depending on your channel and video, it can show 4, 5 or 6 steps, and extra screens (such as Monetization or Ad suitability) can appear or disappear. The old BatchPilot clicked through the screens in a fixed order, so a new or missing screen could stop the upload.

**How it works now.** BatchPilot no longer assumes which screen comes next. After every click it **reads which step YouTube is actually showing**, then does the right thing for that step:

| Studio step | What BatchPilot does |
| :--- | :--- |
| Details | Fills in title, description, thumbnail, playlists, audience, tags and subtitles |
| Monetization / Ad suitability | Handles the screen if it appears, skips it if it doesn't |
| Video elements | Handles it if shown |
| Checks | Waits for it and moves on |
| Visibility | Sets Private / Unlisted / Public or the schedule date and time |

**Why it matters**
- Uploads keep working when YouTube adds, removes or reorders a step.
- Fewer stuck or failed uploads caused by an unexpected screen.
- If YouTube shows a blocking pop-up while it checks your video, BatchPilot deals with it instead of stopping.

**New feature: Altered content (AI disclosure).** In **Prepare → More Settings** you can now choose how to answer YouTube's "altered content" question for every video: *Leave as default*, *No*, or *Yes*. The database is upgraded automatically (migration 18) and your existing data is kept.

---

## 2. Batch Upload: a new look and three clear steps

**What changed.** **Quick Upload** is now called **Batch Upload**. The whole page has been redesigned to look and work like uploading in **YouTube Studio**, so you can start using it right away. It is split into three steps: **Prepare → Visibility → Publish**.

**New design**
- Clean cards, clear headings and one main action per screen, so it's obvious where to start.
- A step bar at the top shows where you are.
- Light and Dark themes use the same colors and spacing on every page.
- Information is shown in the language you choose (English or Simplified Chinese).

### Step 1 · Prepare
- **Video Source and Channel side by side.** Scan a folder and see counts for videos, duplicates, warnings, thumbnails, `.txt` files and `.srt` files at a glance.
- **Media Queue.** Switch between **list** and **grid** view, search, filter and sort. Size and Duration now have their own columns, and the **⋮** menu is centered.
- **Batch Settings in six tiles:** Description, Playlist, Tags, Audience, Subtitles and More Settings. Click a tile to open its options just below. A tile shows a small badge when some videos have their own custom settings.
- **Video Inspector.** Click a video to see and edit its details. It now includes a **video preview** with a play button (it does not start playing by itself), plus tabs for Details, Thumbnail, Subtitles and More. **Reset to Batch** returns a video to the shared settings.
- **Batch Rename** has a new design that matches the page, with a live preview of the new titles. Your files on disk are never renamed.
- **Inter-video cooldown** moved here, into **More Settings**, since it belongs with upload settings.

### Step 2 · Visibility
- Choose **Private**, **Unlisted**, **Public** or **Schedule**. Private, Unlisted and Public upload right away and show a simple checklist.
- Choosing **Schedule** reveals all scheduling options in one place: date, time, time zone, gap between videos, daily limit, daily time window and **Set as Premiere**.
- **Monthly calendar (view only).** With Schedule selected, a calendar shows videos you have already published or scheduled, so you can avoid clashes. It's only for looking; use the Publishing Calendar to make changes.
- A **Schedule Preview** table shows each video's date and time before you confirm.

### Step 3 · Publish
- **Batch Upload Progress.** A big progress ring, a progress bar, elapsed time, and counts for Total, Completed, Uploading, Pending and Failed.
- **Current Upload.** The video being uploaded right now, with its thumbnail, size, length and progress.
- **Upload Queue.** Every video in the batch with thumbnail, title, progress, status and a YouTube link. Separate **Pause**, **Resume** and **Stop Upload** buttons, plus a status filter.
- **Live Activity.** A timeline of what is happening, with a **View All** link to your history.
- **YouTube links.** **Click** a blue link to open the video in your default browser. **Right-click** a row for **Copy YouTube URL** or **Open in Default Browser**.
- The **Upload Summary** bar at the bottom is still there.

All existing features are kept.

---

## 3. New: Tutorial guide
- The first time you open BatchPilot, it goes straight to Batch Upload and starts a **7-step guided tour** that highlights each part of the page. Short, plain-language tips explain what to do.
- You can **skip** at any time. Once you finish or skip, BatchPilot opens normally next time.
- Want to see it again? Click **Tutorial** at the top right of the page.
- The tour adjusts to any window size, so the highlight always fits on screen.

---

## 4. Fixed: lag when switching Appearance
Switching between Light and Dark used to freeze the app for a moment. Theme changes are now **instant**, and the sidebar looks correct from the very first launch.

## 5. Fixed: display problems in Light mode
- Parts of pages (for example the Publishing Calendar) that stayed dark in Light mode now follow the theme.
- Buttons with dark blue backgrounds that made text hard to read are fixed.
- Icons that stayed black in Light mode are now the right color.

---

---

# BatchPilot v1.1.0 发布说明

**适用平台：** Windows 10 / 11 (x64)  
**安装包：** `BatchPilot_v1.1.0_windows_x64_setup.exe`

v1.1.0 是一次大更新。YouTube Studio 修改了上传流程，因此我们重写了 BatchPilot 的上传引擎来适配新流程，同时从头重新设计了主要的上传页面。

---

## 一、核心架构升级：状态驱动的向导步骤机（适配新版 YouTube Studio）

**改了什么。** YouTube Studio 的上传弹窗不再是固定的步骤列表。根据频道和视频不同，它可能有 4、5 或 6 个步骤，「营利」「广告适宜性」等页面也可能出现或消失。旧版 BatchPilot 按固定顺序点击，一旦出现新页面或少了一页，上传就可能卡住。

**现在怎么做。** BatchPilot 不再预设下一步是什么。每点击一次后，它都会**读取 YouTube 当前真正显示的是哪一步**，再做对应的事情：

| Studio 步骤 | BatchPilot 的处理 |
| :--- | :--- |
| 详细信息 | 填写标题、说明、缩略图、播放列表、受众、标签和字幕 |
| 营利 / 广告适宜性 | 出现就处理，没出现就跳过 |
| 视频元素 | 出现就处理 |
| 检查 | 等待完成后继续 |
| 公开范围 | 设置私享 / 不公开列出 / 公开，或排期的日期和时间 |

**带来的好处**
- YouTube 增加、删除或调整步骤时，上传依然能顺利完成。
- 因为遇到意外页面而卡住或失败的情况大幅减少。
- YouTube 在检查视频时弹出拦截提示，BatchPilot 会自动处理，不会中断。

**新增功能：「经过修改的内容」（AI 内容声明）。** 在 **Prepare → More Settings** 中，现在可以统一设置每个视频对 YouTube「经过修改的内容」问题的回答：*保持默认*、*否*、*是*。数据库会自动升级（迁移 18），原有数据全部保留。

---

## 二、Batch Upload（原 Quick Upload）：全新设计语言 + 三大板块

**改了什么。** **Quick Upload** 现在改名为 **Batch Upload**。整个页面重新设计，外观和使用方式都参考 **YouTube Studio**，让你一上手就会用。页面分为三大板块：**Prepare（准备）→ Visibility（可见性）→ Publish（发布）**。

**新设计语言**
- 清爽的卡片、清晰的标题，每个界面只突出一个主要操作，一眼就知道从哪里开始。
- 顶部有步骤条，随时知道自己在哪一步。
- 浅色和深色主题在所有页面使用统一的颜色和间距。
- 支持英文和简体中文显示。

### 第 1 步 · Prepare（准备）
- **视频来源与频道并排显示。** 扫描文件夹后，视频、重复、警告、缩略图、`.txt`、`.srt` 的数量一目了然。
- **Media Queue（媒体队列）。** 可切换**列表**和**网格**视图，支持搜索、筛选和排序。「大小」和「时长」各有独立一列，**⋮** 菜单已居中。
- **Batch Settings（批量设置）分为六个磁贴：** 说明、播放列表、标签、受众、字幕、更多设置。点击磁贴，选项会在下方展开。如果有视频使用了自己的设置，磁贴上会显示小标记。
- **Video Inspector（视频检查器）。** 点选视频即可查看和修改详情。新增**视频预览**和播放按钮（不会自动播放），并有「详情 / 缩略图 / 字幕 / 更多」标签页。点击 **Reset to Batch** 可让该视频恢复使用统一设置。
- **Batch Rename（批量重命名）** 换了与整个页面一致的新设计，并可实时预览新标题。不会修改硬盘上的文件名。
- **视频间冷却时间**移到了 **More Settings** 中，和其他上传设置放在一起。

### 第 2 步 · Visibility（可见性）
- 可选择 **Private（私享）**、**Unlisted（不公开列出）**、**Public（公开）** 或 **Schedule（排期）**。前三项会立即上传，并显示一份简单的核对清单。
- 选择 **Schedule** 后，所有排期选项集中在一处：日期、时间、时区、视频间隔、每日上限、每日时间段，以及 **Set as Premiere（设为首播）**。
- **月历（仅供查看）。** 选择排期时会显示月历，列出你已发布或已排期的视频，方便避开冲突。它只用来查看；如需修改请到 Publishing Calendar。
- **Schedule Preview（排期预览）** 表格会在你确认前显示每个视频的日期和时间。

### 第 3 步 · Publish（发布）
- **Batch Upload Progress（批量上传进度）。** 大圆环进度、进度条、已用时间，以及总计、已完成、上传中、等待中、失败的数量。
- **Current Upload（当前上传）。** 显示正在上传的视频，包括缩略图、大小、时长和进度。
- **Upload Queue（上传队列）。** 显示批次内每个视频的缩略图、标题、进度、状态和 YouTube 链接。**Pause（暂停）**、**Resume（继续）**、**Stop Upload（停止上传）** 各有独立按钮，并可按状态筛选。
- **Live Activity（实时动态）。** 用时间线显示正在发生的事情，并有 **View All** 链接前往历史记录。
- **YouTube 链接。** **点击**蓝色链接，用系统默认浏览器打开视频；在某一行**右键**可选择 **Copy YouTube URL（复制链接）** 或 **Open in Default Browser（用默认浏览器打开）**。
- 底部的 **Upload Summary（上传汇总）** 栏依然保留。

所有原有功能均保持不变。

---

## 三、新增：Tutorial 引导系统
- 第一次打开 BatchPilot 时，会直接进入 Batch Upload，并开始**共 7 步的引导**，逐一高亮页面上的各个区域，用简短易懂的话告诉你该怎么做。
- 随时可以**跳过**。完成或跳过后，下次启动就会正常打开。
- 想再看一遍？点击页面右上角的 **Tutorial** 即可。
- 引导会适应任意窗口大小，高亮框始终完整显示。

---

## 四、修复：切换 Appearance（外观）时卡顿
以前在浅色和深色之间切换时，软件会短暂卡住。现在切换**瞬间完成**，并且首次启动时左侧栏就能正确显示。

## 五、修复：Light mode（浅色模式）下的显示问题
- 一些页面（例如 Publishing Calendar）在浅色模式下仍显示为深色，现已跟随主题。
- 深蓝色背景按钮导致文字难以看清的问题已修复。
- 浅色模式下仍显示为黑色的图标已改为正确的颜色。

---

## Installation / Upgrade (Windows 10 / 11 x64) | 安装与升级
1. Make sure **Google Chrome** or **Microsoft Edge** is installed. / 请确保已安装 **Google Chrome** 或 **Microsoft Edge**。
2. Download and run **`BatchPilot_v1.1.0_windows_x64_setup.exe`**. / 下载并运行 **`BatchPilot_v1.1.0_windows_x64_setup.exe`**。
3. Follow the installer prompts. Upgrades happen in place, and your settings, channels and data are kept. / 按安装向导完成安装或原地升级，现有设置、频道和数据都会保留。
