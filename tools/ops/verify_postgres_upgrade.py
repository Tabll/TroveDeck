"""Verify the cutover's lossless dump and role/ACL comparison using isolated synthetic data."""

import json
import time
from uuid import uuid4

import upgrade_postgres18 as upgrade


def main():
    names = []
    prefix = "kc-pg-upgrade-probe-" + uuid4().hex[:10]
    try:
        for major, image in ((17, "postgres:17.11-alpine"), (18, "postgres:18.6-alpine")):
            name = prefix + "-" + str(major)
            names.append(name)
            upgrade.run(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    name,
                    "--pull",
                    "never",
                    "--network",
                    "none",
                    "--memory",
                    "512m",
                    "--cpus",
                    "1",
                    "--tmpfs",
                    "/var/lib/postgresql/data" if major == 17 else "/var/lib/postgresql",
                    "-e",
                    "POSTGRES_USER=kc_owner",
                    "-e",
                    "POSTGRES_DB=knowledgecenter",
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    image,
                ]
            )
            upgrade.PG = name
            for _ in range(60):
                try:
                    upgrade.run(
                        [
                            "docker",
                            "exec",
                            name,
                            "psql",
                            "-h",
                            "127.0.0.1",
                            "-U",
                            "kc_owner",
                            "-d",
                            "knowledgecenter",
                            "-Atc",
                            "SELECT 1",
                        ]
                    )
                    break
                except RuntimeError:
                    time.sleep(0.25)
            else:
                raise RuntimeError("isolated_postgres_not_ready")
        upgrade.PG = names[0]
        upgrade.sql("""
            CREATE ROLE kc_app LOGIN PASSWORD 'synthetic-upgrade-probe';
            CREATE ROLE kc_vault LOGIN PASSWORD 'synthetic-upgrade-vault';
            CREATE ROLE kc_reader;
            GRANT kc_reader TO kc_app;
            CREATE SCHEMA vault;
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            REVOKE ALL ON DATABASE knowledgecenter FROM PUBLIC;
            GRANT CONNECT ON DATABASE knowledgecenter TO kc_app,kc_vault;
            GRANT USAGE ON SCHEMA public TO kc_app;
            GRANT USAGE ON SCHEMA vault TO kc_vault;
            CREATE TABLE public.entries(id uuid PRIMARY KEY,amount numeric(20,2),note jsonb,at timestamptz);
            CREATE TABLE vault.secrets(id int PRIMARY KEY,ciphertext bytea);
            INSERT INTO public.entries VALUES ('00000000-0000-0000-0000-000000000001',12.30,'{"text":"中文"}','2026-10-13T01:02:03+08');
            INSERT INTO vault.secrets VALUES (1,'\x01020304');
            GRANT SELECT,INSERT,UPDATE,DELETE ON public.entries TO kc_app;
            GRANT SELECT,INSERT,UPDATE,DELETE ON vault.secrets TO kc_vault;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO kc_reader;
        """)
        before = upgrade.fingerprint()
        dump = upgrade.run(
            [
                "docker",
                "exec",
                names[0],
                "pg_dump",
                "-U",
                "kc_owner",
                "-d",
                "knowledgecenter",
                "-Fc",
                "--create",
            ]
        )
        roles = upgrade.run(
            ["docker", "exec", names[0], "pg_dumpall", "-U", "kc_owner", "--roles-only"]
        ).replace(b"CREATE ROLE kc_owner;", b"")
        upgrade.run(
            [
                "docker",
                "exec",
                "-i",
                names[1],
                "psql",
                "-X",
                "-U",
                "kc_owner",
                "-d",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
            ],
            data=roles,
        )
        upgrade.run(
            [
                "docker",
                "exec",
                names[1],
                "psql",
                "-X",
                "-U",
                "kc_owner",
                "-d",
                "postgres",
                "-c",
                "DROP DATABASE knowledgecenter",
            ]
        )
        upgrade.run(
            [
                "docker",
                "exec",
                "-i",
                names[1],
                "pg_restore",
                "-U",
                "kc_owner",
                "-d",
                "postgres",
                "--create",
                "--exit-on-error",
            ],
            data=dump,
        )
        upgrade.PG = names[1]
        after = upgrade.fingerprint()
        assert before == after, [key for key in before if before[key] != after[key]]
        assert upgrade.sql("SELECT has_schema_privilege('kc_app','vault','USAGE')") == "f"
        assert upgrade.sql("SELECT has_table_privilege('kc_vault','vault.secrets','SELECT')") == "t"
        print(
            json.dumps(
                {
                    "passed": True,
                    "postgres17_to18": True,
                    "data_roles_password_hashes_acl_owners_identical": True,
                    "app_vault_isolation": True,
                }
            )
        )
    finally:
        for name in reversed(names):
            upgrade.run(["docker", "rm", "-f", name])


if __name__ == "__main__":
    main()
