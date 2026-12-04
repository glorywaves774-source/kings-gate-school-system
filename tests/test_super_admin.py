"""Super Admin: full Administrator access, and the only role that manages Administrator and Super Admin accounts."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401

NEW_PW = 'LongPassword2026!'


def make_super(username):
    uid = add_user(username, 'Administrator')
    with A.app.app_context():
        A.db().execute('UPDATE users SET super_admin=1 WHERE id=?', (uid,)); A.db().commit()
    return uid


def row(username):
    with A.app.app_context():
        return A.db().execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()


def test_bootstrap_promotes_initial_admin():
    import sqlite3
    with A.app.app_context():
        c = A.db(); c.execute('UPDATE users SET super_admin=0'); c.commit()
    add_user('admin', 'Administrator')
    conn = sqlite3.connect(A.DB_PATH); A._ensure_super_admin(conn); conn.commit(); conn.close()
    assert row('admin')['super_admin'] == 1


def test_super_admin_creates_admins_and_super_admins():
    make_super('sa_boss')
    ag = Agent('sa_boss'); tok = ag.token()
    page = ag.get('/users').get_data(as_text=True)
    assert '<option>Super Admin</option>' in page and 'role-chip">Super Admin' in page
    ag.c.post('/users', data={'_csrf': tok, 'full_name': 'New SA', 'username': 'sa_new', 'password': NEW_PW, 'role': 'Super Admin'})
    ag.c.post('/users', data={'_csrf': tok, 'full_name': 'New Admin', 'username': 'ad_new', 'password': NEW_PW, 'role': 'Administrator'})
    assert row('sa_new')['role'] == 'Administrator' and row('sa_new')['super_admin'] == 1
    assert row('ad_new')['role'] == 'Administrator' and row('ad_new')['super_admin'] == 0
    # full administrator access still works
    assert ag.get('/classes').status_code == 200 and ag.get('/audit').status_code == 200


def test_plain_admin_cannot_manage_admin_accounts():
    add_user('pa_plain', 'Administrator'); add_user('pa_other', 'Administrator'); make_super('pa_super')
    ag = Agent('pa_plain'); tok = ag.token()
    page = ag.get('/users').get_data(as_text=True)
    assert '<option>Super Admin</option>' not in page and '<option>Administrator</option>' not in page
    r = ag.c.post('/users', data={'_csrf': tok, 'full_name': 'x', 'username': 'pa_sneaky', 'password': NEW_PW, 'role': 'Super Admin'}, follow_redirects=True)
    assert b'cannot create Administrator accounts' in r.data and row('pa_sneaky') is None
    ag.c.post('/users', data={'_csrf': tok, 'full_name': 'x', 'username': 'pa_sneaky2', 'password': NEW_PW, 'role': 'Administrator'})
    assert row('pa_sneaky2') is None
    for target in ('pa_other', 'pa_super'):
        tid = row(target)['id']
        ag.c.post(f'/users/{tid}/toggle', data={'_csrf': tok})
        ag.c.post(f'/users/{tid}/delete', data={'_csrf': tok, 'confirm': '1'})
        ag.c.post(f'/users/{tid}/edit', data={'_csrf': tok, 'full_name': 'hacked', 'username': target, 'role': 'Teacher'})
        r = row(target); assert r['active'] == 1 and r['full_name'] == target and r['role'] == 'Administrator'
    # a teacher cannot be promoted to Administrator by a plain admin
    tid = add_user('pa_teacher', 'Teacher')
    ag.c.post(f'/users/{tid}/edit', data={'_csrf': tok, 'full_name': 'pa_teacher', 'username': 'pa_teacher', 'role': 'Administrator'})
    assert row('pa_teacher')['role'] == 'Teacher'
    # can still edit their own name
    me = row('pa_plain')['id']
    ag.c.post(f'/users/{me}/edit', data={'_csrf': tok, 'full_name': 'Plain Renamed', 'username': 'pa_plain'})
    assert row('pa_plain')['full_name'] == 'Plain Renamed' and row('pa_plain')['role'] == 'Administrator'


def test_last_super_admin_is_protected():
    with A.app.app_context():
        c = A.db(); c.execute('UPDATE users SET super_admin=0'); c.commit()
    make_super('ls_only'); make_super('ls_second')
    ag = Agent('ls_second'); tok = ag.token()
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE users SET super_admin=0 WHERE username='ls_second'"); c.commit()
    # ls_second is now a plain admin and cannot touch ls_only; restore and test as super
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE users SET super_admin=1 WHERE username='ls_second'"); c.commit()
    # demote ls_second via ls_only so ls_only is the last one
    ag2 = Agent('ls_only'); tok2 = ag2.token()
    sid = row('ls_second')['id']
    ag2.c.post(f'/users/{sid}/edit', data={'_csrf': tok2, 'full_name': 'ls_second', 'username': 'ls_second', 'role': 'Administrator'})
    assert row('ls_second')['super_admin'] == 0
    oid = row('ls_only')['id']
    # ls_second (plain admin now) can't demote, suspend or delete the last Super Admin
    ag.c.post(f'/users/{oid}/toggle', data={'_csrf': tok}); ag.c.post(f'/users/{oid}/delete', data={'_csrf': tok, 'confirm': '1'})
    assert row('ls_only')['active'] == 1 and row('ls_only')['super_admin'] == 1
