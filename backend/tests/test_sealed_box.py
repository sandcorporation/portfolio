"""The sealed box (#90): kit keys seal new values; old SECRET_KEY ciphertext still opens."""

import base64

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.test import override_settings
from sandcorp_kit.core import crypto

from services import access_code_box
from services.sealed_box import Box

RUNTIME = b"portfolio.runtime-setting"
PLAIN = "https://discord.com/api/webhooks/123/secret-token-abcd"


def old_seal(purpose: bytes, plain: str) -> str:
    """What `Box.seal` produced before the kit key ring: Fernet under an HKDF of `SECRET_KEY`."""
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(
        settings.SECRET_KEY.encode()
    )
    return Fernet(base64.urlsafe_b64encode(key)).encrypt(plain.encode()).decode("ascii")


def test_old_ciphertext_still_opens() -> None:
    old = old_seal(RUNTIME, PLAIN)
    assert not crypto.is_sealed(old)
    assert Box(RUNTIME).open_(old) == PLAIN
    old_code = old_seal(access_code_box.PURPOSE, "Kq7-Hn4x")
    assert access_code_box.open_(old_code) == "Kq7-Hn4x"


def test_new_write_uses_kit_key() -> None:
    sealed = Box(RUNTIME).seal(PLAIN)
    assert crypto.is_sealed(sealed) and sealed.startswith("enc1:")
    assert PLAIN not in sealed and "secret-token" not in sealed
    assert crypto.unseal(sealed, RUNTIME.decode()) == PLAIN  # the purpose label is the AAD
    assert Box(RUNTIME).open_(sealed) == PLAIN
    # not the SECRET_KEY Fernet any more: a changed SECRET_KEY must not matter to a kit key ring
    assert sealed != Box(RUNTIME).seal(PLAIN)  # a fresh nonce each time


def test_a_value_sealed_for_another_purpose_does_not_open() -> None:
    sealed = Box(RUNTIME).seal(PLAIN)
    assert Box(access_code_box.PURPOSE).open_(sealed) is None


def test_secret_key_change_shows_refill() -> None:
    old = old_seal(RUNTIME, PLAIN)
    with override_settings(SECRET_KEY="another-test-only-key"):
        assert Box(RUNTIME).open_(old) is None  # the admin then says 「다시 넣어야 함」
    assert Box(RUNTIME).open_(old) == PLAIN


def test_garbage_and_empty_never_raise() -> None:
    box = Box(RUNTIME)
    assert box.open_("") is None
    assert box.open_("not a token") is None
    assert box.open_("enc1:nokey:AAAA") is None
    assert box.open_("enc1:broken") is None


def test_without_kit_keys_the_old_seal_is_used_and_still_opens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A deploy that runs before `KIT_ENCRYPTION_KEYS` is set keeps working (and logs a warning)."""
    from sandcorp_kit.core.errors import KitConfigError

    def no_keys(plain: str, aad: str) -> str:
        raise KitConfigError("no keys")

    monkeypatch.setattr(crypto, "seal", no_keys)
    sealed = Box(RUNTIME).seal(PLAIN)
    assert not crypto.is_sealed(sealed)
    assert Box(RUNTIME).open_(sealed) == PLAIN
