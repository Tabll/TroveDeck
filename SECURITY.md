# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **TroveDeck**, please **do not** open a public GitHub issue with exploit details.

Instead, report it privately via GitHub Security Advisories (**Security → Advisories → Report a vulnerability**) on this repository, including:

- Affected component (`kb-service`, `kb-worker`, `web`, `ios`, `android`, `deploy`, or `migrations`)
- Reproduction steps or proof of concept
- Impact assessment and any suggested mitigation

## Security Architecture & Boundaries

TroveDeck is designed as a self-hosted personal data workbench with explicit defense-in-depth boundaries:

- **Role separation**: PostgreSQL separates schema owner (`kc_owner`), application runtime (`kc_app`), and encrypted vault access (`kc_vault`).
- **Credential isolation**: The vault machine key is mounted only into `kb-service`. Credential plaintext never enters Qdrant vectors, application logs, search indexes, or default MCP directory responses.
- **Worker isolation**: `kb-worker` receives read-only source mounts and has no database credentials or vault machine key.
- **Encrypted backups**: Backup envelopes use streaming KCB1 (`X25519` + `HKDF-SHA256` + `AES-256-GCM`) with integrity verification. Restore disables external integrations, revokes old sessions/MCP tokens, fences interrupted AI runs, and pauses automated schedules by default.
- **Out-of-band secrets**: Never commit `.env`, `.local/`, SSH keys, TLS private keys, Apple `.p8` keys, recovery files, or server inventories into Git.

## Self-Hosting Hardening Checklist

1. Terminate TLS at your reverse proxy and configure `KB_PUBLIC_BASE_URL` and `KB_TRUSTED_PROXY_CIDRS` accurately.
2. Block `/internal/` at the reverse proxy (see [deploy/nginx.conf](deploy/nginx.conf)).
3. Keep `/srv/knowledgecenter/private/` at `0700` and secret files at `0600`.
4. Store offline backup decryption keys and per-user vault recovery files separately from backup archives.
5. Disable open self-registration in admin settings if your instance is intended for private use only.
