"""Exercise real CIFS upload/scan/offline recovery in disposable project-only resources."""

import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path("/srv/knowledgecenter")
PROBE = r'''
import hashlib, json, logging, os, time
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import Library, Document
from knowledgecenter.knowledge import PARSER_VERSION, CHUNK_VERSION
from knowledgecenter.embedding import chunk_id
from knowledgecenter import worker
logging.disable(logging.CRITICAL)
configuration=Config('/release/alembic.ini')
configuration.set_main_option('script_location','/release/migrations')
command.upgrade(configuration,'head')
create_user('nas-probe','synthetic-nas-verification-password')
settings().worker_token_file.write_text('synthetic-nas-verification-worker')
headers={'Authorization':'Bearer synthetic-nas-verification-worker'}
with transaction() as db:
    library=db.scalar(select(Library))
    library_id,directory,source_id=library.id,library.directory,library.source_id
payload='NAS 合成资料：原件发布后核对摘要，离线不删除。'.encode()
with TestClient(app) as client:
    result=client.post('/api/v1/auth/login',json={'username':'nas-probe','password':'synthetic-nas-verification-password'})
    assert result.status_code==200
    client.headers['X-CSRF-Token']=result.json()['csrf_token']
    key=str(uuid4())
    def upload():
        return client.post('/api/v1/libraries/'+library_id+'/upload',files={'file':('nas-probe.txt',payload)},headers={'Idempotency-Key':key})
    first=upload()
    assert first.status_code==200,first.status_code
    document_id=first.json()['id']
    assert upload().json()['id']==document_id
    path=settings().source_root/directory/'nas-probe.txt'
    assert path.read_bytes()==payload
    os.utime(path,(time.time()-10,time.time()-10))
    def call(route,data=None):
        url='/internal/v1/'+route
        result=client.get(url,headers=headers) if data is None else client.post(url,headers=headers,json=data)
        assert result.status_code==200,result.status_code
        return result.json()
    with patch.object(worker,'call',call):
        worker.scan()
    with transaction() as db:
        assert db.get(Library,library_id).online
    checksum=hashlib.sha256(payload).hexdigest()
    revision=hashlib.sha256((checksum+PARSER_VERSION+CHUNK_VERSION+settings().embedding_revision).encode()).hexdigest()
    job=call('jobs/claim',{})['job']
    assert job and job['library_id']==library_id
    published=call('jobs/publish',{'job_id':job['id'],'lease_token':job['lease_token'],
        'content_hash':checksum,'revision':revision,'model_revision':settings().embedding_revision,
        'chunks':[{'id':chunk_id(document_id,revision,0),'text':payload.decode(),'location':{'line_start':1}}]})
    assert published['ok']
    assert (settings().source_root/directory/'.versions'/checksum/'original').read_bytes()==payload
    original='/api/v1/documents/'+document_id+'/original'
    assert client.get(original).content==payload
    marker=settings().source_root/'.kb-storage-id'
    held=marker.with_name('.kb-storage-id-offline-probe')
    marker.rename(held)
    try:
        assert upload().status_code==503
        assert client.get(original).status_code==503
        for _ in range(4):
            with patch.object(worker,'call',call):
                worker.scan()
            with transaction() as db:
                generation=db.get(Library,library_id).scan_generation
            scan=call('scan',{'scan_id':str(uuid4()),'library_id':library_id,'source_id':source_id,'scan_generation':generation,'healthy':True,'files':[]})
            assert scan['paused']
        with transaction() as db:
            doc=db.get(Document,document_id)
            assert doc.deleted_at is None and doc.missing_scans==0
    finally:
        held.rename(marker)
    with patch.object(worker,'call',call):
        worker.scan()
    assert client.get(original).content==payload
    assert client.get('/api/v1/system/status').json()['source_available']
    # Rich HTML originals carry image bytes through the same NAS archive and restore path.
    from io import BytesIO
    from PIL import Image
    from knowledgecenter.article_content import image_data
    from knowledgecenter.parsers import parse
    image=BytesIO()
    Image.new('RGB',(8,8),(40,80,60)).save(image,'PNG')
    embedded=image_data(image.getvalue())
    body='<h2>图文版本</h2><p style="color:#39704d">正文与图片一起归档</p><img alt="合成图片" src="'+embedded+'">'
    rich={'library_id':library_id,'title':'nas-rich-probe','source_url':'','body':body,'format':'html'}
    rich_key=str(uuid4())
    def article_write(action,payload,key):
        result=client.post('/api/v1/commands/'+action,json=payload,headers={'Idempotency-Key':key})
        assert result.status_code==200,result.status_code
        return result.json()
    first_article=article_write('kb_create_article',rich,rich_key)
    assert article_write('kb_create_article',rich,rich_key)['id']==first_article['id']
    rich_path=settings().source_root/directory/first_article['source_path']
    old_bytes=rich_path.read_bytes()
    assert embedded.encode() in old_bytes
    assert any('正文与图片一起归档' in chunk['text'] for chunk in parse(rich_path))
    changed={k:v for k,v in rich.items() if k!='library_id'}
    changed.update(document_id=first_article['id'],expected_hash=first_article['content_hash'],body=body+'<p>继续编辑</p>')
    updated=article_write('kb_update_article',changed,str(uuid4()))
    assert updated['id']==first_article['id'] and updated['content_hash']!=first_article['content_hash']
    archived=settings().source_root/directory/'.versions'/first_article['content_hash']/'original'
    assert archived.read_bytes()==old_bytes
    reread=client.get('/api/v1/query/kb_read_article',params={'params':json.dumps({'document_id':updated['id']})})
    assert reread.status_code==200 and embedded in reread.json()['body'] and '继续编辑' in reread.json()['body']
    stale=client.post('/api/v1/commands/kb_update_article',json={**changed,'body':'<p>stale</p>'},headers={'Idempotency-Key':str(uuid4())})
    assert stale.status_code==409
    marker.rename(held)
    try:
        offline=client.post('/api/v1/commands/kb_create_article',json={**rich,'title':'offline-must-not-save'},headers={'Idempotency-Key':str(uuid4())})
        assert offline.status_code==503
    finally:
        held.rename(marker)
    assert not (settings().source_root/directory/'offline-must-not-save.html').exists()
    # Recycle-bin verification uses this disposable database, NAS folder and index only.
    from knowledgecenter.knowledge import qdrant
    from qdrant_client import models as qm
    index=qdrant()
    for _ in range(30):
        try:
            index.get_collections()
            break
        except Exception:
            time.sleep(1)
    extra=article_write('kb_create_article',{**rich,'title':'nas-bulk-second'},str(uuid4()))
    extra_path=settings().source_root/directory/extra['source_path']
    index.create_collection('trash-probe',vectors_config=qm.VectorParams(size=2,distance=qm.Distance.COSINE))
    index.upsert('trash-probe',[qm.PointStruct(id=str(uuid4()),vector=[1.0,0.0],payload={'document_id':doc})
                              for doc in [document_id,updated['id'],extra['id']]],wait=True)
    def change(doc):
        return {'document_id':doc['id'],'expected_version':doc['lifecycle_version'],'expected_hash':doc['content_hash']}
    def query(name,data):
        response=client.get('/api/v1/query/'+name,params={'params':json.dumps(data)})
        assert response.status_code==200,response.status_code
        return response.json()
    moved=article_write('kb_trash_document',change(updated),str(uuid4()))
    assert client.get('/api/v1/documents/'+updated['id']+'/original').status_code==404
    assert embedded in query('kb_read_trashed_document',{'document_id':updated['id']})['article']['body']
    os.utime(rich_path,(time.time()-10,time.time()-10))
    with patch.object(worker,'call',call):
        worker.scan()
    assert len(query('kb_list_documents',{'library_id':library_id})['items'])==2
    restored=article_write('kb_restore_document',change(moved),str(uuid4()))
    assert restored['id']==updated['id'] and embedded in query('kb_read_article',{'document_id':updated['id']})['body']
    def batch(docs,**extra):
        return {'documents':[change(doc) for doc in docs],**extra}
    moved=article_write('kb_trash_documents',batch([restored,extra]),str(uuid4()))['items']
    restored_batch=article_write('kb_restore_documents',batch(moved),str(uuid4()))['items']
    assert len(restored_batch)==2 and extra_path.is_file()
    assert embedded in query('kb_read_article',{'document_id':updated['id']})['body']
    moved=article_write('kb_trash_documents',batch(restored_batch),str(uuid4()))['items']
    marker.rename(held)
    try:
        article_write('kb_purge_documents',batch(moved,confirmed=True),str(uuid4()))
        assert rich_path.is_file() and extra_path.is_file()
        pending=query('kb_list_trash',{'library_id':library_id})['items']
        assert len(pending)==2 and all(doc['purge_error']=='source_offline' for doc in pending)
    finally:
        held.rename(marker)
    article_write('kb_purge_documents',batch(pending,confirmed=True),str(uuid4()))
    assert not rich_path.exists() and not extra_path.exists() and archived.read_bytes()==old_bytes
    assert not query('kb_list_trash',{'library_id':library_id})['items']
    points,_=index.scroll('trash-probe')
    assert len(points)==1 and points[0].payload['document_id']==document_id
    with patch.object(worker,'call',call):
        worker.scan()
    assert len(query('kb_list_documents',{'library_id':library_id})['items'])==1
    assert client.get(original).content==payload
    index.close()
print(json.dumps({'real_nas_upload_readback':True,'upload_idempotency':True,'worker_scan':True,'nas_version_archive_readback':True,
 'missing_marker_returns_503':True,'offline_scans_do_not_delete':True,'recovery_resumes_same_document':True, 'rich_article_image_archive':True, 'rich_article_reopen_edit':True,
 'rich_article_conflict_preserves_original':True, 'rich_article_offline_no_write':True, 'rich_article_parser_text':True,
 'trash_scan_fenced':True, 'trash_restore_rich_original':True, 'purge_offline_resumes':True,
 'purge_real_qdrant_and_nas':True, 'batch_trash_restore_and_purge':True, 'purge_preserves_other_document_and_archive':True}))
'''


def run(args, **kwargs):
    return subprocess.run(args, capture_output=True, check=True, timeout=180, **kwargs)


def main():
    os.umask(0o077)
    prefix = "kc-nas-probe-" + uuid4().hex[:12]
    source = ROOT / "nas/source" / ("." + prefix)
    identity = str(uuid4())
    report = {"status": "started", "isolated_database": True, "live_database_modified": False}
    containers, network_created = [], False
    source.mkdir()
    (source / ".kb-storage-id").write_text(identity)
    try:
        with tempfile.TemporaryDirectory(prefix=prefix, dir=ROOT / "private") as work:
            folder = Path(work)
            script = folder / "probe.py"
            script.write_text(PROBE)
            script.chmod(0o644)
            release = folder / "release"
            release.mkdir(mode=0o755)
            shutil.copytree(ROOT / "app/migrations", release / "migrations")
            shutil.copyfile(ROOT / "app/alembic.ini", release / "alembic.ini")
            # The host code archive may retain restricted directory modes. This copy
            # contains only migration source, no live configuration or credentials.
            for path in [release, *release.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
            run(["docker", "network", "create", "--internal", "--label", "knowledgecenter.nas-probe", prefix])
            network_created = True
            pg = prefix + "-pg"
            containers.append(pg)
            run(["docker", "run", "-d", "--name", pg, "--pull", "never", "--network", prefix,
                 "--network-alias", "postgres", "--memory", "512m", "--cpus", "0.5",
                 "--tmpfs", "/var/lib/postgresql", "-e", "POSTGRES_USER=kc_nas_probe",
                 "-e", "POSTGRES_DB=kc_nas_probe", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
                 "postgres:18.6-alpine"])
            for _ in range(40):
                ready = subprocess.run(["docker", "exec", pg, "pg_isready", "-h", "127.0.0.1", "-U", "kc_nas_probe"],
                                       capture_output=True)
                if ready.returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("probe_database_not_ready")
            index = prefix + "-index"
            containers.append(index)
            run(["docker", "run", "-d", "--name", index, "--pull", "never", "--network", prefix,
                 "--network-alias", "index", "--memory", "512m", "--cpus", "0.5",
                 "--tmpfs", "/qdrant/storage", "qdrant/qdrant:v1.19.2"])
            probe = prefix + "-app"
            containers.append(probe)
            result = run([
                "docker", "run", "--name", probe, "--pull", "never", "--network", prefix,
                "--read-only", "--memory", "768m", "--cpus", "0.75", "--pids-limit", "100",
                "--tmpfs", "/tmp:size=64m", "-v", str(source) + ":/source",
                "-v", str(script) + ":/probe.py:ro", "-v", str(release) + ":/release:ro",
                "-e", "KB_ENVIRONMENT=test", "-e", "KB_PUBLIC_BASE_URL=http://testserver",
                "-e", "KB_DATABASE_URL=postgresql+psycopg://kc_nas_probe@postgres/kc_nas_probe",
                "-e", "KB_DATA_ROOT=/tmp", "-e", "KB_SOURCE_ROOT=/source", "-e", "KB_STORAGE_MODE=nas",
                "-e", "KB_SOURCE_STORAGE_ID=" + identity, "-e", "KB_WORKER_TOKEN_FILE=/tmp/worker-token",
                "-e", "KB_QDRANT_URL=http://index:6333",
                "knowledgecenter/worker:0.1.0", "python", "/probe.py",
            ], text=True)
            report.update(json.loads(result.stdout.strip().splitlines()[-1]))
            readonly = run(["docker", "exec", "knowledgecenter-kb-worker-1", "python", "-c",
                           "from pathlib import Path; import errno; "
                           "p=Path('/data/source/.readonly-probe');\n"
                           "try:\n p.open('x').close(); p.unlink(); raise RuntimeError('worker_can_write')\n"
                           "except OSError as e:\n assert e.errno in (errno.EROFS,errno.EACCES)\n"
                           "print('worker_readonly_verified')"], text=True)
            report["worker_readonly"] = readonly.stdout.strip() == "worker_readonly_verified"
            report["status"] = "success"
    except subprocess.CalledProcessError as error:
        report.update(status="failed", error_type=type(error).__name__)
        # This output contains only disposable probe records; keep it restricted for diagnosis.
        (ROOT / "private/nas-probe-error.log").write_bytes(
            error.stderr.encode() if isinstance(error.stderr, str) else error.stderr or b"")
        raise RuntimeError("NAS probe failed; inspect restricted probe log") from None
    finally:
        cleanup_ok = True
        for name in reversed(containers):
            result = subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            cleanup_ok = cleanup_ok and result.returncode == 0
        if network_created:
            cleanup_ok = subprocess.run(["docker", "network", "rm", prefix], capture_output=True).returncode == 0 and cleanup_ok
        # Only this invocation's uniquely named synthetic NAS directory is removed.
        shutil.rmtree(source)
        report.update(completed_at=dt.datetime.now(dt.UTC).isoformat(), temporary_resources_removed=cleanup_ok)
        if not cleanup_ok:
            report["status"] = "failed"
        (ROOT / "reports/nas-runtime-verification.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    if report["status"] != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
