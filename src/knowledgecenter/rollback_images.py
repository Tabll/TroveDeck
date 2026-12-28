"""Read only app tag metadata. Only exact, reviewed tags may ever reach Docker image rm."""

import re
import subprocess
from dataclasses import dataclass

ROLES = ("service", "worker")
REPOSITORIES = {role: "knowledgecenter/" + role for role in ROLES}
ACTIVE = {repo + ":0.1.0" for repo in REPOSITORIES.values()}
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
ROLLBACK = re.compile(r"knowledgecenter/(service|worker):rollback-([0-9]{8}T[0-9]{6}Z)")
# Old one-off application releases. Never infer a revision, nor touch :before-<UTC>,
# :nas-rollback-*, model tags or releases outside an operator-supplied revision list.
LEGACY = re.compile(r"knowledgecenter/(service|worker):before-[a-z]+-([a-f0-9]{12})")


def label(role, stamp):
    return REPOSITORIES[role] + ":rollback-" + stamp


def docker(*args):
    result = subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=60)
    return result.stdout.splitlines()


@dataclass
class Images:
    tags: dict[str, str]
    used: set[str]
    references: set[str]

    @classmethod
    def read(cls, *, include_models=False):
        tags = {}
        repositories = set(REPOSITORIES.values())
        if include_models:
            repositories.add("knowledgecenter/models")
        for line in docker(
            "image", "ls", "--all", "--no-trunc", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}"
        ):
            tag, image = line.split()
            tag = tag.removeprefix("docker.io/")
            if tag.split(":")[0] not in repositories or tag.endswith(":<none>"):
                continue
            if not DIGEST.fullmatch(image) or tags.setdefault(tag, image) != image:
                raise ValueError("ambiguous_application_image")
        if not ACTIVE <= tags.keys():
            raise ValueError("missing_current_image")
        ids = docker("ps", "--all", "--no-trunc", "--quiet")
        if not all(re.fullmatch("[0-9a-f]{64}", cid) for cid in ids):
            raise ValueError("ambiguous_container_id")
        used, references = set(), set()
        for offset in range(0, len(ids), 100):
            batch = ids[offset : offset + 100]
            lines = docker("container", "inspect", "--format", "{{.Image}} {{.Config.Image}}", *batch)
            if len(lines) != len(batch):
                raise ValueError("container_inventory_changed")
            for line in lines:
                image, reference = line.split(maxsplit=1)
                if not DIGEST.fullmatch(image):
                    raise ValueError("ambiguous_container_image")
                used.add(image)
                references.add(reference.removeprefix("docker.io/"))
        return cls(tags, used, references)

    def validate(self, drop):
        """Allow redundant aliases of an in-use image, never its container tag or its last alias."""
        surviving = {name: image for name, image in self.tags.items() if name not in drop}
        for tag, image in drop.items():
            if not (ROLLBACK.fullmatch(tag) or LEGACY.fullmatch(tag)):
                raise ValueError("unmanaged_image_tag")
            if self.tags.get(tag) != image or tag in self.references:
                raise ValueError("image_changed_or_referenced")
            if image in self.used and image not in surviving.values():
                raise ValueError("image_in_use")
            if LEGACY.fullmatch(tag) and (
                image in self.used
                or image in {self.tags[a] for a in ACTIVE}
                or not any(
                    image == other
                    and name.partition(":")[0] == tag.partition(":")[0]
                    and not (ROLLBACK.fullmatch(name) or LEGACY.fullmatch(name))
                    for name, other in surviving.items()
                )
            ):
                raise ValueError("unsafe_legacy_alias")

    def remove(self, tag, pending):
        current = Images.read()
        if current.tags != self.tags:
            raise ValueError("application_images_changed")
        current.validate(pending)
        if docker("image", "inspect", "--format", "{{.Id}}", tag) != [pending[tag]]:
            raise ValueError("rollback_image_changed")
        docker("image", "rm", "--no-prune", tag)
        del self.tags[tag]
        del pending[tag]
