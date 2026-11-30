"""Local statistics report exporter supporting CSV, JSON, HTML, and Phase 2 PDF interface."""

from __future__ import annotations

import csv
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class UnsupportedReportFormatError(Exception):
    """Raised when a requested export format is unsupported or not configured yet."""


class ReportExportResult(BaseModel):
    report_type: str
    format: str
    file_path: str
    summary_json: str
    created_at: str


class ReportExporter:
    """Exports real local Rust Core statistics to CSV, JSON, and HTML files inside `reports/`."""

    def __init__(self, reports_dir: Path | str) -> None:
        self._reports_dir = Path(reports_dir)
        self._reports_dir.mkdir(parents=True, exist_ok=True)

    def export(
        self,
        summary: dict[str, Any],
        fmt: str,
        report_type: str = "task_summary",
    ) -> ReportExportResult:
        fmt_clean = fmt.strip().lower()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary_json = json.dumps(summary, ensure_ascii=False, indent=2)

        if fmt_clean == "json":
            target = self._reports_dir / f"{report_type}_{stamp}.json"
            target.write_text(summary_json, encoding="utf-8")
        elif fmt_clean == "csv":
            target = self._reports_dir / f"{report_type}_{stamp}.csv"
            self._write_csv(target, summary)
        elif fmt_clean == "html":
            target = self._reports_dir / f"{report_type}_{stamp}.html"
            self._write_html(target, summary, report_type)
        elif fmt_clean == "pdf":
            raise UnsupportedReportFormatError(
                "PDF export backend is reserved for a future phase (use CSV, JSON, or HTML)."
            )
        else:
            raise UnsupportedReportFormatError(f"Unsupported report format: {fmt}")

        return ReportExportResult(
            report_type=report_type,
            format=fmt_clean,
            file_path=str(target.resolve()),
            summary_json=summary_json,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def export_schedule_report(
        self,
        summary: dict[str, Any],
        fmt: str,
        report_type: str = "schedule_summary",
    ) -> ReportExportResult:
        """Export Phase 3 Scheduling & Publishing Planner report to CSV, JSON, or HTML."""
        fmt_clean = fmt.strip().lower()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary_json = json.dumps(summary, ensure_ascii=False, indent=2)

        if fmt_clean == "json":
            target = self._reports_dir / f"{report_type}_{stamp}.json"
            target.write_text(summary_json, encoding="utf-8")
        elif fmt_clean == "csv":
            target = self._reports_dir / f"{report_type}_{stamp}.csv"
            self._write_schedule_csv(target, summary)
        elif fmt_clean == "html":
            target = self._reports_dir / f"{report_type}_{stamp}.html"
            self._write_schedule_html(target, summary, report_type)
        else:
            raise UnsupportedReportFormatError(f"Unsupported schedule report format: {fmt}")

        return ReportExportResult(
            report_type=report_type,
            format=fmt_clean,
            file_path=str(target.resolve()),
            summary_json=summary_json,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def _write_schedule_csv(self, target: Path, summary: dict[str, Any]) -> None:
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Schedule Metric", "Value"])
            for key in (
                "generated_at",
                "total_publications",
                "upcoming_count",
                "ready_count",
                "execution_pending_count",
                "requires_attention_count",
                "paused_count",
                "cancelled_count",
                "unresolved_conflicts",
                "failed_validations",
            ):
                writer.writerow([key, summary.get(key, 0)])

            writer.writerow([])
            writer.writerow(["Channel Schedule Breakdown"])
            writer.writerow(["channel_id", "channel_name", "total", "scheduled", "ready", "attention", "cancelled"])
            for row in summary.get("by_channel") or []:
                writer.writerow([
                    row.get("channel_id", ""),
                    row.get("channel_name", ""),
                    row.get("total", 0),
                    row.get("scheduled", 0),
                    row.get("ready", 0),
                    row.get("attention", 0),
                    row.get("cancelled", 0),
                ])

            for section_title, key in (
                ("Daily Schedule Volume", "by_day"),
                ("Weekly Schedule Volume", "by_week"),
                ("Monthly Schedule Volume", "by_month"),
            ):
                writer.writerow([])
                writer.writerow([section_title])
                writer.writerow(["bucket", "count"])
                for item in summary.get(key) or []:
                    writer.writerow([item.get("bucket", ""), item.get("count", 0)])

            writer.writerow([])
            writer.writerow(["Upcoming Publications"])
            writer.writerow([
                "id", "channel_name", "video_filename", "title",
                "intended_local_datetime", "scheduled_at_utc", "timezone",
                "status", "validation_status", "description_status",
            ])
            for pub in summary.get("upcoming") or []:
                writer.writerow([
                    pub.get("id", ""),
                    pub.get("channel_name", ""),
                    pub.get("video_filename", ""),
                    pub.get("title", ""),
                    pub.get("intended_local_datetime", ""),
                    pub.get("scheduled_at_utc", ""),
                    pub.get("timezone", ""),
                    pub.get("status", ""),
                    pub.get("validation_status", ""),
                    pub.get("description_status", ""),
                ])

            writer.writerow([])
            writer.writerow(["Unresolved Conflicts"])
            writer.writerow(["id", "publication_id", "conflict_code", "severity", "message", "suggested_resolution"])
            for c in summary.get("conflicts") or []:
                writer.writerow([
                    c.get("id", ""),
                    c.get("publication_id", ""),
                    c.get("conflict_code", ""),
                    c.get("severity", ""),
                    c.get("message", ""),
                    c.get("suggested_resolution", ""),
                ])

    def _write_schedule_html(self, target: Path, summary: dict[str, Any], report_type: str) -> None:
        ch_rows = "\n".join(
            f"<tr><td>{html.escape(str(c.get('channel_name', '')))}</td>"
            f"<td>{int(c.get('total', 0))}</td>"
            f"<td>{int(c.get('scheduled', 0))}</td>"
            f"<td>{int(c.get('ready', 0))}</td>"
            f"<td>{int(c.get('attention', 0))}</td>"
            f"<td>{int(c.get('cancelled', 0))}</td></tr>"
            for c in (summary.get("by_channel") or [])
        )
        up_rows = "\n".join(
            f"<tr><td>{html.escape(str(p.get('intended_local_datetime', '')))} ({html.escape(str(p.get('timezone', '')))})</td>"
            f"<td>{html.escape(str(p.get('channel_name', '')))}</td>"
            f"<td>{html.escape(str(p.get('title', '') or p.get('video_filename', '')))}</td>"
            f"<td>{html.escape(str(p.get('status', '')))}</td>"
            f"<td>{html.escape(str(p.get('validation_status', '')))}</td></tr>"
            for p in (summary.get("upcoming") or [])
        )
        conf_rows = "\n".join(
            f"<tr><td>{html.escape(str(c.get('conflict_code', '')))}</td>"
            f"<td>{html.escape(str(c.get('severity', '')))}</td>"
            f"<td>{html.escape(str(c.get('message', '')))}</td></tr>"
            for c in (summary.get("conflicts") or [])
        )
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>BatchPilot Schedule Report — {html.escape(report_type)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f1117; color: #e6e8ef; margin: 32px; }}
    h1, h2 {{ color: #ffffff; }}
    .banner {{ background: #1e293b; border-left: 4px solid #3b82f6; padding: 12px 16px; margin-bottom: 24px; border-radius: 6px; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr)); gap: 12px; margin-bottom: 24px; }}
    .card {{ background: #171a23; border: 1px solid #2a2f3e; border-radius: 8px; padding: 14px; }}
    .label {{ font-size: 12px; color: #94a3b8; text-transform: uppercase; }}
    .val {{ font-size: 24px; font-weight: 700; margin-top: 6px; }}
    table {{ width: 100%; border-collapse: collapse; background: #171a23; border: 1px solid #2a2f3e; margin-bottom: 24px; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid #2a2f3e; text-align: left; }}
    th {{ background: #1f2432; color: #cbd5e1; }}
  </style>
</head>
<body>
  <h1>BatchPilot — Publishing Schedule Report</h1>
  <p>Generated at: {html.escape(str(summary.get('generated_at', '')))}</p>
  <div class="banner">Local Scheduling Notice: Local scheduled tasks require BatchPilot to be running and the computer powered on and awake. Due tasks transition to <code>execution_pending</code> for Upload Queue dispatch; closed applications cannot monitor folders or run background uploads.</div>
  <div class="grid">
    <div class="card"><div class="label">Total Scheduled</div><div class="val">{int(summary.get('total_publications', 0))}</div></div>
    <div class="card"><div class="label">Upcoming</div><div class="val">{int(summary.get('upcoming_count', 0))}</div></div>
    <div class="card"><div class="label">Execution Pending</div><div class="val">{int(summary.get('execution_pending_count', 0))}</div></div>
    <div class="card"><div class="label">Requires Attention</div><div class="val">{int(summary.get('requires_attention_count', 0))}</div></div>
  </div>
  <h2>Channel Schedule Summary</h2>
  <table>
    <thead><tr><th>Channel</th><th>Total</th><th>Scheduled</th><th>Ready</th><th>Attention</th><th>Cancelled</th></tr></thead>
    <tbody>{ch_rows or '<tr><td colspan="6">No scheduled channels.</td></tr>'}</tbody>
  </table>
  <h2>Upcoming Publications</h2>
  <table>
    <thead><tr><th>Local Time</th><th>Channel</th><th>Title / Video</th><th>Status</th><th>Validation</th></tr></thead>
    <tbody>{up_rows or '<tr><td colspan="5">No upcoming publications.</td></tr>'}</tbody>
  </table>
  <h2>Unresolved Conflicts ({int(summary.get('unresolved_conflicts', 0))})</h2>
  <table>
    <thead><tr><th>Type</th><th>Severity</th><th>Message</th></tr></thead>
    <tbody>{conf_rows or '<tr><td colspan="3">No unresolved conflicts.</td></tr>'}</tbody>
  </table>
</body>
</html>
"""
        target.write_text(doc, encoding="utf-8")

    def _write_csv(self, target: Path, summary: dict[str, Any]) -> None:
        rows = summary.get("by_channel") or []
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Metric", "Value"])
            for key in (
                "generated_at",
                "total_videos",
                "total_channels",
                "total_tasks",
                "simulated_tasks",
                "completed_tasks",
                "failed_tasks",
                "pending_tasks",
                "scheduled_tasks",
                "cancelled_tasks",
                "captions_matched",
                "captions_missing",
                "captions_orphan",
            ):
                writer.writerow([key, summary.get(key, 0)])

            writer.writerow([])
            writer.writerow(
                [
                    "channel_id",
                    "channel_name",
                    "total_tasks",
                    "completed_tasks",
                    "failed_tasks",
                    "pending_tasks",
                    "simulated_tasks",
                ]
            )
            for row in rows:
                writer.writerow(
                    [
                        row.get("channel_id", ""),
                        row.get("channel_name", ""),
                        row.get("total_tasks", 0),
                        row.get("completed_tasks", 0),
                        row.get("failed_tasks", 0),
                        row.get("pending_tasks", 0),
                        row.get("simulated_tasks", 0),
                    ]
                )

    def _write_html(self, target: Path, summary: dict[str, Any], report_type: str) -> None:
        channels = summary.get("by_channel") or []
        channel_rows = "\n".join(
            f"<tr>"
            f"<td>{html.escape(str(c.get('channel_name', '')))}</td>"
            f"<td>{int(c.get('total_tasks', 0))}</td>"
            f"<td>{int(c.get('completed_tasks', 0))}</td>"
            f"<td>{int(c.get('failed_tasks', 0))}</td>"
            f"<td>{int(c.get('pending_tasks', 0))}</td>"
            f"<td>{int(c.get('simulated_tasks', 0))}</td>"
            f"</tr>"
            for c in channels
        )
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>BatchPilot Report — {html.escape(report_type)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f1117; color: #e6e8ef; margin: 32px; }}
    h1, h2 {{ color: #ffffff; }}
    .banner {{ background: #1e293b; border-left: 4px solid #f59e0b; padding: 12px 16px; margin-bottom: 24px; border-radius: 6px; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr)); gap: 12px; margin-bottom: 24px; }}
    .card {{ background: #171a23; border: 1px solid #2a2f3e; border-radius: 8px; padding: 14px; }}
    .label {{ font-size: 12px; color: #94a3b8; text-transform: uppercase; }}
    .val {{ font-size: 24px; font-weight: 700; margin-top: 6px; }}
    table {{ width: 100%; border-collapse: collapse; background: #171a23; border: 1px solid #2a2f3e; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid #2a2f3e; text-align: left; }}
    th {{ background: #1f2432; color: #cbd5e1; }}
  </style>
</head>
<body>
  <h1>BatchPilot — Local Report</h1>
  <p>Generated at: {html.escape(str(summary.get('generated_at', '')))}</p>
  <div class="banner">Operational Notice: Tasks marked Simulated are Mock Upload Adapter runs rather than live YouTube uploads.</div>
  <div class="grid">
    <div class="card"><div class="label">Total Videos</div><div class="val">{int(summary.get('total_videos', 0))}</div></div>
    <div class="card"><div class="label">Total Channels</div><div class="val">{int(summary.get('total_channels', 0))}</div></div>
    <div class="card"><div class="label">Completed Tasks</div><div class="val">{int(summary.get('completed_tasks', 0))}</div></div>
    <div class="card"><div class="label">Simulated Tasks</div><div class="val">{int(summary.get('simulated_tasks', 0))}</div></div>
  </div>
  <h2>Channel Breakdown</h2>
  <table>
    <thead><tr><th>Channel</th><th>Total</th><th>Completed</th><th>Failed</th><th>Pending</th><th>Simulated</th></tr></thead>
    <tbody>{channel_rows or '<tr><td colspan="6">No channels recorded.</td></tr>'}</tbody>
  </table>
</body>
</html>
"""
        target.write_text(doc, encoding="utf-8")

    def export_upload_report(
        self,
        summary: dict[str, Any],
        fmt: str,
        report_type: str = "upload_summary",
    ) -> ReportExportResult:
        """Export Phase 4 Upload Automation & History report to CSV, JSON, or HTML."""
        fmt_clean = fmt.strip().lower()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary_json = json.dumps(summary, ensure_ascii=False, indent=2)

        if fmt_clean == "json":
            target = self._reports_dir / f"{report_type}_{stamp}.json"
            target.write_text(summary_json, encoding="utf-8")
        elif fmt_clean == "csv":
            target = self._reports_dir / f"{report_type}_{stamp}.csv"
            self._write_upload_csv(target, summary)
        elif fmt_clean == "html":
            target = self._reports_dir / f"{report_type}_{stamp}.html"
            self._write_upload_html(target, summary, report_type)
        else:
            raise UnsupportedReportFormatError(f"Unsupported upload report format: {fmt}")

        return ReportExportResult(
            report_type=report_type,
            format=fmt_clean,
            file_path=str(target.resolve()),
            summary_json=summary_json,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def _write_upload_csv(self, target: Path, summary: dict[str, Any]) -> None:
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Upload Metric", "Value"])
            for key in (
                "generated_at",
                "total_uploads",
                "real_uploads",
                "simulated_uploads",
                "completed_verified",
                "scheduled_verified",
                "failed_uploads",
                "requires_attention",
                "cancelled_uploads",
                "total_retries",
            ):
                writer.writerow([key, summary.get(key, 0)])

            writer.writerow([])
            writer.writerow(["Per-Channel Upload Summary"])
            writer.writerow(["channel_id", "channel_name", "total", "completed", "scheduled", "failed", "attention", "retries"])
            for row in summary.get("by_channel") or []:
                writer.writerow([
                    row.get("channel_id", ""),
                    row.get("channel_name", ""),
                    row.get("total", 0),
                    row.get("completed", 0),
                    row.get("scheduled", 0),
                    row.get("failed", 0),
                    row.get("attention", 0),
                    row.get("retries", 0),
                ])

            writer.writerow([])
            writer.writerow(["Daily Upload Summary"])
            writer.writerow(["day", "total", "completed", "failed"])
            for row in summary.get("by_day") or []:
                writer.writerow([row.get("day", ""), row.get("total", 0), row.get("completed", 0), row.get("failed", 0)])

            writer.writerow([])
            writer.writerow(["Recent Upload History"])
            writer.writerow([
                "id", "channel_name", "title", "visibility", "upload_stage",
                "verification_status", "youtube_video_id", "youtube_video_url",
                "retry_count", "is_simulated", "error_message",
            ])
            for t in summary.get("recent_uploads") or []:
                writer.writerow([
                    t.get("id", ""),
                    t.get("channel_name", ""),
                    t.get("title", ""),
                    t.get("visibility", ""),
                    t.get("upload_stage", ""),
                    t.get("verification_status", ""),
                    t.get("youtube_video_id", ""),
                    t.get("youtube_video_url", ""),
                    t.get("retry_count", 0),
                    t.get("is_simulated", False),
                    t.get("error_message", ""),
                ])

    def _write_upload_html(self, target: Path, summary: dict[str, Any], report_type: str) -> None:
        ch_rows = "\n".join(
            f"<tr><td>{html.escape(str(c.get('channel_name', '')))}</td>"
            f"<td>{int(c.get('total', 0))}</td>"
            f"<td>{int(c.get('completed', 0))}</td>"
            f"<td>{int(c.get('scheduled', 0))}</td>"
            f"<td>{int(c.get('failed', 0))}</td>"
            f"<td>{int(c.get('attention', 0))}</td>"
            f"<td>{int(c.get('retries', 0))}</td></tr>"
            for c in (summary.get("by_channel") or [])
        )
        recent_rows = "\n".join(
            f"<tr><td>{html.escape(str(t.get('channel_name', '')))}</td>"
            f"<td>{html.escape(str(t.get('title', '')))}</td>"
            f"<td>{html.escape(str(t.get('visibility', '')))}</td>"
            f"<td>{html.escape(str(t.get('upload_stage', '')))}</td>"
            f"<td>{html.escape(str(t.get('verification_status', '')))}</td>"
            f"<td>{html.escape(str(t.get('youtube_video_id') or '—'))}</td>"
            f"<td>{int(t.get('retry_count', 0))}</td></tr>"
            for t in (summary.get("recent_uploads") or [])
        )
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>BatchPilot Upload Report — {html.escape(report_type)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f1117; color: #e6e8ef; margin: 32px; }}
    h1, h2 {{ color: #ffffff; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr)); gap: 12px; margin-bottom: 24px; }}
    .card {{ background: #171a23; border: 1px solid #2a2f3e; border-radius: 8px; padding: 14px; }}
    .label {{ font-size: 12px; color: #94a3b8; text-transform: uppercase; }}
    .val {{ font-size: 24px; font-weight: 700; margin-top: 6px; }}
    table {{ width: 100%; border-collapse: collapse; background: #171a23; border: 1px solid #2a2f3e; margin-bottom: 24px; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid #2a2f3e; text-align: left; }}
    th {{ background: #1f2432; color: #cbd5e1; }}
  </style>
</head>
<body>
  <h1>BatchPilot — YouTube Upload Automation Report</h1>
  <p>Generated at: {html.escape(str(summary.get('generated_at', '')))}</p>
  <div class="grid">
    <div class="card"><div class="label">Total Uploads</div><div class="val">{int(summary.get('total_uploads', 0))}</div></div>
    <div class="card"><div class="label">Verified Completed</div><div class="val">{int(summary.get('completed_verified', 0))}</div></div>
    <div class="card"><div class="label">Scheduled Verified</div><div class="val">{int(summary.get('scheduled_verified', 0))}</div></div>
    <div class="card"><div class="label">Failed / Attention</div><div class="val">{int(summary.get('failed_uploads', 0))} / {int(summary.get('requires_attention', 0))}</div></div>
  </div>
  <h2>Per-Channel Upload Summary</h2>
  <table>
    <thead><tr><th>Channel</th><th>Total</th><th>Completed</th><th>Scheduled</th><th>Failed</th><th>Attention</th><th>Retries</th></tr></thead>
    <tbody>{ch_rows or '<tr><td colspan="7">No upload tasks recorded.</td></tr>'}</tbody>
  </table>
  <h2>Recent Upload History</h2>
  <table>
    <thead><tr><th>Channel</th><th>Title</th><th>Visibility</th><th>Stage</th><th>Verification</th><th>YouTube Video ID</th><th>Retries</th></tr></thead>
    <tbody>{recent_rows or '<tr><td colspan="7">No upload records.</td></tr>'}</tbody>
  </table>
</body>
</html>
"""
        target.write_text(doc, encoding="utf-8")

    def export_upload_history(
        self,
        tasks: list[dict[str, Any]],
        fmt: str,
        *,
        output_dir: Path | str | None = None,
        report_type: str = "upload_history",
    ) -> ReportExportResult:
        """Export complete Upload History records to CSV, JSON, or HTML."""
        fmt_clean = fmt.strip().lower()
        dest_dir = Path(output_dir) if output_dir else self._reports_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary_payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "report_type": report_type,
            "record_count": len(tasks),
            "records": tasks,
        }
        summary_json = json.dumps(summary_payload, ensure_ascii=False, indent=2)

        if fmt_clean == "json":
            target = dest_dir / f"{report_type}_{stamp}.json"
            target.write_text(summary_json, encoding="utf-8")
        elif fmt_clean == "csv":
            target = dest_dir / f"{report_type}_{stamp}.csv"
            self._write_upload_history_csv(target, tasks)
        elif fmt_clean == "html":
            target = dest_dir / f"{report_type}_{stamp}.html"
            self._write_upload_history_html(target, tasks, summary_payload["generated_at"])
        else:
            raise UnsupportedReportFormatError(f"Unsupported upload history export format: {fmt}")

        return ReportExportResult(
            report_type=report_type,
            format=fmt_clean,
            file_path=str(target.resolve()),
            summary_json=summary_json,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    @staticmethod
    def _compute_duration_str(task: dict[str, Any]) -> str:
        s_raw = task.get("started_at")
        c_raw = task.get("completed_at")
        if not s_raw or not c_raw:
            return ""
        try:
            s_dt = datetime.fromisoformat(str(s_raw).replace("Z", "+00:00"))
            c_dt = datetime.fromisoformat(str(c_raw).replace("Z", "+00:00"))
            secs = max(0, int((c_dt - s_dt).total_seconds()))
            return f"{secs}s"
        except Exception:
            return ""

    def _write_upload_history_csv(self, target: Path, tasks: list[dict[str, Any]]) -> None:
        headers = [
            "task_id",
            "session_id",
            "title",
            "original_filename",
            "original_file_path",
            "sha256",
            "channel_name",
            "channel_id",
            "youtube_video_id",
            "youtube_url",
            "started_at",
            "completed_at",
            "duration",
            "description_version_id",
            "thumbnail_path",
            "visibility",
            "publication_schedule",
            "upload_stage",
            "verification_status",
            "retry_count",
            "recovery_status",
            "is_simulated",
            "error_code",
            "error_message",
        ]
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            for t in tasks:
                writer.writerow([
                    t.get("id", ""),
                    t.get("last_session_id") or "",
                    t.get("title") or "",
                    t.get("video_filename") or "",
                    t.get("video_file_path") or "",
                    t.get("video_sha256") or "",
                    t.get("channel_name") or "",
                    t.get("channel_id") or "",
                    t.get("youtube_video_id") or "",
                    t.get("youtube_video_url") or "",
                    t.get("started_at") or "",
                    t.get("completed_at") or "",
                    self._compute_duration_str(t),
                    t.get("description_version_id") or "",
                    t.get("thumbnail_file_path") or "",
                    t.get("visibility") or "",
                    t.get("scheduled_publish_utc") or t.get("scheduled_at") or "",
                    t.get("upload_stage") or t.get("state") or "",
                    t.get("verification_status") or "",
                    t.get("retry_count", 0),
                    t.get("recovery_status") or "none",
                    bool(t.get("is_simulated", False)),
                    t.get("error_code") or "",
                    t.get("error_message") or "",
                ])

    def _write_upload_history_html(
        self, target: Path, tasks: list[dict[str, Any]], generated_at: str
    ) -> None:
        rows_html = "\n".join(
            "<tr>"
            f"<td>{html.escape(str(t.get('title') or t.get('video_filename') or ''))}</td>"
            f"<td>{html.escape(str(t.get('video_filename') or ''))}</td>"
            f"<td>{html.escape(str(t.get('channel_name') or ''))}</td>"
            f"<td>{html.escape(str(t.get('upload_stage') or ''))}</td>"
            f"<td>{html.escape(str(t.get('verification_status') or ''))}</td>"
            f"<td>{html.escape(str(t.get('visibility') or ''))}</td>"
            f"<td>{html.escape(str(t.get('youtube_video_id') or '—'))}</td>"
            f"<td>{html.escape(str(t.get('youtube_video_url') or '—'))}</td>"
            f"<td>{html.escape(self._compute_duration_str(t) or '—')}</td>"
            f"<td>{int(t.get('retry_count', 0))}</td>"
            f"<td>{html.escape(str(t.get('recovery_status') or 'none'))}</td>"
            f"<td>{html.escape(str(t.get('error_message') or ''))}</td>"
            "</tr>"
            for t in tasks
        )
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>BatchPilot — Upload History Export</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f1117; color: #e6e8ef; margin: 28px; }}
    table {{ width: 100%; border-collapse: collapse; background: #171a23; border: 1px solid #2a2f3e; font-size: 12px; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid #2a2f3e; text-align: left; }}
    th {{ background: #1f2432; color: #cbd5e1; }}
  </style>
</head>
<body>
  <h1>BatchPilot — Upload History ({len(tasks)} record(s))</h1>
  <p>Generated at: {html.escape(generated_at)}</p>
  <table>
    <thead><tr><th>Title</th><th>Filename</th><th>Channel</th><th>Stage</th><th>Verification</th><th>Visibility</th><th>YouTube ID</th><th>URL</th><th>Duration</th><th>Retries</th><th>Recovery</th><th>Error</th></tr></thead>
    <tbody>{rows_html or '<tr><td colspan="12">No upload records match the selected filters.</td></tr>'}</tbody>
  </table>
</body>
</html>"""
        target.write_text(doc, encoding="utf-8")

    def export_phase5_report(
        self,
        data: dict[str, Any],
        fmt: str,
        report_type: str,
        *,
        output_dir: Path | str | None = None,
    ) -> ReportExportResult:
        """Export Phase 5 automated reports (daily, weekly, monthly, channel activity, failed, recovery)."""
        fmt_clean = fmt.strip().lower()
        dest_dir = Path(output_dir) if output_dir else self._reports_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary_json = json.dumps(data, ensure_ascii=False, indent=2)

        if fmt_clean == "json":
            target = dest_dir / f"{report_type}_{stamp}.json"
            target.write_text(summary_json, encoding="utf-8")
        elif fmt_clean == "csv":
            target = dest_dir / f"{report_type}_{stamp}.csv"
            self._write_phase5_csv(target, data, report_type)
        elif fmt_clean == "html":
            target = dest_dir / f"{report_type}_{stamp}.html"
            self._write_phase5_html(target, data, report_type)
        else:
            raise UnsupportedReportFormatError(f"Unsupported report format: {fmt}")

        return ReportExportResult(
            report_type=report_type,
            format=fmt_clean,
            file_path=str(target.resolve()),
            summary_json=summary_json,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def _write_phase5_csv(self, target: Path, data: dict[str, Any], report_type: str) -> None:
        summary = data.get("summary") or {}
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Report Type", report_type])
            writer.writerow(["Generated At", data.get("generated_at", "")])
            writer.writerow(["Data Source Notice", data.get("data_source_notice", "")])
            writer.writerow([])
            writer.writerow(["Metric", "Value"])
            for k, v in summary.items():
                writer.writerow([k, v])

            writer.writerow([])
            writer.writerow(["Period Breakdown"])
            writer.writerow(["bucket", "total", "completed", "issues"])
            for p in data.get("periods") or []:
                writer.writerow([p.get("bucket", ""), p.get("total", 0), p.get("completed", 0), p.get("issues", 0)])

            writer.writerow([])
            writer.writerow(["Channel Activity"])
            writer.writerow([
                "channel_id", "channel_name", "auth_status", "scheduled_tasks",
                "pending_uploads", "completed_uploads", "failed_uploads",
                "requires_attention", "last_successful_upload_at",
            ])
            for c in data.get("channels") or []:
                writer.writerow([
                    c.get("channel_id", ""),
                    c.get("channel_name", ""),
                    c.get("auth_status", ""),
                    c.get("scheduled_tasks", 0),
                    c.get("pending_uploads", 0),
                    c.get("completed_uploads", 0),
                    c.get("failed_uploads", 0),
                    c.get("requires_attention", 0),
                    c.get("last_successful_upload_at") or "",
                ])

            writer.writerow([])
            writer.writerow(["Upload Records"])
            writer.writerow([
                "task_id", "title", "filename", "sha256", "channel_name", "visibility",
                "upload_stage", "verification_status", "recovery_status", "youtube_video_id",
                "youtube_video_url", "retry_count", "is_simulated", "error_code", "error_message",
            ])
            for r in data.get("records") or []:
                writer.writerow([
                    r.get("id", ""),
                    r.get("title", ""),
                    r.get("video_filename", ""),
                    r.get("video_sha256", ""),
                    r.get("channel_name", ""),
                    r.get("visibility", ""),
                    r.get("upload_stage", ""),
                    r.get("verification_status", ""),
                    r.get("recovery_status", ""),
                    r.get("youtube_video_id") or "",
                    r.get("youtube_video_url") or "",
                    r.get("retry_count", 0),
                    bool(r.get("is_simulated", False)),
                    r.get("error_code") or "",
                    r.get("error_message") or "",
                ])

            if data.get("recovery_events"):
                writer.writerow([])
                writer.writerow(["Recovery Events"])
                writer.writerow(["id", "task_id", "action", "previous_stage", "new_stage", "recommendation", "decision_reason", "created_at"])
                for ev in data.get("recovery_events") or []:
                    writer.writerow([
                        ev.get("id", ""),
                        ev.get("task_id", ""),
                        ev.get("action", ""),
                        ev.get("previous_stage", ""),
                        ev.get("new_stage", ""),
                        ev.get("recommendation", ""),
                        ev.get("decision_reason", ""),
                        ev.get("created_at", ""),
                    ])

    def _write_phase5_html(self, target: Path, data: dict[str, Any], report_type: str) -> None:
        summary = data.get("summary") or {}
        period_rows = "\n".join(
            f"<tr><td>{html.escape(str(p.get('bucket', '')))}</td>"
            f"<td>{int(p.get('total', 0))}</td>"
            f"<td>{int(p.get('completed', 0))}</td>"
            f"<td>{int(p.get('issues', 0))}</td></tr>"
            for p in (data.get("periods") or [])
        )
        ch_rows = "\n".join(
            f"<tr><td>{html.escape(str(c.get('channel_name', '')))}</td>"
            f"<td>{html.escape(str(c.get('auth_status', '')))}</td>"
            f"<td>{int(c.get('scheduled_tasks', 0))}</td>"
            f"<td>{int(c.get('pending_uploads', 0))}</td>"
            f"<td>{int(c.get('completed_uploads', 0))}</td>"
            f"<td>{int(c.get('failed_uploads', 0))}</td>"
            f"<td>{int(c.get('requires_attention', 0))}</td>"
            f"<td>{html.escape(str(c.get('last_successful_upload_at') or '—'))}</td></tr>"
            for c in (data.get("channels") or [])
        )
        rec_rows = "\n".join(
            f"<tr><td>{html.escape(str(r.get('title') or r.get('video_filename') or ''))}</td>"
            f"<td>{html.escape(str(r.get('channel_name', '')))}</td>"
            f"<td>{html.escape(str(r.get('visibility', '')))}</td>"
            f"<td>{html.escape(str(r.get('upload_stage', '')))}</td>"
            f"<td>{html.escape(str(r.get('verification_status', '')))}</td>"
            f"<td>{html.escape(str(r.get('youtube_video_id') or '—'))}</td>"
            f"<td>{html.escape(str(r.get('recovery_status') or 'none'))}</td>"
            f"<td>{html.escape(str(r.get('error_message') or ''))}</td></tr>"
            for r in (data.get("records") or [])
        )
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>BatchPilot — {html.escape(report_type)} Report</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f1117; color: #e6e8ef; margin: 28px; }}
    h1, h2 {{ color: #ffffff; }}
    .banner {{ background: #1e293b; border-left: 4px solid #3b82f6; padding: 10px 14px; margin-bottom: 20px; border-radius: 6px; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: #171a23; border: 1px solid #2a2f3e; border-radius: 8px; padding: 12px; }}
    .label {{ font-size: 11px; color: #94a3b8; text-transform: uppercase; }}
    .val {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    table {{ width: 100%; border-collapse: collapse; background: #171a23; border: 1px solid #2a2f3e; margin-bottom: 22px; font-size: 12px; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid #2a2f3e; text-align: left; }}
    th {{ background: #1f2432; color: #cbd5e1; }}
  </style>
</head>
<body>
  <h1>BatchPilot — {html.escape(report_type.replace('_', ' ').title())}</h1>
  <p>Generated at: {html.escape(str(data.get('generated_at', '')))}</p>
  <div class="banner">{html.escape(str(data.get('data_source_notice', '')))}</div>
  <div class="grid">
    <div class="card"><div class="label">Matching Records</div><div class="val">{int(summary.get('matching_records', 0))}</div></div>
    <div class="card"><div class="label">Verified Completed</div><div class="val">{int(summary.get('verified_completed', 0))}</div></div>
    <div class="card"><div class="label">Failed / Attention</div><div class="val">{int(summary.get('failed_count', 0))} / {int(summary.get('requires_attention_count', 0))}</div></div>
    <div class="card"><div class="label">Recovered</div><div class="val">{int(summary.get('recovered_count', 0))}</div></div>
  </div>
  <h2>Period Summary</h2>
  <table><thead><tr><th>Bucket</th><th>Total</th><th>Completed</th><th>Issues</th></tr></thead><tbody>{period_rows or '<tr><td colspan="4">No period rows.</td></tr>'}</tbody></table>
  <h2>Channel Activity</h2>
  <table><thead><tr><th>Channel</th><th>Auth</th><th>Scheduled</th><th>Pending</th><th>Completed</th><th>Failed</th><th>Attention</th><th>Last Success</th></tr></thead><tbody>{ch_rows or '<tr><td colspan="8">No channels.</td></tr>'}</tbody></table>
  <h2>Records</h2>
  <table><thead><tr><th>Title</th><th>Channel</th><th>Visibility</th><th>Stage</th><th>Verification</th><th>YouTube ID</th><th>Recovery</th><th>Error</th></tr></thead><tbody>{rec_rows or '<tr><td colspan="8">No matching records.</td></tr>'}</tbody></table>
</body>
</html>"""
        target.write_text(doc, encoding="utf-8")
