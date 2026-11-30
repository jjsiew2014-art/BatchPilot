# Upload Workflow, Lifecycle Milestones & Verification — YT Batch Studio

## 1. End-to-End Pipeline Summary

```
Channel & Profile Setup ──▶ Video Import (SHA-256 + TXT + Thumbnail)
       │
       ▼
Description Studio (Template v2 / AI Generation ──▶ Explicit Approval)
       │
       ▼
Scheduler (Optional Calendar / Bulk Plan ──▶ execution_pending Dispatch)
       │
       ▼
Upload Task Queue (15-Stage State Machine + Per-Channel Concurrency Lock)
       │
       ▼
Playwright Chromium (Isolated Profile ──▶ Channel Identity Check ──▶ Studio Upload)
       │
       ▼
5-Axis Upload Verification Gate ──▶ Completed History & Audit Trail
```

---

## 2. 15-Stage Authoritative Upload Lifecycle (Rust Core)

Managed by `core/rust/src/upload/state_machine.rs`:

1. `queued` — Waiting in channel upload queue (respecting per-channel `upload_concurrency`).
2. `preparing` — Pre-flight checks: approved description check, thumbnail policy validation, local file existence & SHA-256 check, channel concurrency lock acquisition.
3. `browser_starting` — Launching persistent Chromium context locked strictly to the channel's `profile_dir`.
4. `authenticating` — Checking for Google Login / 2FA / CAPTCHA prompts (halts immediately to `requires_attention` if detected) and verifying live YouTube Studio Channel ID (`UC...`), handle, and name via `ChannelIdentityVerifier`. Mismatch aborts before any file selection (`CHANNEL_MISMATCH`).
5. `uploading` — Selecting file in YouTube Studio upload modal and monitoring honest upload progress (`progress_indeterminate = true` when Studio UI shows no numeric percentage).
6. `processing` — Capturing Studio Video ID / draft link and polling processing state. (When resuming a task with an existing `youtube_video_id`, stages 5–6 file re-upload are skipped and `ContentPage.open_draft_for_video` opens the existing draft instead.)
7. `details_saving` — Filling video title, approved per-(video, channel) description, audience setting (`made_for_kids` / `not_made_for_kids`), tags, and playlist.
8. `thumbnail_saving` — Uploading validated PNG/JPEG/WEBP thumbnail if attached/required.
9. `visibility_configuring` — Configuring `private`, `unlisted`, `public`, or `scheduled` publication date/time using single IANA-to-studio-local conversion (`convert_utc_to_studio_local_parts`, zero double-conversion).
10. `awaiting_confirmation` — Under default `MANUAL_CONFIRMATION`, pauses cleanly and awaits explicit user confirmation (`CONFIRM_UPLOAD_PUBLICATION`) before clicking Publish/Schedule. Channels with explicit `AUTOMATED_AFTER_EXPLICIT_OPT_IN` recorded timestamp may auto-confirm.
11. `verifying` — Running `UploadVerificationService` 5-axis check against observable Studio UI & Content list.
12. `completed` — Only reachable for real uploads after `verification_status == 'verified'`.
13. `failed` — Failure state recorded with error code/message and released lock.
14. `requires_attention` — Halted for user action (auth/2FA/CAPTCHA, channel mismatch, uncertain interruption, confirmation review, retry exhaustion).
15. `cancelled` — Explicitly cancelled by operator.

---

## 3. Seven Distinct Upload History Lifecycle Milestones

Upload History **never conflates** intermediate states with final verification completion. `GET_UPLOAD_STATUS` and the Upload History Inspector report seven distinct boolean milestones derived from real `upload_logs`, `upload_tasks`, and `upload_verifications` records:

1. `file_uploaded` — Reached upload completion / processing or confirmed by 5-axis `file_upload_verified`.
2. `video_processing_completed` — Video processing completed (`processing` succeeded into `details_saving`+) or `video_record_verified`.
3. `metadata_saved` — Title/description/details saved (`details_saving` -> `thumbnail_saving` / `visibility_configuring`+) or `metadata_verified`.
4. `visibility_configured` — Visibility and schedule controls configured in Studio or `visibility_verified`.
5. `video_published` — Final Save/Publish executed for non-scheduled visibility (`public` / `unlisted` / `private`) with completed/verifying confirmation.
6. `scheduled_publication_confirmed` — Final Save/Schedule confirmed for `scheduled` visibility (`schedule_verified` and `visibility == 'scheduled'`).
7. `final_verification_completed` — 5-axis `UploadVerificationService` verification persisted as `verified` (`verified_at` non-null).
