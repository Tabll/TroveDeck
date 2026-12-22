"""Run a reviewed Python operations script on the project server, never log secrets."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shlex
import subprocess
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("script", type=Path)
    parser.add_argument("--sudo", action="store_true")
    parser.add_argument("--output-file", type=Path)
    parser.add_argument("--script-arg", action="append", default=[])
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    script = base64.b64encode(args.script.read_bytes()).decode("ascii")
    command = "python3 -c " + shlex.quote(
        "import base64,sys;sys.argv="
        + repr([args.script.name, *args.script_arg])
        + ";exec(compile(base64.b64decode("
        + repr(script)
        + "),'<ops>','exec'))"
    )
    input_bytes = b""
    if args.sudo:
        config = json.loads((root / ".local/access/servers.json").read_text())
        profile = next(s for s in config["servers"] if s["ssh_alias"] == "kc-local")
        input_bytes = (profile["password"] + "\n").encode()
        command = "sudo -S -p '' " + command
    output = None
    if args.output_file:
        args.output_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(args.output_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        output = os.fdopen(descriptor, "wb")
    result = subprocess.run(
        ["ssh", "-F", str(root / ".local/access/ssh_config"), "kc-local", command],
        input=input_bytes,
        check=False,
        stdout=output,
    )
    if output:
        output.close()
        if result.returncode:
            args.output_file.unlink()
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
