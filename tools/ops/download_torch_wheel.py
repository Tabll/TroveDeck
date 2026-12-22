"""Bounded download of the checksum-pinned upstream CPU wheel."""

import hashlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

size = 196260555
expected = "35103e180214793207f95d7e12e100ecba3ace6f5fb37e1fcefbb07e096ed180"
url = "https://download.pytorch.org/whl/cpu/torch-2.14.1%2Bcpu-cp314-cp314-manylinux_2_28_x86_64.whl"
parts = Path(".local/torch-2.14.1-parts")
parts.mkdir(exist_ok=True)
ranges = [(start, min(start + 16 * 1024 * 1024, size) - 1) for start in range(0, size, 16 * 1024 * 1024)]


def download(part):
    start, end = part
    target = parts / str(start)
    if target.exists() and target.stat().st_size == end - start + 1:
        return
    headers = target.with_suffix(".headers")
    temporary = target.with_suffix(".partial")
    for attempt in range(4):
        result = subprocess.run(
            [
                "curl",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--connect-timeout",
                "20",
                "--max-time",
                "600",
                "--range",
                f"{start}-{end}",
                "--max-filesize",
                str(end - start + 1),
                "--dump-header",
                str(headers),
                "--output",
                str(temporary),
                url + f"?range={start}-{end}",
            ],
            capture_output=True,
        )
        if (
            result.returncode == 0
            and temporary.stat().st_size == end - start + 1
            and f"content-range: bytes {start}-{end}/{size}" in headers.read_text().lower()
        ):
            temporary.replace(target)
            headers.unlink()
            print("wheel_range_complete", start, flush=True)
            return
    raise RuntimeError("Wheel range download failed: " + str(start))


with ThreadPoolExecutor(max_workers=6) as pool:
    list(pool.map(download, ranges))
output = Path("services/models/vendor/torch-2.14.1+cpu-cp314-cp314-manylinux_2_28_x86_64.whl")
output.parent.mkdir(exist_ok=True)
digest = hashlib.sha256()
with output.with_suffix(".partial").open("wb") as stream:
    for start, end in ranges:
        with (parts / str(start)).open("rb") as source:
            while block := source.read(1024 * 1024):
                stream.write(block)
                digest.update(block)
if digest.hexdigest() != expected:
    raise SystemExit("Wheel checksum mismatch; nothing published.")
output.with_suffix(".partial").replace(output)
print("OFFICIAL_CPU_WHEEL_VERIFIED", flush=True)
