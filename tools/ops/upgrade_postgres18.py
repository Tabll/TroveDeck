"""One-way TroveDeck 17→18 cutover with a preserved 17 data directory.

Run only after loading verified release images and checking a fresh full NAS backup.
Data/roles are compared before writers restart. After writers start, never silently
roll back to the older database: new writes require an explicit recovery decision.
"""

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import pwd
import re
import subprocess
import tarfile
from pathlib import Path

ROOT = Path("/srv/knowledgecenter")
PG = "knowledgecenter-postgres-1"
IMAGES = ["knowledgecenter/service", "knowledgecenter/worker", "knowledgecenter/models"]
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    str(ROOT / "private/compose.env"),
    "-f",
    str(ROOT / "app/deploy/compose.yml"),
]


def run(args, *, data=None, timeout=180):
    result = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    if result.returncode:
        # Database errors can include row contents or role hashes. Retain no output in logs.
        raise RuntimeError("project_upgrade_command_failed: " + args[0])
    return result.stdout


def sql(query):
    return (
        run(
            [
                "docker",
                "exec",
                PG,
                "psql",
                "-X",
                "-U",
                "kc_owner",
                "-d",
                "knowledgecenter",
                "-v",
                "ON_ERROR_STOP=1",
                "-Atc",
                query,
            ]
        )
        .decode()
        .strip()
    )


def fingerprint():
    tables = json.loads(
        sql(
            "SELECT json_agg(tablename ORDER BY tablename) FROM "
            "(SELECT quote_ident(schemaname)||'.'||quote_ident(tablename) AS tablename "
            "FROM pg_tables WHERE schemaname IN ('public','vault')) t"
        )
    )
    result = {}
    for table in tables:
        result[table] = sql(
            "SELECT count(*)::text||':'||md5(coalesce(string_agg(h,'' ORDER BY h),'')) "
            "FROM (SELECT md5(row_to_json(t)::text) AS h FROM " + table + " t) q"
        )
    result["roles"] = sql(
        "SELECT md5(string_agg(row_to_json(r)::text,'' ORDER BY rolname)) FROM "
        "(SELECT rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,"
        "rolreplication,rolconnlimit,rolpassword,rolvaliduntil,rolbypassrls "
        "FROM pg_authid WHERE rolname !~ '^pg_' ORDER BY rolname) r"
    )
    result["table_acl"] = sql(
        "SELECT md5(string_agg(row_to_json(t)::text,'' ORDER BY table_schema,table_name,grantee,privilege_type)) "
        "FROM (SELECT table_schema,table_name,grantee,privilege_type,is_grantable "
        "FROM information_schema.table_privileges WHERE table_schema IN ('public','vault')) t"
    )
    result["schema_acl"] = sql(
        "SELECT md5(string_agg(row_to_json(t)::text,'' ORDER BY nspname)) FROM "
        "(SELECT nspname,nspowner::regrole::text AS owner,nspacl::text AS acl "
        "FROM pg_namespace WHERE nspname IN ('public','vault')) t"
    )
    result["owners"] = sql(
        "SELECT md5(string_agg(row_to_json(t)::text,'' ORDER BY schemaname,tablename)) FROM "
        "(SELECT schemaname,tablename,tableowner FROM pg_tables WHERE schemaname IN ('public','vault')) t"
    )
    result["default_acl"] = sql(
        "SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY owner,schema,kind),'')) FROM "
        "(SELECT defaclrole::regrole::text AS owner,coalesce(nspname,'') AS schema,defaclobjtype AS kind,"
        "defaclacl::text AS acl FROM pg_default_acl LEFT JOIN pg_namespace ON pg_namespace.oid=defaclnamespace) t"
    )
    result["database_acl"] = sql(
        "SELECT row_to_json(t)::text FROM (SELECT datdba::regrole::text AS owner,datacl::text AS acl,"
        "datcollate,datctype,datconnlimit FROM pg_database WHERE datname=current_database()) t"
    )
    result["memberships"] = sql(
        "SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY role,member),'')) FROM "
        "(SELECT roleid::regrole::text AS role,member::regrole::text AS member,admin_option,inherit_option,"
        "set_option FROM pg_auth_members WHERE roleid::regrole::text !~ '^pg_') t"
    )
    result["role_settings"] = sql(
        "SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY database,role),'')) FROM "
        "(SELECT coalesce(datname,'') AS database,coalesce(rolname,'') AS role,setconfig "
        "FROM pg_db_role_setting LEFT JOIN pg_database ON pg_database.oid=setdatabase "
        "LEFT JOIN pg_roles ON pg_roles.oid=setrole) t"
    )
    return result


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--release-sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if not args.apply or not re.fullmatch(r"[a-f0-9]{64}", args.release_sha256):
        raise ValueError("explicit_apply_and_verified_release_required")
    staging = (
        Path(os.environ["KC_STAGE_DIR"])
        if os.environ.get("KC_STAGE_DIR")
        else Path(pwd.getpwnam(os.environ["SUDO_USER"]).pw_dir) if os.environ.get("SUDO_USER") else Path.home()
    )
    if args.release.resolve().parent != staging.resolve() or sha(args.release) != args.release_sha256:
        raise ValueError("release_integrity_error")
    if (ROOT / "data/postgres18").exists() or int(sql("SHOW server_version_num")) // 10000 != 17:
        raise ValueError("fresh_postgres18_directory_and_live_postgres17_required")
    if sql("SELECT version_num FROM alembic_version") != "0007":
        raise ValueError("unexpected_schema")
    checkpoint = json.loads((ROOT / "reports/nas-backup-verification.json").read_text())
    if checkpoint.get("status") != "success" or dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(
        checkpoint["completed_at"]
    ) > dt.timedelta(hours=1):
        raise ValueError("fresh_verified_full_checkpoint_required")
    for directory in ("backups", "nas/backup"):
        if sha(ROOT / directory / checkpoint["filename"]) != checkpoint["sha256"]:
            raise ValueError("checkpoint_readback_mismatch")
    for image in [name + ":deps" for name in IMAGES] + ["postgres:18.6-alpine"]:
        inspected = json.loads(run(["docker", "image", "inspect", image]))[0]
        if inspected["Architecture"] != "amd64":
            raise ValueError("amd64_release_image_required")
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    stage = ROOT / "private" / ("dependencies-before-" + stamp)
    stage.mkdir(mode=0o700)
    report = {
        "status": "started",
        "stage": str(stage),
        "checkpoint": checkpoint["filename"],
        "release_sha256": args.release_sha256,
        "phase": "prepare",
        "writers_started": False,
    }
    with (ROOT / "private/backup.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tarfile.open(stage / "app.tar.gz", "x:gz") as archive:
            archive.add(ROOT / "app", arcname="app")
        report["old_images"] = {}
        for image in IMAGES:
            active = image + ":0.1.0"
            identity = run(["docker", "image", "inspect", "--format", "{{.Id}}", active]).decode().strip()
            report["old_images"][active] = identity
            run(["docker", "tag", identity, image + ":before-" + stamp])
        stopped, replaced = False, False
        try:
            report["phase"] = "quiesce_and_dump"
            stopped = True
            run(COMPOSE + ["stop", "kb-worker", "kb-service"])
            before = fingerprint()
            (stage / "fingerprint-before.json").write_text(json.dumps(before, indent=2))
            (stage / "postgres.dump").write_bytes(
                run(
                    [
                        "docker",
                        "exec",
                        PG,
                        "pg_dump",
                        "-U",
                        "kc_owner",
                        "-d",
                        "knowledgecenter",
                        "-Fc",
                        "--create",
                    ]
                )
            )
            roles = run(["docker", "exec", PG, "pg_dumpall", "-U", "kc_owner", "--roles-only"]).decode()
            if roles.count("CREATE ROLE kc_owner;") != 1:
                raise ValueError("unexpected_owner_role_export")
            # The new cluster already has its bootstrap owner; retain every ALTER/GRANT,
            # including exact role password hashes, but do not CREATE that owner twice.
            (stage / "roles.sql").write_text(roles.replace("CREATE ROLE kc_owner;", ""))
            run(COMPOSE + ["stop", "postgres"])
            with tarfile.open(args.release) as archive:
                members = archive.getmembers()
                allowed = {
                    "pyproject.toml",
                    "LICENSE",
                    "uv.lock",
                    "src",
                    "alembic.ini",
                    "migrations",
                    "deploy",
                    "services",
                    ".dockerignore",
                    "web",
                }
                if any(
                    Path(m.name).is_absolute()
                    or ".." in Path(m.name).parts
                    or Path(m.name).parts[0] not in allowed
                    or ".local" in Path(m.name).parts
                    or not (m.isdir() or m.isfile())
                    for m in members
                ):
                    raise ValueError("release_outside_project_whitelist")
                replaced = True
                archive.extractall(ROOT / "app", filter="data")
            for image in IMAGES:
                run(["docker", "tag", image + ":deps", image + ":0.1.0"])
            report["phase"] = "new_database_restore"
            run(
                COMPOSE
                + [
                    "up",
                    "-d",
                    "--no-deps",
                    "--no-build",
                    "--pull",
                    "never",
                    "--wait",
                    "--wait-timeout",
                    "120",
                    "postgres",
                ]
            )
            run(
                [
                    "docker",
                    "exec",
                    "-i",
                    PG,
                    "psql",
                    "-X",
                    "-U",
                    "kc_owner",
                    "-d",
                    "knowledgecenter",
                    "-v",
                    "ON_ERROR_STOP=1",
                ],
                data=(stage / "roles.sql").read_bytes(),
            )
            run(
                [
                    "docker",
                    "exec",
                    PG,
                    "psql",
                    "-X",
                    "-U",
                    "kc_owner",
                    "-d",
                    "postgres",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    "DROP DATABASE knowledgecenter",
                ]
            )
            run(
                [
                    "docker",
                    "exec",
                    "-i",
                    PG,
                    "pg_restore",
                    "-U",
                    "kc_owner",
                    "-d",
                    "postgres",
                    "--create",
                    "--exit-on-error",
                ],
                data=(stage / "postgres.dump").read_bytes(),
                timeout=600,
            )
            after = fingerprint()
            (stage / "fingerprint-after.json").write_text(json.dumps(after, indent=2))
            if before != after or int(sql("SHOW server_version_num")) // 10000 != 18:
                raise ValueError("database_or_role_comparison_failed")
            report["data_and_permissions_identical"] = True
            report["tables_verified"] = sum("." in name for name in before)
            run(
                [
                    "docker",
                    "exec",
                    PG,
                    "vacuumdb",
                    "-U",
                    "kc_owner",
                    "-d",
                    "knowledgecenter",
                    "--analyze-in-stages",
                ],
                timeout=600,
            )
            report["phase"] = "start_new_runtime"
            run(
                COMPOSE
                + [
                    "up",
                    "-d",
                    "--no-deps",
                    "--no-build",
                    "--pull",
                    "never",
                    "--wait",
                    "--wait-timeout",
                    "240",
                    "kb-models",
                ],
                timeout=300,
            )
            # Once this flag is set, failures must preserve the new database and its writes.
            report["writers_started"] = True
            run(
                COMPOSE
                + [
                    "up",
                    "-d",
                    "--no-deps",
                    "--no-build",
                    "--pull",
                    "never",
                    "--wait",
                    "--wait-timeout",
                    "180",
                    "kb-service",
                    "kb-worker",
                ],
                timeout=240,
            )
            report.update(
                status="success",
                phase="complete",
                postgres_version=sql("SHOW server_version"),
                schema=sql("SELECT version_num FROM alembic_version"),
            )
        except Exception:
            report["status"] = "failed"
            if stopped and not report["writers_started"]:
                if replaced:
                    run(COMPOSE + ["stop", "postgres", "kb-models"])
                    with tarfile.open(stage / "app.tar.gz") as archive:
                        archive.extractall(ROOT, filter="data")
                    for image in IMAGES:
                        run(["docker", "tag", image + ":before-" + stamp, image + ":0.1.0"])
                    run(
                        COMPOSE
                        + [
                            "up",
                            "-d",
                            "--no-deps",
                            "--no-build",
                            "--pull",
                            "never",
                            "--wait",
                            "--wait-timeout",
                            "240",
                            "postgres",
                            "kb-models",
                        ],
                        timeout=300,
                    )
                else:
                    run(COMPOSE + ["start", "--wait", "--wait-timeout", "120", "postgres"])
                run(
                    COMPOSE + ["start", "--wait", "--wait-timeout", "180", "kb-service", "kb-worker"],
                    timeout=240,
                )
                report["rollback_before_writes"] = True
            raise
        finally:
            report["finished_at"] = dt.datetime.now(dt.UTC).isoformat()
            (stage / "report.json").write_text(json.dumps(report, indent=2))
            (ROOT / "reports/dependency-upgrade.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
