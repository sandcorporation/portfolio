"""Settings for pytest: the production settings with a throwaway secret key."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret-key")

from config.settings import *  # noqa: E402, F403
from config.settings import DATABASES  # noqa: E402

# `make db` publishes the local MySQL on 15442 (the production default is 3306).
DATABASES["default"]["PORT"] = os.environ.get("DB_PORT", "15442")

# Access codes are hashed like passwords; the real hasher's work factor only slows the tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# The kit's key ring (services/sealed_box.py) is fixed throwaway bytes here; production reads
# KIT_ENCRYPTION_KEYS / KIT_BLIND_INDEX_KEY. The retention policies (services/retention.py) run
# against the kit's in-memory ledger and file store instead of folders (`TESTING` allows fakes).
SANDCORP_KIT = {
    **SANDCORP_KIT,  # noqa: F405
    "TESTING": True,  # type: ignore[dict-item]
    # Tests run inside the test case's transaction, which the inquiry IP limit refuses otherwise.
    "INQUIRY": {
        **SANDCORP_KIT["INQUIRY"],  # type: ignore[dict-item]  # noqa: F405
        "LIMIT": {**SANDCORP_KIT["INQUIRY"]["LIMIT"], "ALLOW_ATOMIC": True},  # type: ignore[index]  # noqa: F405
    },
    "CRYPTO": {
        "KEYS": "test:AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8",
        "INDEX_KEY": "test:ICEiIyQlJicoKSorLC0uLzAxMjM0NTY3ODk6Ozw9Pj8",
    },
    "SLOTS": {"privacy.ledger": {"adapter": "fake"}, "storage.backend": {"adapter": "fake"}},
}
