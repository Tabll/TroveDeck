import io
import os

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from knowledgecenter.backup_crypto import BLOCK, decrypt, encrypt


def test_streaming_backup_authentication_and_truncation():
    key = X25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    content = os.urandom(BLOCK * 2 + 31)
    encrypted = io.BytesIO()
    encrypt(io.BytesIO(content), encrypted, public)
    blob = encrypted.getvalue()
    plain = io.BytesIO()
    decrypt(io.BytesIO(blob), plain, private)
    assert plain.getvalue() == content
    for damaged in [blob[:-1], blob + b"junk", blob[:90] + bytes([blob[90] ^ 1]) + blob[91:]]:
        with pytest.raises((ValueError, InvalidTag)):
            decrypt(io.BytesIO(damaged), io.BytesIO(), private)
