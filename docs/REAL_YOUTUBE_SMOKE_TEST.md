# Real YouTube Studio Opt-In Smoke Test Procedure

Normal automated CI tests (`scripts/run_tests.ps1` and `scripts/run_tests.sh`) **never** connect to Google or upload real videos to YouTube. All automated browser verification runs against local Mock YouTube Studio HTML fixtures (`tests/fixtures/mock_youtube_studio/`).

When you are ready to run a controlled live smoke test against **your own explicitly authorized test YouTube channel**:

## 1. Prerequisites
1. Launch **YT Batch Studio** (`launch_yt_batch_studio.bat` on Windows or `launch_yt_batch_studio.command` on macOS).
2. Create or select your **Test Channel** in the **Channels** page.
3. Click **Open Browser (Login)** on that channel.
4. Sign in manually to Google and YouTube Studio in the visible Chromium window, completing any 2FA or security verification manually. Close the browser once YouTube Studio shows the intended channel.
5. Click **Verify Channel Identity** on that channel and confirm `Authenticated` status and the expected YouTube Channel ID (`UC...`).
6. Open **Upload Settings** and confirm `Confirmation Mode` is set to **Manual Confirmation** and `Default Visibility` is **Private**.

## 2. Running the Controlled Private Smoke Upload
Prepare a small test `.mp4` video (e.g., 5–10 seconds) and run:

### Windows (PowerShell)
```powershell
$env:YTBS_RUN_REAL_YOUTUBE_SMOKE = "1"
$env:YTBS_SMOKE_CHANNEL_ID = "<your-internal-channel-uuid>"
$env:YTBS_SMOKE_VIDEO_PATH = "C:\path\to\small_test.mp4"
$env:YTBS_SMOKE_DATA_DIR = "$env:LOCALAPPDATA\YTBatchStudio"
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml tests\smoke\test_real_youtube_smoke.py -v -s
```

### macOS
```bash
export YTBS_RUN_REAL_YOUTUBE_SMOKE=1
export YTBS_SMOKE_CHANNEL_ID="<your-internal-channel-uuid>"
export YTBS_SMOKE_VIDEO_PATH="$HOME/Movies/small_test.mp4"
export YTBS_SMOKE_DATA_DIR="$HOME/Library/Application Support/YTBatchStudio"
.venv/bin/python -m pytest -c workers/python/pyproject.toml tests/smoke/test_real_youtube_smoke.py -v -s
```

## 3. Expected Safe Behavior
- The browser remains visible (`headless=False`) so you can observe every action.
- If Google requests re-authentication, 2FA, or CAPTCHA, the worker pauses cleanly to `REQUIRES_ATTENTION` without bypassing any check.
- The upload uses **Private** visibility and pauses at `AWAITING_CONFIRMATION` so you can visually inspect Title, Description, Audience, and Visibility in YouTube Studio before clicking Save.
