"""Export every frozen model dependency, including the direct CPU Torch wheel, for audit."""

import argparse
import re
from pathlib import Path
from urllib.parse import unquote

PIN = re.compile(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)\Z")
TORCH = re.compile(
    r"torch @ https://download\.pytorch\.org/whl/cpu/torch-"
    r"([0-9.]+)\+cpu-[A-Za-z0-9_.-]+\.whl#sha256=[a-f0-9]{64}\Z"
)


def export(root: Path) -> str:
    constraints = root / "services/models/constraints.txt"
    requirements = root / "services/models/requirements.txt"
    pins = {}
    for raw in constraints.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = PIN.fullmatch(line)
        if not match:
            raise ValueError("Unpinned model constraint; update the audit export explicitly.")
        name, version = match.groups()
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        if normalized in pins:
            raise ValueError("Duplicate model constraint.")
        pins[normalized] = version
    torch_seen = False
    for raw in requirements.read_text().splitlines():
        line = unquote(raw.strip())
        if not line or line.startswith("#") or line.startswith("--extra-index-url "):
            continue
        torch = TORCH.fullmatch(line)
        if torch:
            # Advisories apply to the public package version, including its CPU distribution.
            if torch_seen:
                raise ValueError("Duplicate Torch wheel requirement.")
            if "torch" in pins and pins["torch"] not in {torch.group(1), torch.group(1) + "+cpu"}:
                raise ValueError("Torch wheel and frozen constraint do not agree.")
            pins["torch"] = torch.group(1)
            torch_seen = True
            continue
        match = PIN.fullmatch(line)
        if not match:
            raise ValueError("Unsupported model requirement; it must not be skipped by the audit.")
        name, version = match.groups()
        if pins.get(re.sub(r"[-_.]+", "-", name).lower()) != version:
            raise ValueError("Model requirements and frozen constraints do not agree.")
    if not torch_seen:
        raise ValueError("Expected one checksum-pinned CPU Torch wheel.")
    return "".join(f"{name}=={version}\n" for name, version in sorted(pins.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    content = export(Path(__file__).resolve().parents[2])
    args.output.write_text(content)
    print(f"Exported {len(content.splitlines())} pinned model dependencies for audit.")
