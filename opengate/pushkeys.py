"""VAPID keypair management for Web Push.

Keys are generated once at first use and stored in the community_settings
table — zero deployment configuration, stable across restarts (rotating them
would invalidate every existing subscription). The private key never leaves
the server; browsers only need the public key to subscribe.
"""

import base64

from py_vapid import Vapid
from sqlalchemy.orm import Session

from .models import CommunitySettings

_PRIV_KEY = "vapid_private_pem"
_PUB_KEY = "vapid_public_b64"


def get_or_create_keypair(db: Session) -> tuple[bytes, str]:
    """Return (private_pem_bytes, public_key_b64url), generating on first use."""
    priv = db.get(CommunitySettings, _PRIV_KEY)
    pub = db.get(CommunitySettings, _PUB_KEY)
    if priv and pub:
        return priv.value.encode(), pub.value

    v = Vapid()
    v.generate_keys()
    priv_pem = v.private_pem()
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    raw_pub = v.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    pub_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode()

    for key, value in [(_PRIV_KEY, priv_pem.decode()), (_PUB_KEY, pub_b64)]:
        row = db.get(CommunitySettings, key)
        if row is None:
            db.add(CommunitySettings(key=key, value=value))
        else:
            row.value = value
    db.commit()
    return priv_pem, pub_b64
