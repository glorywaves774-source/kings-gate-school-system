"""Offline mode, server side: pages marked for offline copies, fresh tokens for syncing, replayed changes saved once."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_pages_marked_for_offline_copy():
    uid = add_user('off_admin', 'Administrator')
    ag = Agent('off_admin')
    r = ag.get('/students')
    assert r.headers.get('X-KG-User') == str(uid) and r.headers.get('X-KG-Offline') == 'keep'
    assert ag.get('/admin/backup').headers.get('X-KG-Offline') is None
    assert A.app.test_client().get('/login').headers.get('X-KG-User') is None


def test_sync_token_requires_sign_in():
    assert A.app.test_client().get('/sync/token').status_code == 401
    uid = add_user('off_tok', 'Administrator'); ag = Agent('off_tok')
    j = ag.get('/sync/token').get_json()
    assert j['user'] == uid and len(j['csrf']) == 64


def test_replayed_change_saved_once_and_only_by_its_owner():
    uid = add_user('off_rep', 'Teacher'); other = add_user('off_other', 'Administrator')
    sid = add_student('OFF-1', 'Offline', 'Kid', 'Basic 3')
    add_user('off_admin2', 'Administrator'); ag = Agent('off_admin2')
    me = ag.get('/sync/token').get_json()
    data = {'_csrf': me['csrf'], 'name': 'Offline Class 9Z', 'stream': ''}
    hdr = {'X-Offline-Id': 'abc-123', 'X-Offline-User': str(me['user'])}
    r1 = ag.c.post('/classes', data=data, headers=hdr)
    assert r1.status_code == 200 and r1.get_json()['status'] == 'ok'
    r2 = ag.c.post('/classes', data=data, headers=hdr)
    assert r2.get_json()['status'] == 'duplicate'
    with A.app.app_context():
        assert A.db().execute("SELECT COUNT(*) FROM classes WHERE name='Offline Class 9Z'").fetchone()[0] == 1
    # a validation error comes back as an error with the message
    r3 = ag.c.post('/classes', data={'_csrf': me['csrf'], 'name': 'Offline Class 9Z'}, headers={'X-Offline-Id': 'abc-124', 'X-Offline-User': str(me['user'])})
    assert r3.get_json()['status'] == 'error' and 'already exists' in r3.get_json()['messages'][0][1]
    # a change made under another account is refused
    r4 = ag.c.post('/classes', data={'_csrf': me['csrf'], 'name': 'Sneaky'}, headers={'X-Offline-Id': 'abc-125', 'X-Offline-User': str(other)})
    assert r4.status_code == 409
    assert 'Content-Security-Policy' in r1.headers
