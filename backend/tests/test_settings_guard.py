"""The fast test hasher must never leak into the production settings (config/settings.py)."""

from config import settings


def test_production_password_hasher_is_not_md5() -> None:
    hashers = getattr(settings, "PASSWORD_HASHERS", None)
    assert hashers is None or hashers[0] == "django.contrib.auth.hashers.PBKDF2PasswordHasher"
