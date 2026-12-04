# BatchPilot v1.0.2 Release Notes

**Release Date:** 2026-12-04  
**Target Platform:** Windows 10 / 11 (x64)  
**Installer:** `BatchPilot_v1.0.2_setup.exe`

---

## What's Fixed

**BatchPilot v1.0.2** resolves four critical reliability issues affecting scheduled publishing accuracy, YouTube Studio post-schedule modals, Publishing Calendar completeness, and Windows taskbar icon rendering.

### 1. Fixed Scheduled Date/Time Mismatch Between BatchPilot and YouTube Studio (Playwright)
- **Eliminated Date Picker Race & Trigger Mismatch**: Removed `#datepicker-trigger` from `schedule_date_input` and updated `VisibilityPage.set_schedule_local` to wait for `ytcp-date-picker input` to become visible before typing, preventing silent date-fill failures.
- **Multi-Locale Date/Time Parsing & Readback Verification**: Added full support for English (`5 Dec 2026`, `Dec 5, 2026`), CJK (`2026年12月5日`, `上午/下午`), `YYYY/M/D`, `DD.MM.YYYY`, and `DD/MM/YYYY` vs `MM/DD/YYYY` formats. Time selection now clicks matching 15-minute dropdown items directly (preventing `Enter` from reverting to `12:00 AM`) and performs strict readback verification on both date and time inputs.
- **Browser Timezone Synchronization**: When reusing an open browser context across tasks with different `scheduled_timezone` values, `BrowserManager.open_channel_context` now reopens the context with the target `timezone_id`, and `YouTubeStudioUploadService` probes the live page's `Intl.DateTimeFormat().resolvedOptions().timeZone` before configuring schedule inputs. Added `Asia/Shanghai` to Quick Upload's common timezone list.

### 2. Fixed Playwright Hanging on `"We're still checking your content"` (`Got it`) Modal After Scheduling
- **Automatic `"Got it"` Confirmation**: When scheduling a video that is still undergoing HD processing or initial checks, YouTube Studio frequently displays a blocking `"We're still checking your content"` modal over the open `ytcp-uploads-dialog` with a **`Got it`** button.
- **Zero-Hang Batch Continuation**: Updated `VisibilityPage.click_done_or_publish`, `BaseStudioPage.is_uploads_dialog_open`, and `StudioHomePage.dismiss_post_publish_dialogs` to detect this modal (in English and Chinese locales), click **`Got it`** (`知道了` / `我知道了` / `了解`) without ever pressing `Escape` (which would revert the upload to Draft), and continue smoothly to the next video in the batch.

### 3. Fixed Direct Publish (`public` / `unlisted` / `private`) Missing from Publishing Calendar
- **Full Calendar Tracking for Non-Scheduled Uploads**: Previously, only `scheduled` uploads created `scheduled_publications` records. Added `create_immediate_publication` (`publishing_mode = 'immediate_handoff'`) in Rust Core so `public`, `unlisted`, and `private` direct-publish uploads are recorded in Publishing Calendar upon submission/verification and automatically transition to `handed_off` upon completion.

### 4. Fixed Windows Taskbar Icon Not Displaying on Other Machines
- **64-bit Win32 Handle Safety & Class Icon Binding**: Added explicit `ctypes.wintypes` 64-bit signatures (`HWND`, `HANDLE`, `WPARAM`, `LPARAM`) for `LoadImageW`, `SendMessageW`, and `SetClassLongPtrW` to prevent 32-bit handle truncation on 64-bit Windows, bound both `WM_SETICON` and window class icons (`GCLP_HICON` / `GCLP_HICONSM`), added `QIcon.availableSizes()` PNG fallback, and registered the `.ico` asset in Windows `AppUserModelId`.

---

## Installation / Upgrade (Windows 10 / 11 x64)
1. Ensure **Google Chrome** or **Microsoft Edge** is installed.
2. Download and run **`BatchPilot_v1.0.2_setup.exe`**.
3. Follow the installer prompts to install or upgrade in-place (existing settings, channels, and database under `%LOCALAPPDATA%\YTBatchStudio\` are preserved).
