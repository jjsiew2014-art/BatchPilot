"""Automated privacy gate ensuring zero personal/runtime data is bundled into releases.

Used by:
- packaging/windows/ytbs_desktop.spec (pre-build static assets check)
- packaging/windows/build_windows.ps1 (post-PyInstaller, pre-archive gate)
- packaging/windows/validate_windows_package.py (installed directory verification)
- packaging/macos/build_macos_arm64.sh (pre-DMG app bundle verification)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

FORBIDDEN_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".db",
        ".db-wal",
        ".db-shm",
        ".sqlite",
        ".sqlite3",
        ".log",
        ".env",
        ".cookies",
        ".kdbx",
        ".pfx",
        ".p12",
        ".key",
    }
)

FORBIDDEN_PROFILE_FILENAMES: frozenset[str] = frozenset(
    {
        "cookies",
        "cookies-journal",
        "login data",
        "login data for account",
        "web data",
        "history",
        "history-journal",
        "local state",
        "preferences",
        "secure preferences",
        "network persistent state",
        "singletonlock",
        "singletoncookie",
        "singletonsocket",
        "lockfile",
    }
)

FORBIDDEN_RUNTIME_DIRS: frozenset[str] = frozenset(
    {
        "profiles",
        "database",
        "backups",
        "diagnostics",
        "reports",
        "indexeddb",
        "local storage",
        "session storage",
        "sync data",
        "gcm store",
        "user data",
        "gpupersistentcache",
    }
)

ALLOWED_STATIC_ASSET_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".ico", ".svg", ".icns", ".jpg", ".jpeg", ".webp"}
)


def _is_scoped_package_component(parts_lower: tuple[str, ...], idx: int) -> bool:
    """Allow third-party scoped package directories like Playwright's node_modules/@playwright."""
    part = parts_lower[idx]
    if part.startswith("@") and idx > 0 and parts_lower[idx - 1] == "node_modules":
        return True
    return False


def audit_directory_for_personal_data(target_dir: Path) -> list[str]:
    """Recursively scan a packaged/staged directory and return any personal-data violation descriptions."""
    root = Path(target_dir)
    if not root.exists():
        return [f"Target directory does not exist: {root}"]

    violations: list[str] = []
    for current_root, dirnames, filenames in os.walk(root):
        cur_path = Path(current_root)
        rel_dir = cur_path.relative_to(root)
        rel_dir_parts = rel_dir.parts if rel_dir != Path(".") else ()

        for dname in list(dirnames):
            dlower = dname.lower()
            parts_lower = tuple(p.lower() for p in (*rel_dir_parts, dname))
            rel_str = (rel_dir / dname).as_posix()

            if dlower in FORBIDDEN_RUNTIME_DIRS:
                violations.append(f"Forbidden runtime/user-data directory: {rel_str}")
            if "@" in dname and not _is_scoped_package_component(parts_lower, len(parts_lower) - 1):
                violations.append(f"Potential email/profile directory containing '@': {rel_str}")

        for fname in filenames:
            flower = fname.lower()
            rel_file = (rel_dir / fname).as_posix()
            parts_lower = tuple(p.lower() for p in (*rel_dir_parts, fname))

            if flower.startswith(".env"):
                violations.append(f"Forbidden environment/secret file: {rel_file}")
                continue

            suffix = Path(fname).suffix.lower()
            if suffix in FORBIDDEN_EXTENSIONS or any(
                flower.endswith(ext) for ext in (".db-wal", ".db-shm")
            ):
                violations.append(f"Forbidden runtime/secret file extension ({suffix or flower}): {rel_file}")
                continue

            if flower in FORBIDDEN_PROFILE_FILENAMES:
                violations.append(f"Forbidden browser profile artifact: {rel_file}")
                continue

            if "@" in fname and not _is_scoped_package_component(parts_lower, len(parts_lower) - 1):
                # Allow macOS Retina @2x/@3x image assets or bundled Qt/package resources
                if not any(tag in flower for tag in ("@2x", "@3x", "@1x")):
                    violations.append(f"Potential email/personal filename containing '@': {rel_file}")

    return sorted(set(violations))


def audit_static_assets_dir(assets_dir: Path) -> list[str]:
    """Ensure the UI static assets directory only contains expected static image/icon assets."""
    root = Path(assets_dir)
    if not root.is_dir():
        return [f"Static assets directory does not exist: {root}"]

    violations: list[str] = []
    for entry in sorted(root.rglob("*")):
        rel_str = entry.relative_to(root).as_posix()
        if entry.is_dir():
            violations.append(f"Unexpected subdirectory in static UI assets: {rel_str}")
            continue
        suffix = entry.suffix.lower()
        if suffix not in ALLOWED_STATIC_ASSET_EXTENSIONS:
            violations.append(f"Unexpected non-asset file in static UI assets: {rel_str}")
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify that a packaged release directory contains zero personal/runtime user data."
    )
    parser.add_argument("target_dir", type=Path, help="Packaged directory to audit")
    args = parser.parse_args(argv)

    violations = audit_directory_for_personal_data(args.target_dir)
    if violations:
        print(
            f"PRIVACY AUDIT FAILED: {len(violations)} potential personal/runtime artifact(s) found in {args.target_dir}:",
            file=sys.stderr,
        )
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print(f"PRIVACY AUDIT PASSED: {args.target_dir} (0 personal-data artifacts found)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
