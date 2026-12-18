"""
PBKDF2 with a lower (still strong) work factor.

Django's default is 1,500,000 PBKDF2 rounds, which costs ~0.3 s of CPU on a
normal core - and several seconds on the small shared CPU of a free/starter
Render instance. That cost is paid on EVERY login. 600,000 rounds is the
OWASP-recommended minimum for PBKDF2-HMAC-SHA256 and is ~2.5x faster.

Existing passwords keep working: Django re-hashes a password automatically the
next time its owner logs in. Override with the PASSWORD_HASH_ITERATIONS env var.
"""
import os

from django.contrib.auth.hashers import PBKDF2PasswordHasher


class FastPBKDF2PasswordHasher(PBKDF2PasswordHasher):
    iterations = int(os.getenv("PASSWORD_HASH_ITERATIONS", "600000"))
