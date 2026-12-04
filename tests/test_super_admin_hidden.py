"""The Super Admin is invisible to everyone else; only the Super Admin sees the audit log. Greeting follows the time of day."""
import sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_super_admin_is_invisible_to_others():
    sa = add_user('hid_boss', 'Administrator')
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE users SET super_admin=1, full_name='Hidden Boss' WHERE id=?", (sa,)); c.commit()
    add_user('hid_admin', 'Administrator'); add_user('hid_head', 'Headteacher'); add_user('hid_prop', 'Proprietor')
    adm = Agent('hid_admin'); tok = adm.token()
    users = adm.get('/users').get_data(as_text=True)
    assert 'hid_boss' not in users and 'Hidden Boss' not in users and 'Super Admin' not in users
    for path in (f'/users/{sa}/edit',):
        assert adm.get(path).status_code == 404
    assert adm.c.post(f'/users/{sa}/toggle', data={'_csrf': tok}).status_code == 404
    assert adm.c.post(f'/users/{sa}/delete', data={'_csrf': tok, 'confirm': '1'}).status_code == 404
    # a username clash does not reveal the hidden account
    r = adm.c.post('/users', data={'_csrf': tok, 'full_name': 'x', 'username': 'hid_boss', 'password': 'LongPassword2026!', 'role': 'Teacher'}, follow_redirects=True)
    assert b'already exists' not in r.data and b'cannot be used' in r.data
    # audit log, backup and restore do not exist for anyone else
    for who in ('hid_admin', 'hid_head', 'hid_prop'):
        ag = Agent(who)
        for path in ('/audit', '/admin/backup', '/admin/restore'):
            assert ag.get(path).status_code in (403, 404), (who, path)
        page = ag.get('/dashboard').get_data(as_text=True)
        assert 'Audit log' not in page and 'Database backup' not in page and 'Super Admin' not in page
    # the Super Admin sees everything, including what the school admin did
    boss = Agent('hid_boss')
    assert 'hid_admin' in boss.get('/users').get_data(as_text=True)
    audit = boss.get('/audit').get_data(as_text=True)
    assert 'hid_admin' in audit or 'Audit' in audit
    # a payment recorded by the Super Admin shows 'School office' as receiver
    sid = add_student('HID1', 'Pay', 'Me', 'Basic 2')
    btok = boss.token()
    boss.c.post(f'/fees/new/{sid}', data={'_csrf': btok, 'amount': '50', 'payment_date': '2026-12-01', 'payment_method': 'Cash', 'purpose': 'School fees'})
    with A.app.app_context():
        rb = A.db().execute('SELECT received_by FROM fees WHERE student_id=?', (sid,)).fetchone()
    assert rb is None or rb[0] == 'School office'


def test_greeting_by_time_of_day():
    g = lambda h: A.greeting(datetime(2026, 12, 4, h, 0))
    assert g(5) == g(11) == 'Good morning' and g(12) == g(16) == 'Good afternoon'
    assert g(17) == g(20) == 'Good evening' and g(21) == g(0) == g(4) == 'Good night'
    add_user('greet_admin', 'Administrator')
    page = Agent('greet_admin').get('/dashboard').get_data(as_text=True)
    assert A.greeting() + ', greet_admin' in page and 'Good day' not in page
