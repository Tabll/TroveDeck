"""Check public image download in a disposable service-image container, without live mounts."""

import datetime as dt
import json
import subprocess
from pathlib import Path
from uuid import uuid4

PROBE = """
import base64, hashlib, json, logging
from knowledgecenter.article_images import download_image
from knowledgecenter.article_content import validate_image_url
logging.disable(logging.CRITICAL)
value=download_image('https://www.python.org/static/community_logos/python-logo.png')
assert validate_image_url(value)==value
raw=base64.b64decode(value.split(',',1)[1])
print(json.dumps({'public_https_image_download':True, 'raster_validation':True,
                 'bytes':len(raw), 'sha256':hashlib.sha256(raw).hexdigest()}))
"""


def main():
    name = "kc-article-image-probe-" + uuid4().hex[:12]
    try:
        result = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--name",
                name,
                "--pull",
                "never",
                "--read-only",
                "--memory",
                "256m",
                "--cpus",
                "0.5",
                "--pids-limit",
                "64",
                "--tmpfs",
                "/tmp:size=16m",
                "knowledgecenter/service:0.1.0",
                "python",
                "-c",
                PROBE,
            ],
            capture_output=True,
            text=True,
            timeout=90,
            check=True,
        )
        report = json.loads(result.stdout.strip())
        report.update(
            status="success",
            live_database_modified=False,
            live_volumes_mounted=False,
            completed_at=dt.datetime.now(dt.UTC).isoformat(),
        )
        Path("/srv/knowledgecenter/reports/article-image-verification.json").write_text(
            json.dumps(report, indent=2)
        )
        print(json.dumps(report, indent=2))
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


if __name__ == "__main__":
    main()
