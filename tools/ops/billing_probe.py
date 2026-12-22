"""Nonempty 0027→0028 and real public/vault role acceptance; disposable database only."""
import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from starlette.testclient import TestClient

from knowledgecenter import billing, billing_apple, integrations, membership, vault
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import BillingAccount, BillingTransaction, KeySlot, User, now

assert engine().url.database == 'kc_assistant_probe'
Path('/tmp/source').mkdir(exist_ok=True)
vault.save_private(Path('/tmp/machine.json'),{'format_version':1,'machine_key_id':str(uuid4()),'key':vault.encoded(os.urandom(32))})
config=Config('/app/alembic.ini')
command.upgrade(config,'0027')
owner=create_user('billing-probe','synthetic-billing-password')
other=create_user('billing-other','synthetic-billing-password')
with transaction(vault=True) as db:
    vault.initialize(db,owner,Path('/tmp/recovery.json'))
    keys_before=[(r.id,r.ciphertext) for r in db.scalars(select(KeySlot))]
with transaction() as db:
    db.get(User,other).is_admin=False
    before=db.scalar(text('SELECT to_jsonb(u) FROM users u WHERE id=:id'),{'id':owner})
    for sql in [
        'CREATE ROLE kc_probe_app LOGIN','CREATE ROLE kc_probe_vault LOGIN',
        'GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app,kc_probe_vault',
        'GRANT USAGE ON SCHEMA public TO kc_probe_app,kc_probe_vault',
        'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app',
        'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO kc_probe_app',
        'REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app','REVOKE CREATE ON SCHEMA public FROM PUBLIC',
        'GRANT USAGE ON SCHEMA vault TO kc_probe_vault',
        'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_probe_vault',
        'ALTER DEFAULT PRIVILEGES IN SCHEMA vault GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO kc_probe_vault',
        'GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_probe_vault',
    ]: db.execute(text(sql))
command.upgrade(config,'0028')
settings().database_url='postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe'
settings().vault_database_url='postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe'
engine().dispose();engine.cache_clear();vault_engine().dispose();vault_engine.cache_clear()
settings().environment='test'
with transaction() as db:
    assert db.scalar(text('SELECT to_jsonb(u) FROM users u WHERE id=:id'),{'id':owner})==before
    assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
    for name in ['billing_accounts','billing_products','billing_subscriptions','billing_orders','billing_events','billing_transactions','billing_quota_periods','account_contacts','account_challenges','mail_deliveries','public_rate_limits']:
        assert db.scalar(text("SELECT has_table_privilege(current_user,:name,'SELECT,INSERT,UPDATE,DELETE')"),{'name':name})
with transaction(vault=True) as db:
    assert keys_before==[(r.id,r.ciphertext) for r in db.scalars(select(KeySlot))]
    assert db.scalar(text("SELECT has_table_privilege(current_user,'vault.service_integrations','SELECT,INSERT,UPDATE,DELETE')"))
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.billing_transactions','SELECT')"))
actor=Actor(owner,'user:'+owner,admin=True)
integrations.save(actor,'mail',integrations.IntegrationInput(smtp_host='mail.example.com',smtp_username='probe',from_email='probe@example.com',smtp_password='synthetic-probe-only'),str(uuid4()))
assert integrations.get('mail',allow_disabled=True)['smtp_password']=='synthetic-probe-only'
with transaction() as db:
    plan=membership.save_plan(db,actor,membership.PlanInput(name='Probe VIP',limits=membership.Limits(token_limit=1000)))
    product=billing.save_product(db,actor,billing.ProductInput(provider='apple',external_id='cn.tabll.knowledgecenter.vip.monthly',plan_id=plan['id'],name='Probe monthly',amount='6',currency='CNY',enabled=True))
    account=billing.billing_account(db,owner);account.sandbox_enabled=True;token=account.apple_token
value=billing.VerifiedFact(provider='apple',transaction_id='1000000001',subscription_id='1000000001',product_id=product['external_id'],account_token=token,amount='6',currency='CNY',period_start=now()-timedelta(days=1),period_end=now()+timedelta(days=29),observed_at=now())
with TestClient(app,headers={'Origin':'http://testserver'}) as client:
    result=client.post('/api/v1/auth/login',json={'username':'billing-probe','password':'synthetic-billing-password'})
    result.raise_for_status();client.headers['X-CSRF-Token']=result.json()['csrf_token']
    with patch.object(billing_apple,'claim',lambda *_:[value]):
        for _ in range(2):
            response=client.post('/api/v1/billing/apple/claim',json={'signed_transaction':'synthetic-'*20})
            assert response.status_code==200,response.text
    assert client.get('/api/v1/billing').json()['transactions'][0]['amount']=='6.0000'
    assert client.get('/api/v1/membership').json()['entitlement']['kind']=='legacy'
    assert client.get('/api/v1/admin/billing').status_code==200
    client.cookies.clear()
    result=client.post('/api/v1/auth/login',json={'username':'billing-other','password':'synthetic-billing-password'})
    client.headers['X-CSRF-Token']=result.json()['csrf_token']
    assert client.get('/api/v1/billing').json()['transactions']==[]
    assert client.get('/api/v1/admin/billing').status_code==403
with transaction() as db:
    assert len(list(db.scalars(select(BillingTransaction))))==1
    assert db.get(BillingAccount,owner).sandbox_enabled
print(json.dumps({'schema_from':'0027','schema_to':'0028','nonempty_migration':True,'old_user_and_keys_unchanged':True,'role_split':True,'encrypted_integration':True,'sandbox_isolation':True,'transaction_idempotency':True,'cross_account_denied':True,'actual_provider_called':False}))
