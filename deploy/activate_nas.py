"""Rebind only the two application containers after the host NAS mount is ready."""

import subprocess
import sys
from pathlib import Path

from backup import COMPOSE, storage_configuration

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from knowledgecenter.storage_guard import require_nas_mount


def main():
    config = storage_configuration()
    if config["KB_STORAGE_MODE"] != "nas":
        return
    require_nas_mount(Path(config["KB_SOURCE_DIRECTORY"]), config["KB_SOURCE_STORAGE_ID"])
    subprocess.run(
        COMPOSE + ["up", "-d", "--no-deps", "--force-recreate", "--no-build", "--pull", "never",
                   "--wait", "--wait-timeout", "180", "kb-service", "kb-worker"],
        check=True,
    )
    for component in ("kb-service", "kb-worker"):
        subprocess.run(COMPOSE + ["exec", "-T", component, "python", "-c",
                                  "from knowledgecenter.knowledge import check_source; check_source()"],
                       check=True)
    print("KnowledgeCenter NAS bindings verified.")


if __name__ == "__main__":
    main()
