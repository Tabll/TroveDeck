"""Dedicated native ASR fixture; only synthetic audio and an isolated database."""

import os

from tools.dev import speech_preview

preview = speech_preview.preview
preview.PORT = 18065
preview.DATABASE = "kc_ios_speech_preview_20261117"
preview.ROOT = ".local/ios-speech-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}", KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source", KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(speech_preview.initialize(), host="127.0.0.1", port=preview.PORT, access_log=False)
