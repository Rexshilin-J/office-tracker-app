"""Encrypts the access tokens / app secret before they are stored in the database."""
import base64
import hashlib
import os

from django.conf import settings


def _fernet():
    from cryptography.fernet import Fernet  # imported late: only needed when used

    base = os.getenv('INTEGRATIONS_ENCRYPTION_KEY') or settings.SECRET_KEY
    key = base64.urlsafe_b64encode(hashlib.sha256(base.encode()).digest())
    return Fernet(key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ''


def decrypt(token: str) -> str:
    """'' when empty or when the key changed (the person simply enters it again)."""
    if not token:
        return ''
    try:
        return _fernet().decrypt(token.encode()).decode()
    except Exception:  # noqa: BLE001
        return ''
