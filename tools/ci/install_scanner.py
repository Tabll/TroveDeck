"""Install a pinned official scanner release after checking its SHA-256 digest."""

import argparse
import hashlib
import platform
import subprocess
import tarfile
import tempfile
from pathlib import Path

TOOLS = {
    "gitleaks": {
        "repository": "gitleaks/gitleaks",
        "version": "8.30.1",
        "Linux-x86_64": (
            "linux_x64",
            "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
        ),
        "Darwin-arm64": (
            "darwin_arm64",
            "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
        ),
    },
    "actionlint": {
        "repository": "rhysd/actionlint",
        "version": "1.7.12",
        "Linux-x86_64": (
            "linux_amd64",
            "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
        ),
        "Darwin-arm64": (
            "darwin_arm64",
            "aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f",
        ),
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=TOOLS)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    config = TOOLS[args.tool]
    target = platform.system() + "-" + platform.machine()
    if target not in config:
        raise SystemExit("Unsupported scanner platform: " + target)
    architecture, checksum = config[target]
    version = config["version"]
    filename = f"{args.tool}_{version}_{architecture}.tar.gz"
    url = f"https://github.com/{config['repository']}/releases/download/v{version}/{filename}"
    args.directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as stage:
        archive = Path(stage) / filename
        subprocess.run(
            [
                "curl",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "3",
                "--max-time",
                "120",
                "--output",
                str(archive),
                url,
            ],
            check=True,
        )
        with archive.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != checksum:
            raise SystemExit("Scanner archive SHA-256 does not match the pinned release.")
        with tarfile.open(archive, "r:gz") as tar:
            member = tar.getmember(args.tool)
            if not member.isfile():
                raise SystemExit("Expected a regular executable in scanner archive.")
            stream = tar.extractfile(member)
            if stream is None:
                raise SystemExit("Scanner executable is missing.")
            executable = args.directory / args.tool
            executable.write_bytes(stream.read())
            executable.chmod(0o755)
    print(f"Installed {args.tool} {version}; SHA-256 verified.")


if __name__ == "__main__":
    main()
