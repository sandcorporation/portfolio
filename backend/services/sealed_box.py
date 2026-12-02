"""Values sealed for storage: admin runtime secrets (#233) and proposal access codes (issue 231).

Two ciphertext shapes live side by side:

- **New writes** are sealed with the kit's key ring (`sandcorp_kit.core.crypto`, AES-256-GCM,
  `enc1:<kid>:…`; keys from `KIT_ENCRYPTION_KEYS`/`KIT_BLIND_INDEX_KEY`). The purpose label is the
  AAD, so a value moved to another purpose does not open. Rotating the kit keys keeps old key ids
  in the ring; `SECRET_KEY` no longer matters for them.
- **Old ciphertext** (Fernet, key derived from `SECRET_KEY` by HKDF-SHA256 with the purpose label,
  `gAAAA…`) keeps opening exactly as before. It is re-sealed the next time the owner saves the
  value. When `SECRET_KEY` has changed since, `open_` answers None (the owner enters it again).

`open_` answers None when there is nothing, or the value cannot be opened (another key, a lost
kit key, a tampered value) — never an exception, never the ciphertext.
"""

import base64
import logging

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from sandcorp_kit.core import crypto
from sandcorp_kit.core.errors import FeatureUnavailable, KitConfigError

logger = logging.getLogger(__name__)


class Box:
    def __init__(self, purpose: bytes) -> None:
        self._purpose = purpose

    def __repr__(self) -> str:
        return f"Box({self._purpose!r})"

    @property
    def _aad(self) -> str:
        return self._purpose.decode("ascii")

    def _legacy_fernet(self) -> Fernet:
        secret: str = settings.SECRET_KEY
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=self._purpose).derive(
            secret.encode()
        )
        return Fernet(base64.urlsafe_b64encode(key))

    def seal(self, plain: str) -> str:
        """Sealed under the kit key. Without a kit key ring (no `KIT_ENCRYPTION_KEYS` yet) the
        old `SECRET_KEY` seal is used and a warning is logged, so a deploy that runs before the
        keys are set keeps working; `open_` reads both."""
        try:
            return crypto.seal(plain, self._aad)
        except (KitConfigError, FeatureUnavailable) as error:
            logger.warning(
                "kit encryption keys are not configured (%s); sealed under SECRET_KEY",
                type(error).__name__,  # the class name only, nothing about the value
            )
            return self._legacy_fernet().encrypt(plain.encode()).decode("ascii")

    def open_(self, sealed: str) -> str | None:
        """The plain value, or None when there is none or it can no longer be opened."""
        if not sealed:
            return None
        if crypto.is_sealed(sealed):
            try:
                return crypto.unseal(sealed, self._aad)
            except KitConfigError, FeatureUnavailable:  # includes DecryptionFailed
                return None
        try:
            return self._legacy_fernet().decrypt(sealed.encode("ascii")).decode()
        except InvalidToken, ValueError:
            return None
