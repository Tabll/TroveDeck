"""Pinned vector-store images shared by host-side checkpoint and restore tools."""

QDRANT_IMAGE = "qdrant/qdrant:v1.20.4"
PREVIOUS_QDRANT_IMAGE = "qdrant/qdrant:v1.19.2"
QDRANT_SOURCES = (PREVIOUS_QDRANT_IMAGE, QDRANT_IMAGE)


def source_qdrant_image(manifest: dict) -> str:
    # Early synthetic format-1 archives predate the images field.
    if "images" not in manifest:
        return PREVIOUS_QDRANT_IMAGE
    images = manifest["images"]
    if not isinstance(images, dict):
        raise ValueError("invalid_checkpoint_images")
    sources = [name for name in images if name.startswith("qdrant/qdrant:")]
    if len(sources) != 1 or sources[0] not in QDRANT_SOURCES:
        raise ValueError("unsupported_checkpoint_qdrant_image")
    return sources[0]
