"""Build a synthetic full checkpoint from the explicitly exported restore test fixture.

The vectors are fixed dummy vectors for storage verification, not model-quality evidence.
Uses only temporary local containers with no published ports; never contacts production.
"""

import argparse
import base64
import json
import os
import subprocess
import tarfile
from pathlib import Path
from uuid import uuid4

from knowledgecenter.backup_crypto import encrypt, keypair
from knowledgecenter.checkpoint_images import QDRANT_IMAGE, QDRANT_SOURCES

ROOT = Path(__file__).resolve().parents[2]


def run(args):
    result = subprocess.run(args, capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError("Synthetic fixture command failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--service-image", default="knowledgecenter/service:0.1.0")
    parser.add_argument("--qdrant-image", choices=QDRANT_SOURCES, default=QDRANT_IMAGE)
    args = parser.parse_args()
    stage = args.directory.resolve()
    if stage.parent != ROOT / ".local/qa" or not stage.name.startswith("restore-fixture-"):
        raise ValueError("Only an exported local synthetic fixture is allowed")
    state = json.loads((stage / "state.json").read_text())
    if state["label"] != "验收·合成数据 local-restore":
        raise ValueError("Synthetic fixture label required")
    os.umask(0o077)
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]
    )
    if os.environ.get("DOCKER_HOST") or not endpoint.decode().strip().startswith("unix://"):
        raise ValueError("Local Docker context required")
    storage = stage / "data/qdrant"
    storage.mkdir(mode=0o700, parents=True)
    prefix = "kc-fixture-" + uuid4().hex[:12]
    network, qdrant, seed = prefix + "-net", prefix + "-qdrant", prefix + "-seed"
    created_network = False
    seed_code = """
import json, time
from qdrant_client import QdrantClient, models as m
client = QdrantClient(url="http://qdrant:6333", timeout=20)
for attempt in range(60):
    try:
        client.get_collections()
        break
    except Exception:
        time.sleep(1)
else:
    raise RuntimeError("index_not_ready")
manifest = json.load(open("/fixture/manifest.json"))
client.create_collection(manifest["collection"], vectors_config={"dense": m.VectorParams(size=1024, distance=m.Distance.COSINE)}, sparse_vectors_config={"sparse": m.SparseVectorParams()})
rows = json.load(open("/fixture/chunks.json"))
client.upsert(manifest["collection"], points=[m.PointStruct(id=row["id"], vector={"dense": [1.0] + [0.0] * 1023, "sparse": m.SparseVector(indices=[1], values=[1.0])}, payload={key:value for key,value in row.items() if key != "id"}) for row in rows], wait=True)
assert client.count(manifest["collection"], exact=True).count == len(rows)
"""
    try:
        run(
            [
                "docker",
                "network",
                "create",
                "--internal",
                "--label",
                "knowledgecenter.restore-fixture",
                network,
            ]
        )
        created_network = True
        run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                qdrant,
                "--network",
                network,
                "--network-alias",
                "qdrant",
                "--pull",
                "never",
                "--memory",
                "512m",
                "--cpus",
                "1",
                "--pids-limit",
                "80",
                "-e",
                "QDRANT__TELEMETRY_DISABLED=true",
                "-v",
                str(storage) + ":/qdrant/storage",
                args.qdrant_image,
            ]
        )
        run(
            [
                "docker",
                "run",
                "--name",
                seed,
                "--network",
                network,
                "--pull",
                "never",
                "--read-only",
                "--user",
                "0",
                "--memory",
                "512m",
                "--cpus",
                "1",
                "--pids-limit",
                "80",
                "-v",
                str(stage) + ":/fixture:ro",
                args.service_image,
                "python",
                "-c",
                seed_code,
            ]
        )
        run(["docker", "stop", qdrant])
        image_id = subprocess.check_output(
            ["docker", "container", "inspect", "--format", "{{.Image}}", qdrant], text=True
        ).strip()
        manifest_path = stage / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["images"] = {args.qdrant_image: image_id}
        manifest_path.write_text(json.dumps(manifest, indent=2))
        (stage / "compose.yml").write_text(
            "# Synthetic restoration fixture; no deployable services\nservices: {}\n"
        )
        archive = stage / "fixture.tar.gz"
        with tarfile.open(archive, "x:gz") as tar:
            for name in ["manifest.json", "postgres.dump", "compose.yml", "source", "data/qdrant"]:
                tar.add(stage / name, arcname=name)
        keypair(stage / "envelope")
        public = json.loads((stage / "envelope/backup-public.json").read_text())
        with archive.open("rb") as source, (stage / "fixture.kcb").open("xb") as output:
            encrypt(source, output, base64.b64decode(public["public_key"]))
        archive.unlink()
        print("Synthetic full checkpoint prepared:", (stage / "fixture.kcb").relative_to(ROOT))
    finally:
        for name in [seed, qdrant]:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        if created_network:
            subprocess.run(["docker", "network", "rm", network], capture_output=True)


if __name__ == "__main__":
    main()
