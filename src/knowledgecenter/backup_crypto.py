"""Versioned streaming backup envelope: X25519 + HKDF-SHA256 + AES-256-GCM.

Only a public key is needed on the server. Decryption publishes a file only after
verifying every record, its order, the authenticated final length and digest.
"""

import argparse
import base64
import hashlib
import json
import os
import secrets
import struct
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .vault import save_private

MAGIC = b"KCB1"
BLOCK = 1024 * 1024


def keypair(directory):
    directory = Path(directory)
    key = X25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    save_private(
        directory / "backup-recovery.json", {"version": 1, "private_key": base64.b64encode(private).decode()}
    )
    save_private(
        directory / "backup-public.json", {"version": 1, "public_key": base64.b64encode(public).decode()}
    )


def derive(shared, salt):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"KnowledgeCenter backup v1").derive(
        shared
    )


def exact(stream, size):
    value = bytearray()
    while len(value) < size:
        part = stream.read(size - len(value))
        if not part:
            raise ValueError("truncated_backup")
        value.extend(part)
    return bytes(value)


def encrypt(source, output, public_key):
    ephemeral = X25519PrivateKey.generate()
    salt, nonce_prefix = secrets.token_bytes(32), secrets.token_bytes(8)
    public = ephemeral.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    header = MAGIC + public + salt + nonce_prefix
    cipher = AESGCM(derive(ephemeral.exchange(X25519PublicKey.from_public_bytes(public_key)), salt))
    output.write(header)
    checksum, total, count = hashlib.sha256(), 0, 0
    while block := source.read(BLOCK):
        checksum.update(block)
        total += len(block)
        number = struct.pack(">I", count)
        body = cipher.encrypt(nonce_prefix + number, block, header + b"D" + number)
        output.write(b"D" + struct.pack(">I", len(body)) + body)
        count += 1
    number = struct.pack(">I", count)
    final = struct.pack(">Q", total) + checksum.digest()
    body = cipher.encrypt(nonce_prefix + number, final, header + b"F" + number)
    output.write(b"F" + struct.pack(">I", len(body)) + body)


def decrypt(source, output, private_key):
    header = exact(source, 76)
    if header[:4] != MAGIC:
        raise ValueError("unsupported_backup")
    ephemeral, salt, nonce_prefix = header[4:36], header[36:68], header[68:76]
    cipher = AESGCM(
        derive(
            X25519PrivateKey.from_private_bytes(private_key).exchange(
                X25519PublicKey.from_public_bytes(ephemeral)
            ),
            salt,
        )
    )
    checksum, total, count = hashlib.sha256(), 0, 0
    while True:
        kind = exact(source, 1)
        size = struct.unpack(">I", exact(source, 4))[0]
        if kind not in {b"D", b"F"} or size < 16 or size > BLOCK + 16:
            raise ValueError("invalid_backup_record")
        number = struct.pack(">I", count)
        block = cipher.decrypt(nonce_prefix + number, exact(source, size), header + kind + number)
        if kind == b"F":
            if block != struct.pack(">Q", total) + checksum.digest() or source.read(1):
                raise ValueError("invalid_backup_final")
            return
        total += len(block)
        checksum.update(block)
        output.write(block)
        count += 1


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("keygen")
    create.add_argument("--directory", required=True)
    enc = sub.add_parser("encrypt")
    enc.add_argument("--public-key", required=True)
    dec = sub.add_parser("decrypt")
    dec.add_argument("--private-key", required=True)
    dec.add_argument("--input", required=True)
    dec.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.command == "keygen":
        keypair(args.directory)
        print("Backup key files created with restricted permissions.")
    elif args.command == "encrypt":
        key = json.loads(Path(args.public_key).read_text())
        encrypt(sys.stdin.buffer, sys.stdout.buffer, base64.b64decode(key["public_key"], validate=True))
    else:
        key = json.loads(Path(args.private_key).read_text())
        target = Path(args.output)
        temporary = target.with_name(target.name + ".partial")
        if target.exists() or temporary.exists():
            raise SystemExit("Output exists; nothing overwritten.")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as output, open(args.input, "rb") as source:
                decrypt(source, output, base64.b64decode(key["private_key"], validate=True))
                output.flush()
                os.fsync(output.fileno())
            temporary.rename(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise SystemExit("Backup verification failed; partial output removed.") from None
        print("Backup authenticated and decrypted to the requested file.")


if __name__ == "__main__":
    main()
