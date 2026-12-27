"""Bounded parser child process. Only structured results travel back to the Worker."""

import json
import resource
import sys
from contextlib import redirect_stdout
from pathlib import Path

from .common import Problem
from .document_structure import CHUNK_VERSION
from .parsers import parse


def main():
    # macOS rejects RLIMIT_AS for this Python runtime; deployed Linux workers
    # retain both the address-space limit and their container memory limit.
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024 * 1024, 1536 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (240, 240))
    try:
        with redirect_stdout(sys.stderr):
            path = Path(sys.argv[1])
            visual = "--images" in sys.argv[2:]
            try:
                version = sys.argv[sys.argv.index("--structure") + 1] if "--structure" in sys.argv[2:] else CHUNK_VERSION
                chunks = parse(path, structure_version=version)
            except Problem as error:
                if not visual or error.code != "no_extractable_text":
                    raise
                chunks = []
            if visual:
                from .embedding_images import visual_chunks
                chunks += visual_chunks(path)
            if not chunks:
                raise Problem("no_extractable_text", "资料没有可提取的文本或图片")
            result = {"chunks": chunks}
    except Problem as error:
        result = {"error": error.code}
    except Exception:
        result = {"error": "invalid_document"}
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
