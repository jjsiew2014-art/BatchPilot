# Upload Recovery Center & Resilience Guide — YT Batch Studio

## 1. Safety Principles & Duplicate-Upload Guard

YouTube Studio uploads involve real remote state on YouTube servers. To prevent accidental duplicate uploads when network drops, browser crashes, or forced shutdowns occur, Rust Core + Python Workers enforce strict recovery invariants:

1. **Authoritative Stage Checkpoints:** Every transition across the 15-stage lifecycle is recorded in `upload_tasks`, `upload_sessions`, and `upload_logs` before advancing.
2. **Startup Crash Cleanup:** On every launch, `Database::recover_interrupted_uploads_on_startup()` scans active/locked tasks, clears stale `lock_owner` values, closes interrupted sessions, sets interrupted tasks reaching remote stages to `requires_attention` (`recovery_status = 'interrupted'`), and logs a `startup_scan` record in `recovery_events`.
3. **Never Identify Remote Videos by Filename Alone:** `UploadRecoveryService.inspect_remote_content()` matches primarily by verified YouTube Video ID. Title-only matches without a recorded Video ID are explicitly flagged `uncertain_remote_match = true`, `requires_manual_attention = true`, and `safe_to_fresh_upload = false`.
4. **Blind Retry Prohibition:** If a task reached `uploading` or later (determined across both `upload_attempts.ended_stage` and `upload_logs` state history) without a confirmed `youtube_video_id`, Rust Core returns `CONFLICT` on blind `retry` until an operator or remote check establishes remote status.
5. **Bounded Exponential Backoff:** Transient failures (`NETWORK_ERROR`, `DNS_ERROR`, `TIMEOUT`, `HIGH_LATENCY`, `BROWSER_CRASHED`, `WORKER_CRASHED`, `APP_INTERRUPTED`) compute `backoff_seconds = min(30 * 2^retry_count, 3600)` up to `max_retries` (default `3`). Once exhausted, automatic retry is blocked until manual review.

---

## 2. Recovery Categories

The **Recovery Center** page filters tasks across six mutually exclusive categories:

- **Interrupted:** Tasks interrupted mid-execution by app/core/worker crash or shutdown (`recovery_status = 'interrupted'`).
- **Failed:** Tasks that hit a failure state beyond automatic bounded retries.
- **Uncertain Remote:** Tasks stopped at `uploading` or later without a confirmed `youtube_video_id` or with an ambiguous title match.
- **Recoverable:** Tasks eligible for safe retry (failed pre-upload within retry budget) or safe resume (confirmed `youtube_video_id` draft present).
- **Requires Manual Attention:** Tasks missing local files, failing SHA-256 verification, missing/unisolated browser profiles, channel identity mismatches, or exhausted retries.
- **Recovered:** Tasks successfully recovered through `retry`, `resume`, `verify_again`, or `resolve_manual` + verification.

---

## 3. 12-Step Recovery Diagnostic (`RUN_RECOVERY_DIAGNOSTIC`)

When inspecting an incomplete task (`Inspect` or `Check Remote Studio`):
1. Retrieve task record and latest upload session (`upload_tasks`, `upload_sessions`).
2. Inspect prior `upload_attempts` and `upload_logs` to determine `may_have_remote_upload`.
3. Verify local video file exists on disk.
4. Recompute **streaming SHA-256** and verify exact match with `videos.sha256` (detects file tampering or post-import replacement).
5. Verify target channel exists and is enabled.
6. Verify channel Browser Profile exists and is isolated (not shared with any other channel).
7. Read recorded `youtube_video_id` / `youtube_video_url`.
8. Optionally launch channel Browser Profile via `UploadRecoveryService.inspect_remote_content()` to check YouTube Studio Content by Video ID.
9. Classify recommendation:
   - `resume_existing_video_id` — Local file + SHA-256 + channel + profile verified AND remote Video ID confirmed -> resume metadata/visibility/verification without re-uploading file.
   - `safe_fresh_retry` — Interrupted/failed *before* file selection (no remote draft possible) and within `max_retries` -> safe to retry from start.
   - `inspect_remote_studio_required` — Uncertain remote state without confirmed Video ID -> requires manual inspection before deciding.
   - `requires_manual_attention` — Missing file, SHA-256 mismatch, disabled channel/invalid profile, or retry limit exhausted.
10. Persist `recovery_events` diagnostic audit entry and update `next_retry_at` / `last_recovery_decision`.
11. If manual attention is required, emit `UPLOAD_REQUIRES_ATTENTION` notification.

---

## 4. Available Operator Actions (`EXECUTE_RECOVERY_ACTION`)

| Action | Behavior & Guards |
| :--- | :--- |
| **Retry** | Re-queues task (`queued`) and increments `retry_count`. Blocked if local file/SHA-256 fails, retries exhausted, or uncertain remote without confirmation/Video ID. |
| **Resume** | Re-queues task preserving existing `youtube_video_id`. Skips video file upload and navigates directly to edit the remote Studio draft/video (`open_draft_for_video`). |
| **Verify Again** | Moves task directly to `verifying` when upload/publish already finished or was interrupted prior to final verification. Never re-uploads the file. |
| **Resolve Manually** | Supply an observed YouTube Video ID (marks verified/completed with audit trail) or explicitly confirm clean remote Studio (`remote_check_confirmed=true`) to re-queue cleanly. |
| **Cancel Recovery** | Marks task `cancelled` (`recovery_status = 'cancelled'`) with persisted reason. |
| **View Logs / Screenshots** | Inspects `upload_logs` transitions and safe diagnostic screenshots (`upload_artifacts`) stored locally. |
