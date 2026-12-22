"""Audit every uv.lock registry entry, including dependencies for other platforms."""

import argparse
import ast
import hashlib
import json
import re
import subprocess
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.request import urlopen

from tools.ci.dependency_audit import ROOT, assess, finish, package_name, scan
from tools.ci.model_requirements import PIN

# GHSA-rr9w-vmjp-9cg9. This exception cannot be reused by the model audit.
REVIEWED = {"package": "pillow", "version": "13.0.0", "id": "CVE-2026-137940"}
EXPIRES = date(2027, 1, 15)
FORBIDDEN = re.compile(r"\b(?:ImageMath|_imagingmath)\b", re.IGNORECASE)


def export(lock: dict) -> tuple[str, str]:
    """Remove platform markers for auditing only. Reject unknown sources and incomplete hashes."""
    pins, requirements = [], []
    for package in lock["package"]:
        if package["source"] == {"editable": "."} and package["name"] == "knowledgecenter":
            continue
        pin = f"{package_name(package['name'])}=={package['version']}"
        if not PIN.fullmatch(pin) or package["source"] != {"registry": "https://pypi.org/simple"}:
            raise ValueError("Unsupported dependency in uv.lock. Review the audit export.")
        files = list(package.get("wheels", []))
        if "sdist" in package:
            files.append(package["sdist"])
        if not files or not all(re.fullmatch(r"sha256:[a-f0-9]{64}", f["hash"]) for f in files):
            raise ValueError(f"Missing or invalid SHA-256 for {pin}.")
        pins.append(pin)
        requirements.append(pin + "".join(f" --hash={f['hash']}" for f in files))
    return "\n".join(pins) + "\n", "\n".join(requirements) + "\n"


def forbid_image_math(root: Path) -> None:
    for directory in ("src", "services", "deploy", "migrations", "tests", "tools/ops", "tools/dev"):
        for path in (root / directory).rglob("*.py"):
            source = path.read_text()
            # Include aliases, attribute access, and literal module paths used by dynamic imports.
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.alias):
                    value = node.name
                elif isinstance(node, ast.ImportFrom):
                    value = node.module or ""
                elif isinstance(node, ast.Attribute):
                    value = node.attr
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    value = node.value
                else:
                    continue
                if FORBIDDEN.search(value):
                    raise ValueError(
                        f"Pillow ImageMath is forbidden in {path.relative_to(root)}:{node.lineno}."
                    )


def pillow_policy(root: Path, today: date, fixes: list[str]) -> str:
    if today >= EXPIRES or fixes:
        raise ValueError("Pillow review expired or a fix was reported. Upgrade and remove the exception.")
    forbid_image_math(root)
    # The advisory can list a fixed version before wheels ship, or the scanner can lag PyPI.
    with urlopen("https://pypi.org/pypi/pillow/json", timeout=20) as response:
        info = json.load(response)["info"]
    if info["name"].lower() != "pillow" or info["version"] != REVIEWED["version"]:
        raise ValueError("Pillow release changed on PyPI. Upgrade and review the exception.")
    return (
        f"Temporary exception for {REVIEWED['id']} on Pillow {info['version']}. "
        f"ImageMath is prohibited. Recheck on any new release or by {EXPIRES} UTC."
    )


def run(report_dir: Path) -> int:
    report_dir.mkdir(parents=True, exist_ok=True)
    report_file = report_dir / "python-audit.json"
    requirements = report_dir / "python-requirements.txt"
    report_file.unlink(missing_ok=True)
    requirements.unlink(missing_ok=True)
    now = datetime.now(UTC)
    result = {"scanned_at": now.isoformat(timespec="seconds")}
    code = 2
    try:
        subprocess.run(["uv", "lock", "--check"], cwd=ROOT, check=True)
        content = (ROOT / "uv.lock").read_bytes()
        result["lock_sha256"] = hashlib.sha256(content).hexdigest()
        pins, hashed = export(tomllib.loads(content.decode()))
        requirements.write_text(hashed)
        report, status = scan(requirements, report_file, hashes=True)
        needs_review = f"pillow=={REVIEWED['version']}" in pins.splitlines()
        baseline = {"schema_version": 1, "findings": [REVIEWED] if needs_review else []}
        result.update(assess(report, baseline, pins, status))
        if needs_review:
            fixes = [
                v for row in result["findings"] if row["status"] == "baseline" for v in row["fix_versions"]
            ]
            result["policy"] = pillow_policy(ROOT, datetime.now(UTC).date(), fixes)
        code = 1 if result["new"] else 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        SyntaxError,
        subprocess.CalledProcessError,
    ) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    return finish(report_dir, "python", "Python dependency audit", result, code)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", required=True, type=Path)
    raise SystemExit(run(parser.parse_args().report_dir))
