"""Check repository file boundaries, open-source privacy hygiene, and PR titles."""

import argparse
import ipaddress
import json
import re
import subprocess
from pathlib import Path, PurePosixPath

TITLE = re.compile(
    r"(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"\([a-z0-9][a-z0-9._/-]*\)!?: [A-Za-z][ -~]+\Z"
)
PRIVATE_ROOTS = {".local", "data", "models", "backups", "runtime", ".venv", "node_modules"}
PRIVATE_NAMES = {
    "servers.json",
    "server_access.md",
    "knowledgecenter-login.json",
    "trovedeck-login.json",
    "initial-login.json",
    "vault-machine.json",
    "vault-recovery.json",
    "backup-recovery.json",
    "nas-smb.credentials",
    "compose.env",
    "ssh_config",
}
PRIVATE_SUFFIXES = {".key", ".pem", ".p8", ".p12", ".pfx", ".dump", ".snapshot", ".sqlite", ".sqlite3", ".kcb"}
SKIP_CONTENT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".ico", ".pdf", ".cer", ".lock"}
SKIP_CONTENT_NAMES = {"uv.lock", "package-lock.json"}
USER_HOME_PATH = re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/([A-Za-z][A-Za-z0-9._-]*)")
ALLOWED_HOME_PLACEHOLDERS = {"user", "ubuntu", "deploy", "runner", "app", "example", "alice", "bob"}
PRIVATE_KEY_HEADER = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
IPV4_TOKEN = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")
DOC_AND_CONFIG_ROOTS = {"docs", "deploy", "config"}
DOC_ROOT_FILES = {"README.md", "AGENTS.md", "TODO.md", "CONTRIBUTING.md", "SECURITY.md"}
ALLOWED_PUBLIC_DOC_IPS = {"1.1.1.1", "8.8.8.8", "93.184.215.14", "93.184.216.34"}
DOC_IP_NETWORKS = (
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
)


def restricted(path: str) -> bool:
    item = PurePosixPath(path)
    name = item.name.lower()
    env_file = name == ".env" or (name.startswith(".env.") and not name.endswith(".example"))
    return (
        item.parts[0] in PRIVATE_ROOTS
        or item.parts[:3] == ("services", "models", "vendor")
        or item.parts[:3] == ("docs", "operations", "reports")
        or name in PRIVATE_NAMES
        or (name.endswith(".json") and (
            "-vault-recovery" in name or name.startswith(("trovedeck-recovery", "knowledgecenter-recovery"))
        ))
        or item.suffix.lower() in PRIVATE_SUFFIXES
        or name.startswith(("id_rsa", "id_ed25519"))
        or env_file
    )


def _is_disallowed_public_ip(text: str) -> bool:
    if text in ALLOWED_PUBLIC_DOC_IPS:
        return False
    addr = ipaddress.ip_address(text)
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return False
    return not any(addr in net for net in DOC_IP_NETWORKS)


def content_issues(path: str, text: str) -> list[str]:
    item = PurePosixPath(path)
    if item.name in SKIP_CONTENT_NAMES or item.suffix.lower() in SKIP_CONTENT_SUFFIXES:
        return []
    issues: list[str] = []
    for match in USER_HOME_PATH.finditer(text):
        if match.group(1).lower() not in ALLOWED_HOME_PLACEHOLDERS:
            issues.append(f"{path}: personal home path pattern detected ({match.group(0)})")
            break
    if PRIVATE_KEY_HEADER.search(text):
        issues.append(f"{path}: private key block header detected")
    if item.parts[0] in DOC_AND_CONFIG_ROOTS or path in DOC_ROOT_FILES:
        for match in IPV4_TOKEN.finditer(text):
            candidate = match.group(0)
            if _is_disallowed_public_ip(candidate):
                issues.append(f"{path}: non-documentation public IPv4 detected ({candidate})")
                break
    return issues


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", action="store_true")
    parser.add_argument("--event", type=Path)
    args = parser.parse_args()
    if args.files:
        files = [p for p in subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0") if p]
        rejected = [path for path in files if restricted(path)]
        if rejected:
            raise SystemExit("Restricted files are tracked:\n" + "\n".join(rejected))
        hygiene_errors: list[str] = []
        for path in files:
            target = Path(path)
            if not target.is_file():
                continue
            hygiene_errors.extend(content_issues(path, target.read_text(encoding="utf-8", errors="replace")))
        if hygiene_errors:
            raise SystemExit("Repository privacy hygiene check failed:\n" + "\n".join(hygiene_errors))
        print("Tracked file boundaries and privacy hygiene passed.")
    if args.event:
        event = json.loads(args.event.read_text())
        if "pull_request" in event:
            title = event["pull_request"]["title"]
            if not TITLE.fullmatch(title):
                raise SystemExit(
                    "PR title must be English Conventional Commits with a scope, "
                    "for example: feat(todos): add due-date filters"
                )
            print("PR title passed.")
        else:
            print("PR title check does not apply to this event.")


if __name__ == "__main__":
    main()
