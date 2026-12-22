"""Fetch and verify the official AMD64 image without changing a Docker daemon's registry settings."""

import concurrent.futures
import gzip
import hashlib
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[2] / ".local/postgres18-image"
root.mkdir(parents=True, exist_ok=True)
repo = "library/postgres"
registry = "https://registry-1.docker.io/v2/" + repo


def curl(url, *, output=None, headers=(), timeout=180):
    command = [
        "curl",
        "-fsSL",
        "--connect-timeout",
        "20",
        "--max-time",
        str(timeout),
        "--retry",
        "3",
        "--config",
        "-",
    ]
    if output:
        command += ["-o", str(output)]
    # Authentication stays out of the process arguments and tool results.
    config = "\n".join('header = "' + value + '"' for value in headers)
    result = subprocess.run(command + [url], input=config.encode(), capture_output=True)
    if result.returncode:
        raise RuntimeError("Official image download failed: curl=" + str(result.returncode))
    return result.stdout


token = json.loads(
    curl("https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/postgres:pull")
)["token"]
auth = "Authorization: Bearer " + token
accept = "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
index = json.loads(curl(registry + "/manifests/18.6-alpine", headers=[auth, accept]))
selected = next(
    item
    for item in index["manifests"]
    if item["platform"].get("architecture") == "amd64" and item["platform"].get("os") == "linux"
)
manifest_bytes = curl(registry + "/manifests/" + selected["digest"], headers=[auth, accept])
assert "sha256:" + hashlib.sha256(manifest_bytes).hexdigest() == selected["digest"]
manifest = json.loads(manifest_bytes)
(root / "upstream-manifest.json").write_bytes(manifest_bytes)
(root / "upstream-digest.txt").write_text(selected["digest"] + "\n")


def blob(descriptor):
    digest, size = descriptor["digest"].split(":")[1], descriptor["size"]
    target = root / digest
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
        return target
    parts = root / (digest + ".parts")
    parts.mkdir(exist_ok=True)
    step = 8 * 1024 * 1024

    def part(start):
        end = min(start + step, size) - 1
        path = parts / str(start)
        if not path.exists() or path.stat().st_size != end - start + 1:
            curl(
                registry + "/blobs/sha256:" + digest,
                output=path,
                headers=[auth, f"Range: bytes={start}-{end}"],
                timeout=300,
            )
        if path.stat().st_size != end - start + 1:
            raise RuntimeError("Official blob range length mismatch")
        print("blob_range_complete", digest[:12], start, flush=True)
        return path

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        ordered = list(pool.map(part, range(0, size, step)))
    with target.open("wb") as output:
        for path in ordered:
            with path.open("rb") as stream:
                shutil.copyfileobj(stream, output)
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        target.unlink()
        raise RuntimeError("Official image blob checksum mismatch")
    return target


config = blob(manifest["config"])
config_data = json.loads(config.read_bytes())
assert config_data["architecture"] == "amd64" and config_data["os"] == "linux"
layers = []
for position, descriptor in enumerate(manifest["layers"]):
    compressed = blob(descriptor)
    unpacked = root / (compressed.name + ".tar")
    with gzip.open(compressed, "rb") as source, unpacked.open("wb") as destination:
        shutil.copyfileobj(source, destination)
    assert (
        "sha256:" + hashlib.sha256(unpacked.read_bytes()).hexdigest()
        == config_data["rootfs"]["diff_ids"][position]
    )
    layers.append(unpacked)
save_manifest = [
    {"Config": config.name + ".json", "RepoTags": ["postgres:18.6-alpine"], "Layers": [p.name for p in layers]}
]
(root / "manifest.json").write_text(json.dumps(save_manifest))
archive = root.parent / "postgres-amd64.tar"
with tarfile.open(archive, "w") as tar:
    tar.add(config, arcname=config.name + ".json")
    tar.add(root / "manifest.json", arcname="manifest.json")
    for layer in layers:
        tar.add(layer, arcname=layer.name)
print(
    "Official AMD64 PostgreSQL image verified",
    selected["digest"],
    "archive_bytes",
    archive.stat().st_size,
    flush=True,
)
