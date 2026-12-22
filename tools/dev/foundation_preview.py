"""Isolated assistant operations preview on 18060. Synthetic providers only."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.dev import assistant_preview as preview  # noqa: E402

preview.COMPOSER = True
preview.PORT = 18060
preview.DATABASE = "kc_foundation_preview_20261108"
preview.ROOT = ".local/foundation-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}",
    KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source",
    KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
)

if __name__ == "__main__":
    import uvicorn
    application = preview.initialize()
    uvicorn.run(application, host="127.0.0.1", port=preview.PORT, access_log=False)
