"""The proposal access code, sealed so the owner can read it again in the admin (issue 231).

The code is still checked against `Proposal.access_code_hash`; this sealed copy only lets the
staff admin show it. Sealing is `services/sealed_box.py` with this purpose label: new codes go
under the kit key ring, codes sealed before that (SECRET_KEY-derived Fernet, this same label) still
open. Keep the label: it is the AAD of the new seal and the key info of the old one.
"""

from services.sealed_box import Box

PURPOSE = b"portfolio.proposal-access-code"
_box = Box(PURPOSE)


def seal(code: str) -> str:
    return _box.seal(code)


def open_(sealed: str) -> str | None:
    """The plain code, or None when there is none or it was sealed under another key."""
    return _box.open_(sealed)
