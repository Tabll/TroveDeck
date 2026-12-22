"""Checkpoint paths and database integrity must be validated before any restore service starts."""

import hashlib
import importlib.util
import io
import json
import tarfile
from pathlib import Path

import pytest

from knowledgecenter.checkpoint_images import (
    PREVIOUS_QDRANT_IMAGE,
    QDRANT_IMAGE,
    QDRANT_SOURCES,
    source_qdrant_image,
)

spec = importlib.util.spec_from_file_location("restore_checkpoint", Path("tools/ops/restore_checkpoint.py"))
restore_checkpoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore_checkpoint)


def test_vector_checkpoint_sources_and_runtime_pins():
    assert source_qdrant_image({}) == PREVIOUS_QDRANT_IMAGE
    for source in QDRANT_SOURCES:
        manifest = {"images": {"postgres:18.6-alpine": "pg", source: "index"}}
        assert source_qdrant_image(manifest) == source
    assert restore_checkpoint.QDRANT_IMAGE == QDRANT_IMAGE
    assert f"image: {QDRANT_IMAGE}\n" in Path("deploy/compose.yml").read_text()
    assert f'"{QDRANT_IMAGE}"' in Path("tools/ops/verify_nas_runtime.py").read_text()


@pytest.mark.parametrize("images", [
    None, {}, {"arbitrary/image:latest": "x"}, {"qdrant/qdrant:v9.0.0": "x"},
    {PREVIOUS_QDRANT_IMAGE: "a", QDRANT_IMAGE: "b"},
])
def test_reject_unsupported_or_ambiguous_vector_checkpoint(images):
    with pytest.raises(ValueError):
        source_qdrant_image({"images": images})


@pytest.mark.parametrize("fault", [None, "traversal", "symlink", "duplicate", "dump_checksum"])
def test_checkpoint_rejects_unsafe_members_and_wrong_dump(tmp_path, fault):
    output = tmp_path / "out"
    output.mkdir()
    archive_path = tmp_path / "test.tar.gz"
    manifest = {
        "format": 1,
        "kind": "full",
        "machine_key_included": False,
        "collection": "kb_chunks_bgem3_v1",
        "model_revision": "a" * 40,
        "postgres_dump_sha256": hashlib.sha256(b"synthetic").hexdigest(),
    }
    with tarfile.open(archive_path, "w:gz") as archive:
        for name in ["source", "data/qdrant"]:
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE
            archive.addfile(member)
        for name, data in [
            ("postgres.dump", b"wrong" if fault == "dump_checksum" else b"synthetic"),
            ("compose.yml", b"services: {}"),
            ("manifest.json", json.dumps(manifest).encode()),
        ]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
        if fault in {"traversal", "symlink", "duplicate"}:
            member = tarfile.TarInfo(
                {"traversal": "source/../../escape", "symlink": "source/link", "duplicate": "postgres.dump"}[
                    fault
                ]
            )
            if fault == "symlink":
                member.type, member.linkname = tarfile.SYMTYPE, "/etc/passwd"
            archive.addfile(member)
    if fault:
        with pytest.raises(ValueError):
            restore_checkpoint.extract_checkpoint(archive_path, output)
        assert not (tmp_path / "escape").exists()
        if fault != "dump_checksum":
            assert not list(output.iterdir())
    else:
        assert restore_checkpoint.extract_checkpoint(archive_path, output) == manifest
        assert (output / "postgres.dump").stat().st_mode & 0o077 == 0
