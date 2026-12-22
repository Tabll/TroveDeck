"""Offline key lifecycle. Owner-only initial recovery download lives in vault_api."""

import json
import os
import secrets
import stat
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select

from .common import Problem
from .models import KeySlot, SecretItem, SecretVersion, Vault, uid
from .vault import aad, decoded, encoded, read_machine, save_private, unlock, wrap_slot


def read_recovery(path):
    path = Path(path)
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 4096:
        raise Problem("unsafe_recovery_file", "恢复文件权限必须为 0600")
    try:
        data = json.loads(path.read_text())
        if data["format_version"] != 1:
            raise ValueError
        return data, decoded(data["key"])
    except KeyError, ValueError:
        raise Problem("invalid_recovery_file", "恢复文件无效") from None


def restore_machine(db, recovery_file, new_machine_file):
    data, recovery_key = read_recovery(recovery_file)
    vault = db.scalar(select(Vault).where(Vault.id == data["vault_id"]).with_for_update())
    if not vault:
        raise Problem("recovery_mismatch", "恢复材料不属于此数据库")
    machine_id, machine = uid(), secrets.token_bytes(32)
    keys = {}
    for slot in db.scalars(
        select(KeySlot).where(
            KeySlot.vault_id == vault.id,
            KeySlot.kind == "recovery",
            KeySlot.wrapping_key_id == data["recovery_key_id"],
        )
    ):
        try:
            keys[slot.key_id] = AESGCM(recovery_key).decrypt(
                slot.nonce,
                slot.ciphertext,
                aad("slot", vault.id, slot.key_id, slot.id, slot.kind, slot.wrapping_key_id),
            )
        except InvalidTag:
            raise Problem("recovery_integrity", "恢复材料认证失败") from None
    if vault.key_id not in keys:
        raise Problem("recovery_incomplete", "恢复材料未覆盖当前主密钥")
    path = Path(new_machine_file)
    resumed = path.exists() or path.is_symlink()
    if resumed:
        # A crash can leave the new file behind before the SQL transaction commits.
        # Only our marked recovery destination may be resumed; never overwrite a live machine file.
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "r") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 4096:
                    raise ValueError
                pending = json.load(stream)
            if (
                pending.get("format_version") != 1
                or pending.get("recovery_vault_id") != vault.id
                or pending.get("recovery_key_id") != data["recovery_key_id"]
                or not isinstance(pending.get("machine_key_id"), str)
                or len(pending["machine_key_id"]) != 36
            ):
                raise ValueError
            machine_id, machine = pending["machine_key_id"], decoded(pending["key"])
        except OSError, ValueError, KeyError:
            raise Problem(
                "recovery_destination_exists", "目标文件不是可续接的恢复文件，未覆盖任何密钥"
            ) from None
    else:
        save_private(
            path,
            {
                "format_version": 1,
                "machine_key_id": machine_id,
                "key": encoded(machine),
                "recovery_vault_id": vault.id,
                "recovery_key_id": data["recovery_key_id"],
            },
        )
    original = vault.key_id
    added = 0
    for key_id, key in keys.items():
        existing = db.scalar(
            select(KeySlot).where(
                KeySlot.vault_id == vault.id,
                KeySlot.key_id == key_id,
                KeySlot.kind == "machine",
                KeySlot.wrapping_key_id == machine_id,
            )
        )
        if existing:
            try:
                restored = AESGCM(machine).decrypt(
                    existing.nonce,
                    existing.ciphertext,
                    aad("slot", vault.id, key_id, existing.id, "machine", machine_id),
                )
                if restored != key:
                    raise InvalidTag
            except InvalidTag:
                raise Problem("recovery_integrity", "已存在机器槽的认证失败，停止恢复") from None
            continue
        vault.key_id = key_id
        db.add(wrap_slot(vault, key, "machine", machine_id, machine))
        added += 1
    vault.key_id = original
    if added:
        vault.authorization_version += 1
    # Keep old machine slots until the operator verifies and retires the previous machine.
    return {
        "vault_id": vault.id,
        "machine_key_id": machine_id,
        "suspended": vault.suspended,
        "slots": len(keys),
        "slots_added": added,
        "resumed": resumed,
    }


def rotate_vault_key(db, owner_id, recovery_file):
    data, recovery = read_recovery(recovery_file)
    vault = db.scalar(select(Vault).where(Vault.owner_id == owner_id).with_for_update())
    if not vault or vault.id != data["vault_id"]:
        raise Problem("recovery_mismatch", "恢复材料不属于此保险库")
    old_id, old_key = vault.key_id, unlock(db, vault)
    recovery_slot = db.scalar(
        select(KeySlot).where(
            KeySlot.vault_id == vault.id,
            KeySlot.key_id == old_id,
            KeySlot.kind == "recovery",
            KeySlot.wrapping_key_id == data["recovery_key_id"],
        )
    )
    if not recovery_slot:
        raise Problem("recovery_incomplete", "恢复材料未覆盖当前主密钥")
    try:
        if (
            AESGCM(recovery).decrypt(
                recovery_slot.nonce,
                recovery_slot.ciphertext,
                aad(
                    "slot",
                    vault.id,
                    old_id,
                    recovery_slot.id,
                    recovery_slot.kind,
                    recovery_slot.wrapping_key_id,
                ),
            )
            != old_key
        ):
            raise InvalidTag
    except InvalidTag:
        raise Problem("recovery_integrity", "恢复材料认证失败") from None
    new_id, new_key = uid(), secrets.token_bytes(32)
    versions = db.execute(
        select(SecretVersion, SecretItem).join(SecretItem).where(SecretItem.vault_id == vault.id)
    ).all()
    nonce_set = set()
    for version, item in versions:
        previous_key = old_key if version.key_id == old_id else unlock(db, vault, version.key_id)
        identity = (vault.id, owner_id, item.id, version.version)
        dek = AESGCM(previous_key).decrypt(
            version.wrap_nonce, version.wrapped_dek, aad("dek", *identity, version.key_id)
        )
        nonce = secrets.token_bytes(12)
        while nonce in nonce_set:
            nonce = secrets.token_bytes(12)
        nonce_set.add(nonce)
        version.key_id, version.wrap_nonce = new_id, nonce
        version.wrapped_dek = AESGCM(new_key).encrypt(nonce, dek, aad("dek", *identity, new_id))
    # Model credentials share the vault recovery envelope and rotate with it.
    from .models import AssistantConnection

    connections = list(
        db.scalars(select(AssistantConnection).where(AssistantConnection.vault_id == vault.id))
    )
    for connection in connections:
        previous_key = old_key if connection.key_id == old_id else unlock(db, vault, connection.key_id)
        clear = AESGCM(previous_key).decrypt(
            connection.nonce,
            connection.ciphertext,
            aad("assistant", connection.id, vault.id, connection.key_id),
        )
        nonce = secrets.token_bytes(12)
        while nonce in nonce_set:
            nonce = secrets.token_bytes(12)
        nonce_set.add(nonce)
        connection.key_id, connection.nonce = new_id, nonce
        connection.ciphertext = AESGCM(new_key).encrypt(
            nonce, clear, aad("assistant", connection.id, vault.id, new_id)
        )
    from .models import EmbeddingProfile, ServiceIntegration, StorageConnection

    for model, namespace in ((StorageConnection, "storage"), (EmbeddingProfile, "embedding"), (ServiceIntegration, "service-integration")):
        for connection in db.scalars(select(model).where(model.vault_id == vault.id)):
            previous_key = old_key if connection.key_id == old_id else unlock(db, vault, connection.key_id)
            clear = AESGCM(previous_key).decrypt(
                connection.nonce,
                connection.ciphertext,
                aad(namespace, connection.id, vault.id, connection.key_id),
            )
            nonce = secrets.token_bytes(12)
            while nonce in nonce_set:
                nonce = secrets.token_bytes(12)
            nonce_set.add(nonce)
            connection.key_id, connection.nonce = new_id, nonce
            connection.ciphertext = AESGCM(new_key).encrypt(
                nonce, clear, aad(namespace, connection.id, vault.id, new_id)
            )
    machine_id, machine = read_machine()
    vault.key_id = new_id
    db.add(wrap_slot(vault, new_key, "machine", machine_id, machine))
    db.add(wrap_slot(vault, new_key, "recovery", data["recovery_key_id"], recovery))
    vault.authorization_version += 1
    return {"vault_id": vault.id, "versions_rewrapped": len(versions), "key_id": new_id}


def recover_vault(db, recovery_file):
    """Attach one user's recovery to the configured machine during a multi-user restore.

    Unlike recover-machine this never creates or replaces a machine file. Each user
    supplies their own offline material; no other vault's slots are changed.
    """
    data, recovery_key = read_recovery(recovery_file)
    vault = db.scalar(select(Vault).where(Vault.id == data["vault_id"]).with_for_update())
    if not vault:
        raise Problem("recovery_mismatch", "恢复材料不属于此数据库")
    machine_id, machine = read_machine()
    keys = {}
    for slot in db.scalars(select(KeySlot).where(KeySlot.vault_id == vault.id,
            KeySlot.kind == "recovery", KeySlot.wrapping_key_id == data["recovery_key_id"])):
        try:
            keys[slot.key_id] = AESGCM(recovery_key).decrypt(slot.nonce, slot.ciphertext,
                aad("slot", vault.id, slot.key_id, slot.id, slot.kind, slot.wrapping_key_id))
        except InvalidTag:
            raise Problem("recovery_integrity", "恢复材料认证失败") from None
    if vault.key_id not in keys:
        raise Problem("recovery_incomplete", "恢复材料未覆盖当前主密钥")
    original, added = vault.key_id, 0
    for key_id, key in keys.items():
        existing = db.scalar(select(KeySlot).where(KeySlot.vault_id == vault.id,
            KeySlot.key_id == key_id, KeySlot.kind == "machine", KeySlot.wrapping_key_id == machine_id))
        if existing:
            try:
                clear = AESGCM(machine).decrypt(existing.nonce, existing.ciphertext,
                    aad("slot", vault.id, key_id, existing.id, "machine", machine_id))
                if clear != key:
                    raise InvalidTag
            except InvalidTag:
                raise Problem("recovery_integrity", "已有机器槽认证失败") from None
        else:
            vault.key_id = key_id
            db.add(wrap_slot(vault, key, "machine", machine_id, machine))
            added += 1
    vault.key_id = original
    if added:
        vault.authorization_version += 1
    return {"vault_id": vault.id, "slots_added": added, "suspended": vault.suspended}


def retire_machine_slots(db, owner_id):
    vault = db.scalar(select(Vault).where(Vault.owner_id == owner_id).with_for_update())
    unlock(db, vault)
    machine_id, _ = read_machine()
    count = 0
    for slot in db.scalars(
        select(KeySlot).where(
            KeySlot.vault_id == vault.id, KeySlot.kind == "machine", KeySlot.wrapping_key_id != machine_id
        )
    ):
        db.delete(slot)
        count += 1
    vault.authorization_version += 1
    return {"retired_slots": count}
