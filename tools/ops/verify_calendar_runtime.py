"""Exercise actual service lifecycle scheduling in an isolated, disposable server database."""

import datetime as dt
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path("/srv/knowledgecenter")
PROBE = r"""
import asyncio, json, logging, subprocess, sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from knowledgecenter.app import app
from knowledgecenter.actions import invoke
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction
from knowledgecenter.models import Book, ScheduleRun, Salary
logging.disable(logging.CRITICAL)
restarted = '--verify-restart' in sys.argv
state_path = Path('/tmp/calendar-probe-state.json')
if restarted:
    state = json.loads(state_path.read_text())
    user, source, target, schedule = (state[key] for key in ('user', 'source', 'target', 'schedule'))
else:
    command.upgrade(Config('/app/alembic.ini'),'head')
    user=create_user('calendar-probe','synthetic-calendar-probe-password')
    actor=Actor(user,'user:'+user)
    with transaction() as db:
        book=db.scalar(select(Book.id))
        source=invoke(db,actor,'finance_create_account',{'book_id':book,'name':'Synthetic source','opening_date':'2026-01-01','opening_balance':'100.00'},'source')['id']
        target=invoke(db,actor,'finance_create_account',{'book_id':book,'name':'Synthetic benefit','benefit_kind':'medical','opening_balance':'25.00','opening_date':'2026-01-01'},'target')['id']
        start=(datetime.now(UTC)+timedelta(seconds=2)).replace(tzinfo=None,microsecond=0).isoformat()
        config={'book_id':book,'account_id':source,'base_salary':'1000.00','benefits':[{'kind':'medical','employee_base':'1000.00','employer_base':'1000.00','employee_rate':'1.234','employer_rate':'0.678','employee_credit_rate':'50','employer_credit_rate':'100','credit_account_id':target}]}
        schedule=invoke(db,actor,'calendar_save_schedule',{'definition':{'title':'Synthetic lifecycle salary','start_at':start,'timezone':'UTC','repeat':'monthly','action_kind':'salary','salary':config}},'schedule')
        db.execute(text('CREATE ROLE kc_calendar_app LOGIN'))
        db.execute(text('GRANT CONNECT ON DATABASE kc_calendar_probe TO kc_calendar_app'))
        db.execute(text('GRANT USAGE ON SCHEMA public TO kc_calendar_app'))
        db.execute(text('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_calendar_app'))
        db.execute(text('REVOKE CREATE ON SCHEMA public FROM PUBLIC'))
    state_path.write_text(json.dumps({'user':user,'source':source,'target':target,'schedule':schedule}))
actor=Actor(user,'user:'+user)
# Run the lifecycle with the same limited public-schema privileges as the live app.
settings().database_url='postgresql+psycopg://kc_calendar_app@postgres/kc_calendar_probe'
engine().dispose(); engine.cache_clear()
async def main():
    async with app.router.lifespan_context(app):
        if restarted:
            await asyncio.sleep(1)
        else:
            for _ in range(45):
                with transaction() as db:
                    done=db.scalar(select(ScheduleRun).where(ScheduleRun.schedule_id==schedule['id']))
                    if done:
                        assert done.state=='success'
                        break
                await asyncio.sleep(1)
            else:
                raise AssertionError('lifecycle scheduler did not execute')
    if not restarted:
        # MCP's lifespan manager is one-shot. A real restart needs a fresh interpreter.
        subprocess.run([sys.executable, '/probe.py', '--verify-restart'], check=True)
        return
    with transaction() as db:
        runs=db.scalars(select(ScheduleRun)).all()
        assert len(runs)==1 and runs[0].result['transaction_ids']==[]
        salary=db.get(Salary,runs[0].result['salary_id'])
        assert salary.state=='pending'
        balances={r['id']:r['balance'] for r in invoke(db,actor,'finance_list_accounts',{})['items']}
        assert balances[source]=='100.00' and balances[target]=='25.00'
        assert db.scalar(text("SELECT current_user"))=='kc_calendar_app'
        assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
        config={**salary.config,'net_override':'980.00','adjustment_note':'Synthetic payroll adjustment'}
        confirmed=invoke(db,actor,'finance_confirm_salary',{'salary_id':salary.id,'expected_version':salary.version,'title':salary.title,'period':salary.period,'pay_date':salary.pay_date.isoformat(),'config':config},'confirm')
        assert len(confirmed['transactions'])==1
        tx=invoke(db,actor,'finance_get_transaction',{'transaction_id':confirmed['transactions'][0]['id']})
        assert len(tx['postings'])==3
    with transaction() as db:
        balances={r['id']:r['balance'] for r in invoke(db,actor,'finance_list_accounts',{})['items']}
        assert balances[source]=='1080.00' and balances[target]=='37.95'
        invoke(db,actor,'finance_change_salary',{'salary_id':confirmed['id'],'expected_version':confirmed['version'],'operation':'reverse','reason':'Synthetic reversal','business_date':datetime.now(UTC).date().isoformat()},'reverse')
    with transaction() as db:
        balances={r['id']:r['balance'] for r in invoke(db,actor,'finance_list_accounts',{})['items']}
        assert balances[source]=='100.00' and balances[target]=='25.00'
    print(json.dumps({'lifecycle_scheduler':True,'restart_exactly_once':True,'limited_app_role':True,'no_vault_access':True,'three_postings_batch':True,'prefill_without_posting':True,'human_confirmation':True,'exact_salary_balances':True,'atomic_reversal':True,'schema_revision':'0008'}))
asyncio.run(main())
"""


def checked(args, **kwargs):
    return subprocess.run(args, capture_output=True, check=True, timeout=120, **kwargs)


def main():
    os.umask(0o077)
    prefix = "kc-calendar-probe-" + uuid4().hex[:12]
    containers, network_created = [], False
    report = {"status": "started", "isolated_database": True, "live_database_modified": False}
    try:
        for image in ("postgres:18.6-alpine", "knowledgecenter/service:0.1.0"):
            architecture = checked(["docker", "image", "inspect", "--format", "{{.Architecture}}", image])
            if architecture.stdout.strip() != b"amd64":
                raise RuntimeError("The server probe requires verified linux/amd64 images")
        with tempfile.TemporaryDirectory(prefix=prefix, dir=ROOT / "private") as directory:
            script = Path(directory) / "probe.py"
            script.write_text(PROBE)
            script.chmod(0o644)
            checked(
                [
                    "docker",
                    "network",
                    "create",
                    "--internal",
                    "--label",
                    "knowledgecenter.calendar-probe",
                    prefix,
                ]
            )
            network_created = True
            pg = prefix + "-pg"
            containers.append(pg)
            checked(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    pg,
                    "--pull",
                    "never",
                    "--network",
                    prefix,
                    "--network-alias",
                    "postgres",
                    "--memory",
                    "512m",
                    "--cpus",
                    "0.5",
                    "--tmpfs",
                    "/var/lib/postgresql",
                    "-e",
                    "POSTGRES_USER=kc_calendar_probe",
                    "-e",
                    "POSTGRES_DB=kc_calendar_probe",
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    "postgres:18.6-alpine",
                ]
            )
            for _ in range(60):
                result = subprocess.run(
                    ["docker", "exec", pg, "pg_isready", "-h", "127.0.0.1", "-U", "kc_calendar_probe"],
                    capture_output=True,
                )
                if not result.returncode:
                    break
                state = checked(["docker", "inspect", "--format", "{{.State.Running}}", pg])
                if state.stdout.strip() != b"true":
                    diagnostics = subprocess.run(["docker", "logs", pg], capture_output=True)
                    (ROOT / "private/calendar-probe-database.log").write_bytes(
                        diagnostics.stdout + diagnostics.stderr
                    )
                    raise RuntimeError("Isolated database exited during startup")
                time.sleep(1)
            else:
                diagnostics = subprocess.run(["docker", "logs", pg], capture_output=True)
                (ROOT / "private/calendar-probe-database.log").write_bytes(
                    diagnostics.stdout + diagnostics.stderr
                )
                report.update(status="failed", phase="isolated_database_startup")
                raise RuntimeError("Isolated database was not ready")
            app = prefix + "-app"
            containers.append(app)
            result = checked(
                [
                    "docker",
                    "run",
                    "--name",
                    app,
                    "--pull",
                    "never",
                    "--network",
                    prefix,
                    "--read-only",
                    "--memory",
                    "768m",
                    "--cpus",
                    "0.75",
                    "--pids-limit",
                    "100",
                    "--tmpfs",
                    "/tmp:size=64m",
                    "-v",
                    str(script) + ":/probe.py:ro",
                    "-e",
                    "KB_ENVIRONMENT=development",
                    "-e",
                    "KB_PUBLIC_BASE_URL=http://testserver",
                    "-e",
                    "KB_DATABASE_URL=postgresql+psycopg://kc_calendar_probe@postgres/kc_calendar_probe",
                    "-e",
                    "KB_DATA_ROOT=/tmp/data",
                    "-e",
                    "KB_SOURCE_ROOT=/tmp/source",
                    "knowledgecenter/service:0.1.0",
                    "python",
                    "/probe.py",
                ],
                text=True,
            )
            report.update(json.loads(result.stdout.strip().splitlines()[-1]), status="success")
    except subprocess.CalledProcessError as error:
        report.update(status="failed", error_type=type(error).__name__)
        (ROOT / "private/calendar-probe-error.log").write_bytes(
            error.stderr.encode() if isinstance(error.stderr, str) else error.stderr or b""
        )
        raise RuntimeError("Calendar probe failed; inspect restricted synthetic probe log") from None
    except Exception as error:
        report.update(status="failed", error_type=type(error).__name__)
        raise
    finally:
        cleanup = True
        for name in reversed(containers):
            cleanup = (
                subprocess.run(["docker", "rm", "-f", name], capture_output=True).returncode == 0 and cleanup
            )
        if network_created:
            cleanup = (
                subprocess.run(["docker", "network", "rm", prefix], capture_output=True).returncode == 0
                and cleanup
            )
        report.update(temporary_resources_removed=cleanup, completed_at=dt.datetime.now(dt.UTC).isoformat())
        if not cleanup:
            report["status"] = "failed"
        (ROOT / "reports/calendar-runtime-verification.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    if report["status"] != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
