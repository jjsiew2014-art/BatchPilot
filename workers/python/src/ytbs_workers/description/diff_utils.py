"""Diff helpers for comparing generated vs edited descriptions and version history."""

from __future__ import annotations

import difflib
import html
from dataclasses import dataclass


@dataclass(frozen=True)
class DiffLine:
    kind: str  # "equal", "added", "removed"
    text: str


def compute_line_diff(old_text: str, new_text: str) -> list[DiffLine]:
    """Compute structured line-level diff between `old_text` and `new_text`."""
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    result: list[DiffLine] = []
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for line in old_lines[i1:i2]:
                result.append(DiffLine("equal", line))
        elif tag == "delete":
            for line in old_lines[i1:i2]:
                result.append(DiffLine("removed", line))
        elif tag == "insert":
            for line in new_lines[j1:j2]:
                result.append(DiffLine("added", line))
        elif tag == "replace":
            for line in old_lines[i1:i2]:
                result.append(DiffLine("removed", line))
            for line in new_lines[j1:j2]:
                result.append(DiffLine("added", line))
    return result


def render_diff_html(
    old_text: str,
    new_text: str,
    *,
    old_label: str = "Previous",
    new_label: str = "Current",
) -> str:
    """Render a dark-theme readable HTML diff for PySide6 QTextBrowser / QTextEdit display."""
    lines = compute_line_diff(old_text, new_text)
    rows: list[str] = [
        f"<div style='color:#94A3B8;font-size:11px;margin-bottom:8px;'>"
        f"Comparing <b>{html.escape(old_label)}</b> → <b>{html.escape(new_label)}</b></div>"
    ]
    if not lines:
        rows.append("<div style='color:#64748B;'>No content to compare.</div>")
    else:
        for item in lines:
            escaped = html.escape(item.text) or "&nbsp;"
            if item.kind == "added":
                rows.append(
                    f"<div style='background:#102A21;color:#6EE7B7;padding:2px 6px;font-family:Consolas,monospace;'>+ {escaped}</div>"
                )
            elif item.kind == "removed":
                rows.append(
                    f"<div style='background:#2E161B;color:#FCA5A5;padding:2px 6px;font-family:Consolas,monospace;'>- {escaped}</div>"
                )
            else:
                rows.append(
                    f"<div style='color:#CBD5E1;padding:2px 6px;font-family:Consolas,monospace;'>&nbsp; {escaped}</div>"
                )
    return "".join(rows)
