"""Synthetic subscription preview on 18067. No real provider keys or calls."""
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path('.local/billing-preview')
DATABASE = 'kc_subscriptions_preview_20261117'
os.environ.update(KB_DATABASE_URL=f'postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}',
    KB_ENVIRONMENT='test', KB_PUBLIC_BASE_URL='http://127.0.0.1:18067', KB_DATA_ROOT=str(ROOT),
    KB_SOURCE_ROOT=str(ROOT/'source'), KB_VAULT_MACHINE_KEY_FILE=str(ROOT/'vault-machine.json'),
    KB_SCHEDULER_ENABLED='false')


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select
    from knowledgecenter import billing, membership, vault
    from knowledgecenter.app import app
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import BillingEvent, User, now
    assert engine().url.database == DATABASE and engine().url.port == 15440
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    (ROOT/'source').mkdir(exist_ok=True)
    command.upgrade(Config('alembic.ini'),'head')
    with transaction() as db:
        present=db.scalar(select(User.id).limit(1))
    if present:
        return app
    vault.save_private(ROOT/'vault-machine.json',{'format_version':1,'machine_key_id':str(uuid4()),'key':vault.encoded(os.urandom(32))})
    owner=create_user('billing-preview','synthetic-billing-password')
    with transaction(vault=True) as db:
        vault.initialize(db,owner,ROOT/'recovery.json')
    with transaction() as db:
        actor=Actor(owner,'user:'+owner,admin=True)
        db.get(User,owner).display_name='订阅与账单演示'
        plan=membership.save_plan(db,actor,membership.PlanInput(name='VIP 专业版',description='合成沙盒套餐，仅用于界面验收',limits=membership.Limits(token_limit=1000000,storage_bytes=5*1024**3)))
        account=billing.billing_account(db,owner);account.sandbox_enabled=True
        product=billing.save_product(db,actor,billing.ProductInput(provider='apple',external_id='cn.tabll.knowledgecenter.vip.monthly',plan_id=plan['id'],name='VIP 月度订阅',amount='6.00',currency='CNY',enabled=True))
        start=now()-timedelta(days=5)
        billing.apply_fact(db,billing.VerifiedFact(provider='apple',transaction_id='10000000000001',subscription_id='10000000000001',product_id=product['external_id'],account_token=account.apple_token,amount='6',currency='CNY',period_start=start,period_end=start+timedelta(days=30),observed_at=now(),auto_renew=True))
        db.add(BillingEvent(provider='apple',external_id=str(uuid4()),kind='DID_RENEW',facts={},state='processed',finished_at=now()))
    return app


if __name__=='__main__':
    import uvicorn
    uvicorn.run(initialize(),host='127.0.0.1',port=18067,access_log=False)
