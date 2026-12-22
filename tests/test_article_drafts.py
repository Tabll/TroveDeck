"""Working-copy isolation, quota, conflict recovery and immutable publication."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter.actions import invoke
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.membership import storage_totals
from knowledgecenter.models import ArticleDraft, Document, DocumentVersion, Job


def draft(user, library, **changes):
    return {"draft_id": str(uuid4()), "account_id": user, "expected_version": 0,
        "library_id": library, "title": "Working copy", "body": "<p>draft only</p>", **changes}


def target(row, user):
    return {"draft_id": row["id"], "account_id": user, "expected_version": row["version"]}


def test_draft_saves_unfinished_rich_content_without_indexing_and_counts_space(call, read, user):
    library = read("kb_list_libraries")["items"][0]["id"]
    data = draft(user, library, title="", body='<p> unfinished </p><img data-pending-id="pending" data-pending-source="https://example.org/p.png">')
    saved = call("article_save_draft", data).json()
    assert "body" not in saved and saved["version"] == 1
    restored = read("article_read_draft", {"draft_id": saved["id"], "account_id": user})
    assert restored["body"] == data["body"] and restored["title"] == ""
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Document)) == 0
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert storage_totals(db, user)["draft_bytes"] == len(data["body"].encode())
    assert call("kb_publish_draft", target(saved, user), ok=False).status_code == 422
    assert read("article_list_drafts")["total"] == 1


def test_draft_retries_are_idempotent_and_stale_writes_do_not_overwrite(call, read, user):
    data = draft(user, read("kb_list_libraries")["items"][0]["id"])
    key = str(uuid4())
    first = call("article_save_draft", data, key=key).json()
    assert call("article_save_draft", data, key=key).json() == first
    second = call("article_save_draft", {**data, "expected_version": 1, "body": "<p>other device</p>"}).json()
    assert call("article_save_draft", data, key=key, ok=False).json()["error"]["code"] == "draft_conflict"
    rejected = call("article_save_draft", {**data, "expected_version": 1, "body": "<p>stale tab</p>"}, ok=False)
    assert rejected.json()["error"]["code"] == "draft_conflict"
    assert read("article_read_draft", {"draft_id": first["id"], "account_id": user})["body"] == "<p>other device</p>"
    call("article_discard_draft", {**target(second, user), "library_id": data["library_id"]})
    assert call("article_save_draft", data, key=key, ok=False).json()["error"]["code"] == "draft_closed"
    assert call("article_save_draft", {**data, "expected_version": 0}, ok=False).json()["error"]["code"] == "draft_closed"
    assert not read("article_list_drafts")["items"]
    with transaction() as db:
        row = db.get(ArticleDraft, first["id"])
        assert row.body == row.title == row.source_url == "" and row.byte_size == 0


def test_drafts_are_owner_only_and_never_read_by_models(call, read, user, client):
    data = draft(user, read("kb_list_libraries")["items"][0]["id"])
    saved = call("article_save_draft", data).json()
    assert call("article_save_draft", {**data, "account_id": str(uuid4())}, ok=False).json()["error"]["code"] == "account_changed"
    with transaction() as db:
        foreign = Actor(str(uuid4()), "foreign", admin=True)
        assert invoke(db, foreign, "article_list_drafts", {})["total"] == 0
        with pytest.raises(Problem) as error:
            invoke(db, foreign, "article_read_draft", {"draft_id": saved["id"], "account_id": foreign.user_id})
        assert error.value.status == 404
        bot = Actor(user, "bot", kind="assistant", scopes={"kb:read": ["*"]}, delegated_action="article_read_draft")
        with pytest.raises(Problem):
            invoke(db, bot, "article_read_draft", {"draft_id": saved["id"], "account_id": user})
    client.cookies.clear()
    assert client.get("/api/v1/query/article_list_drafts").status_code == 401


def test_publish_is_atomic_retains_history_and_releases_only_its_draft_allocation(call, read, user):
    library = read("kb_list_libraries")["items"][0]["id"]
    first = call("article_save_draft", draft(user, library, search_enabled=False)).json()
    other = call("article_save_draft", draft(user, library, title="Other", body="<p>keep</p>")).json()
    result = call("kb_publish_draft", target(first, user)).json()
    doc = result["document"]
    assert not doc["search_enabled"] and result["draft"]["state"] == "published"
    assert call("kb_publish_draft", target(first, user)).json()["document"]["id"] == doc["id"]
    versions = read("kb_list_source_versions", {"document_id": doc["id"]})
    assert versions["total"] == 1 and versions["items"][0]["current"]
    assert read("kb_read_source_version", {"document_id": doc["id"], "version_id": versions["items"][0]["id"]})["article"]["body"] == "<p>draft only</p>"
    with transaction() as db:
        assert storage_totals(db, user)["draft_bytes"] == other["byte_size"]
        assert db.scalar(select(func.count()).select_from(Document)) == 1


def test_draft_can_be_saved_against_stale_base_but_cannot_publish_over_newer_original(call, read, user):
    library = read("kb_list_libraries")["items"][0]["id"]
    doc = call("kb_create_article", {"library_id": library, "title": "Base", "body": "<p>base</p>"}).json()
    saved = call("article_save_draft", draft(user, library, document_id=doc["id"], base_hash=doc["content_hash"], base_version=doc["lifecycle_version"])).json()
    current = call("kb_update_article", {"document_id": doc["id"], "expected_hash": doc["content_hash"], "expected_version": doc["lifecycle_version"], "title": "Newer", "body": "<p>newer</p>"}).json()
    assert read("article_read_draft", {"draft_id": saved["id"], "account_id": user})["base_changed"]
    assert call("kb_publish_draft", target(saved, user), ok=False).json()["error"]["code"] == "version_conflict"
    assert read("article_read_draft", {"draft_id": saved["id"], "account_id": user})["state"] == "active"
    assert read("kb_read_article", {"document_id": doc["id"]})["content_hash"] == current["content_hash"]


def test_draft_quota_cannot_be_bypassed_by_multiple_copies_and_shrinking_is_allowed(call, read, user, monkeypatch):
    from knowledgecenter import article_drafts
    monkeypatch.setattr(article_drafts, "entitlement", lambda *args: {"limits": {"storage_bytes": 80}})
    library = read("kb_list_libraries")["items"][0]["id"]
    data = draft(user, library, title="A", body="x" * 50, format="text")
    saved = call("article_save_draft", data).json()
    assert call("article_save_draft", draft(user, library, body="y" * 50), ok=False).json()["error"]["code"] == "draft_storage_quota"
    smaller = call("article_save_draft", {**data, "expected_version": saved["version"], "body": "x"}).json()
    assert smaller["byte_size"] == 2
    call("article_save_draft", draft(user, library, body="z" * 30))
    assert read("article_list_drafts")["total"] == 2


def test_drafts_survive_source_outage_and_failed_publication(call, read, user, monkeypatch):
    from knowledgecenter import articles
    data = draft(user, read("kb_list_libraries")["items"][0]["id"])
    def offline(*args, **kwargs):
        raise Problem("source_offline", "synthetic unavailable", 503)
    monkeypatch.setattr(articles, "current", offline)
    saved = call("article_save_draft", data).json()
    assert call("kb_publish_draft", target(saved, user), ok=False).status_code == 503
    restored = read("article_read_draft", {"draft_id": saved["id"], "account_id": user})
    assert restored["state"] == "active" and restored["body"] == data["body"]


def test_version_compare_restore_preserves_metadata_and_rejects_stale_confirmation(call, read, user):
    library = read("kb_list_libraries")["items"][0]["id"]
    first = call("kb_create_article", {"library_id": library, "title": "First", "body": "# Heading\n\nOld line", "format": "markdown", "search_enabled": False}).json()
    old_version = read("kb_list_source_versions", {"document_id": first["id"]})["items"][0]["id"]
    second = call("kb_update_article", {"document_id": first["id"], "expected_hash": first["content_hash"], "expected_version": first["lifecycle_version"], "title": "Second", "body": "# Heading\n\nNew line", "format": "markdown"}).json()
    difference = read("kb_compare_source_versions", {"document_id": first["id"], "before": old_version})
    assert difference["supported"] and difference["content_changed"] and not difference["truncated"]
    assert {"field": "title", "before": "First", "after": "Second"} in difference["metadata"]
    assert any(row["kind"] == "replace" and row["before"] == ["Old line"] for row in difference["blocks"])
    restore = {"document_id": first["id"], "version_id": old_version, "expected_hash": second["content_hash"], "expected_version": second["lifecycle_version"], "confirmed": True}
    assert call("kb_restore_source_version", {**restore, "confirmed": False}, ok=False).status_code == 422
    restored = call("kb_restore_source_version", restore).json()
    assert restored["title"] == "First" and restored["content_hash"] == first["content_hash"] and not restored["search_enabled"]
    assert restored["lifecycle_version"] > second["lifecycle_version"]
    assert call("kb_restore_source_version", restore, ok=False).status_code == 409
    versions = read("kb_list_source_versions", {"document_id": first["id"]})
    assert versions["total"] == 3 and versions["items"][0]["kind"] == "restore"
    assert sum(item["current"] for item in versions["items"]) == 1
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(DocumentVersion)) == 3


def test_history_permissions_original_download_and_trash_fences(call, read, user, client):
    library = read("kb_list_libraries")["items"][0]["id"]
    doc = call("kb_create_article", {"library_id": library, "title": "Secret draft scope", "body": "<p>only owner</p>"}).json()
    version = read("kb_list_source_versions", {"document_id": doc["id"]})["items"][0]["id"]
    response = client.get(f"/api/v1/documents/{doc['id']}/original", params={"source_version": version})
    for extra in ({"revision": "old"}, {"current": "true"}):
        assert client.get(f"/api/v1/documents/{doc['id']}/original", params={"source_version": version, **extra}).status_code == 422
    assert response.status_code == 200 and "attachment" in response.headers["content-disposition"]
    with transaction() as db:
        foreign = Actor(str(uuid4()), "foreign")
        with pytest.raises(Problem):
            invoke(db, foreign, "kb_read_source_version", {"document_id": doc["id"], "version_id": version})
    call("kb_trash_document", {"document_id": doc["id"], "expected_hash": doc["content_hash"], "expected_version": doc["lifecycle_version"]})
    assert client.get("/api/v1/query/kb_read_source_version", params={"params": json.dumps({"document_id": doc["id"], "version_id": version})}).status_code == 404
    assert client.get(f"/api/v1/documents/{doc['id']}/original", params={"source_version": version}).status_code == 404


def test_comparison_bounds_and_safe_rich_images():
    from knowledgecenter.document_versions import comparison_content
    lines, images, truncated = comparison_content({"format": "text", "body": "line\n" * 10000})
    assert len(lines) == 2000 and truncated and not images


def test_parallel_draft_saves_compare_versions_and_share_the_account_quota(call, read, user, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from knowledgecenter import article_drafts

    library = read('kb_list_libraries')['items'][0]['id']
    initial = draft(user, library, title='A', body='one', format='text')
    row = call('article_save_draft', initial).json()

    def run_pair(payloads):
        barrier = Barrier(2)
        def save(payload):
            barrier.wait(timeout=5)
            try:
                with transaction() as db:
                    return invoke(db, Actor(user, 'user:' + user), 'article_save_draft', payload, str(uuid4()))
            except Problem as error:
                return {'error': error.code}
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(save, payloads))

    responses = run_pair([{**initial, 'expected_version': row['version'], 'body': body} for body in ('first tab', 'second tab')])
    assert sum('error' not in result for result in responses) == 1
    assert next(result['error'] for result in responses if 'error' in result) == 'draft_conflict'
    monkeypatch.setattr(article_drafts, 'entitlement', lambda *args: {'limits': {'storage_bytes': 100}})
    responses = run_pair([draft(user, library, title='B', body='x' * 60, format='text') for _ in range(2)])
    assert sum('error' not in result for result in responses) == 1
    assert next(result['error'] for result in responses if 'error' in result) == 'draft_storage_quota'


def test_discard_before_delayed_first_save_creates_a_tombstone(call, read, user):
    data = draft(user, read('kb_list_libraries')['items'][0]['id'])
    call('article_discard_draft', {key: data[key] for key in ('draft_id', 'account_id', 'expected_version', 'library_id')})
    assert call('article_save_draft', data, ok=False).json()['error']['code'] == 'draft_closed'
    assert read('article_list_drafts')['total'] == 0


def test_rich_history_restores_images_and_metadata_without_resetting_workspace_settings(call, read):
    from knowledgecenter.article_content import pack_article
    from knowledgecenter.document_versions import comparison_content
    from knowledgecenter.models import Library
    from knowledgecenter.storage import library_key

    image = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
    library = read('kb_list_libraries')['items'][0]['id']
    parent = call('kb_create_article', {'library_id': library, 'title': 'Parent', 'body': '<p>parent</p>', 'search_enabled': False}).json()
    body = '<h2>Title</h2><table><tr><td>Cell</td></tr></table><img src="' + image + '" alt="diagram">'
    original = call('kb_create_article', {'library_id': library, 'parent_id': parent['id'], 'title': 'Rich original', 'source_url': 'https://example.org/original', 'body': body, 'search_enabled': False}).json()
    old = read('kb_list_source_versions', {'document_id': original['id']})['items'][0]['id']
    current = call('kb_update_article', {'document_id': original['id'], 'expected_hash': original['content_hash'], 'title': 'Rich newer', 'body': '<p>new content</p>'}).json()
    current = call('kb_update_document', {'document_id': current['id'], 'expected_hash': current['content_hash'], 'expected_version': current['lifecycle_version'], 'favorite': True, 'labels': ['keep'], 'search_enabled': False}).json()
    comparison = read('kb_compare_source_versions', {'document_id': original['id'], 'before': old})
    assert comparison['images_changed'] and comparison['image_count_before'] == 1 and comparison['image_count_after'] == 0
    assert 'data:image' not in json.dumps(comparison)
    restored = call('kb_restore_source_version', {'document_id': current['id'], 'version_id': old, 'expected_hash': current['content_hash'], 'expected_version': current['lifecycle_version'], 'confirmed': True}).json()
    assert restored['favorite'] and restored['labels'] == ['keep'] and restored['parent_id'] == parent['id'] and not restored['search_enabled']
    article = read('kb_read_article', {'document_id': restored['id']})
    assert '<table>' in article['body'] and image in article['body'] and article['source_url'] == 'https://example.org/original'
    versions = read('kb_list_source_versions', {'document_id': restored['id']})
    latest = versions['items'][0]['id']
    assert call('kb_restore_source_version', {'document_id': restored['id'], 'version_id': latest, 'expected_hash': restored['content_hash'], 'expected_version': restored['lifecycle_version'], 'confirmed': True}, ok=False).json()['error']['code'] == 'already_current'
    assert comparison_content({'format': 'html', 'body': '<p style="color:red">same</p>'})[0] == comparison_content({'format': 'html', 'body': '<p style="color:blue">same</p>'})[0]
    # Corruption is rejected instead of publishing a history label with unrelated bytes.
    from knowledgecenter.storage import current as active_store
    with transaction() as db:
        lib = db.get(Library, library)
        key = library_key(lib, ".versions/" + original["content_hash"] + "/original")
        store = active_store(db, write=True)
        store.put(key, pack_article('Corrupt', '', '<p>not the selected version</p>'))
    response = call('kb_restore_source_version', {'document_id': restored['id'], 'version_id': old, 'expected_hash': restored['content_hash'], 'expected_version': restored['lifecycle_version'], 'confirmed': True}, ok=False)
    assert response.status_code == 409


def test_publication_recovers_from_write_success_but_transaction_failure(call, read, user, monkeypatch):
    from knowledgecenter import articles
    library = read('kb_list_libraries')['items'][0]['id']
    doc = call('kb_create_article', {'library_id': library, 'title': 'Before interruption', 'body': 'before', 'format': 'text'}).json()
    data = draft(user, library, document_id=doc['id'], base_hash=doc['content_hash'], base_version=doc['lifecycle_version'], title='After interruption', body='after', format='text')
    working = call('article_save_draft', data).json()
    real_ingest = articles.ingest_path
    def fail(*args, **kwargs):
        raise Problem('synthetic_interruption', 'Synthetic interrupted commit', 503)
    monkeypatch.setattr(articles, 'ingest_path', fail)
    assert call('kb_publish_draft', target(working, user), ok=False).status_code == 503
    assert read('article_read_draft', {'draft_id': working['id'], 'account_id': user})['state'] == 'active'
    monkeypatch.setattr(articles, 'ingest_path', real_ingest)
    result = call('kb_publish_draft', target(working, user)).json()['document']
    assert result['id'] == doc['id'] and read('kb_read_article', {'document_id': doc['id']})['body'] == 'after'
    assert read('kb_list_source_versions', {'document_id': doc['id']})['total'] == 2


def test_legacy_parser_history_stays_available_and_hash_deduplicated(call, read, user):
    from knowledgecenter.models import Revision
    doc = call('kb_create_article', {'library_id': read('kb_list_libraries')['items'][0]['id'], 'title': 'Legacy', 'body': 'legacy content', 'format': 'text'}).json()
    with transaction() as db:
        from sqlalchemy import delete
        db.execute(delete(DocumentVersion).where(DocumentVersion.document_id == doc['id']))
        for suffix in ('model1', 'model2'):
            db.add(Revision(document_id=doc['id'], revision='legacy-' + suffix, content_hash=doc['content_hash'], parser_version='synthetic', model_revision='synthetic', chunk_count=0))
    history = read('kb_list_source_versions', {'document_id': doc['id']})
    assert history['total'] == 1 and history['items'][0]['kind'] == 'legacy' and history['current_id'] == 'current'
    old = read('kb_read_source_version', {'document_id': doc['id'], 'version_id': history['items'][0]['id']})
    assert old['article']['body'] == 'legacy content' and not old['title_known']


def test_purging_document_cleans_its_drafts_and_version_rows_only(call, read, user, monkeypatch):
    from datetime import timedelta

    from knowledgecenter import document_trash
    from knowledgecenter.models import now
    library = read('kb_list_libraries')['items'][0]['id']
    doc = call('kb_create_article', {'library_id': library, 'title': 'Purge synthetic', 'body': '<p>original</p>'}).json()
    working = call('article_save_draft', draft(user, library, document_id=doc['id'], base_hash=doc['content_hash'], base_version=doc['lifecycle_version'])).json()
    other = call('article_save_draft', draft(user, library)).json()
    trashed = call('kb_trash_document', {'document_id': doc['id'], 'expected_hash': doc['content_hash'], 'expected_version': doc['lifecycle_version']}).json()
    monkeypatch.setattr(document_trash, 'erase_vectors', lambda *args: None)
    call('kb_purge_document', {'document_id': doc['id'], 'expected_hash': trashed['content_hash'], 'expected_version': trashed['lifecycle_version'], 'confirmed': True})
    with transaction() as db:
        row = db.get(Document, doc['id'])
        if row:
            row.purge_after_at = now() - timedelta(seconds=1)
    document_trash.process_purge(doc['id'])
    with transaction() as db:
        assert db.get(Document, doc['id']) is None
        assert db.get(ArticleDraft, working['id']) is None
        assert db.get(ArticleDraft, other['id']) is not None
        assert not db.scalar(select(func.count()).select_from(DocumentVersion).where(DocumentVersion.document_id == doc['id']))
