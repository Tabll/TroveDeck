"""Isolated memory/context preview on 18059. Synthetic accounts and SSE only."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.dev import assistant_preview as preview  # noqa: E402

preview.COMPOSER = True
preview.PORT = 18059
preview.DATABASE = "kc_memory_preview_20261108"
preview.ROOT = ".local/memory-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}",
    KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source",
    KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
)

if __name__ == "__main__":
    import uvicorn
    app = preview.initialize()
    uvicorn.run(app, host="127.0.0.1", port=preview.PORT, access_log=False)
