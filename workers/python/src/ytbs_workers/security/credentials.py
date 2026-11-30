"""Cross-platform secure credential storage (Windows Credential Manager & macOS Keychain)."""

from __future__ import annotations

import logging
import re
from typing import Protocol

from ytbs_workers.browser.profile_manager import redact_sensitive_text

logger = logging.getLogger(__name__)

SERVICE_NAME = "YTBatchStudio"

_RAW_KEY_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9_\-\.=]{8,}", re.IGNORECASE),
)


def sanitize_error_message(message: str, secret: str | None = None) -> str:
    """Guarantee that API keys and sensitive tokens never leak into logs or exception text."""
    cleaned = redact_sensitive_text(message)
    if secret and len(secret.strip()) >= 4:
        cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    for pat in _RAW_KEY_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned


class CredentialBackend(Protocol):
    def set_password(self, service_name: str, username: str, password: str) -> None: ...
    def get_password(self, service_name: str, username: str) -> str | None: ...
    def delete_password(self, service_name: str, username: str) -> None: ...


class KeyringCredentialBackend:
    """Delegates to Python `keyring` (Windows Credential Manager on Windows, Keychain on macOS)."""

    def set_password(self, service_name: str, username: str, password: str) -> None:
        import keyring

        keyring.set_password(service_name, username, password)

    def get_password(self, service_name: str, username: str) -> str | None:
        import keyring

        return keyring.get_password(service_name, username)

    def delete_password(self, service_name: str, username: str) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(service_name, username)
        except PasswordDeleteError:
            pass


class InMemoryCredentialBackend:
    """Isolated in-memory backend for deterministic automated tests without touching host keychains."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self._store[(service_name, username)] = password

    def get_password(self, service_name: str, username: str) -> str | None:
        return self._store.get((service_name, username))

    def delete_password(self, service_name: str, username: str) -> None:
        self._store.pop((service_name, username), None)


class CredentialStore:
    """High-level credential manager storing secrets in OS secure storage keyed by `credential_ref`."""

    def __init__(self, backend: CredentialBackend | None = None) -> None:
        self._backend: CredentialBackend = backend or KeyringCredentialBackend()

    @staticmethod
    def make_provider_ref(provider_id: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_\-]", "_", provider_id.strip())
        return f"ytbs:provider:{clean}"

    def set_api_key(self, credential_ref: str, api_key: str) -> None:
        ref = credential_ref.strip()
        secret = api_key.strip()
        if not ref:
            raise ValueError("credential_ref cannot be empty")
        if not secret:
            raise ValueError("API key cannot be empty")
        self._backend.set_password(SERVICE_NAME, ref, secret)
        logger.info("Stored credential in OS secure storage for ref=%s", ref)

    def get_api_key(self, credential_ref: str | None) -> str | None:
        if not credential_ref or not credential_ref.strip():
            return None
        try:
            val = self._backend.get_password(SERVICE_NAME, credential_ref.strip())
            return val.strip() if val and val.strip() else None
        except Exception as exc:
            logger.warning(
                "Could not read credential ref=%s from secure storage: %s",
                credential_ref,
                sanitize_error_message(str(exc)),
            )
            return None

    def has_api_key(self, credential_ref: str | None) -> bool:
        return self.get_api_key(credential_ref) is not None

    def delete_api_key(self, credential_ref: str | None) -> bool:
        if not credential_ref or not credential_ref.strip():
            return False
        ref = credential_ref.strip()
        existed = self.has_api_key(ref)
        try:
            self._backend.delete_password(SERVICE_NAME, ref)
            logger.info("Deleted credential from OS secure storage for ref=%s", ref)
            return existed
        except Exception as exc:
            logger.warning(
                "Error deleting credential ref=%s: %s",
                ref,
                sanitize_error_message(str(exc)),
            )
            return False
