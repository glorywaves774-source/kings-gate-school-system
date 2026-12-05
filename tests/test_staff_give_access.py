"""Staff & HR records without a sign-in account can be given access in one click; the system makes the password."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def _staff(name, position, phone=''):
    with A.app.app_context():
        conn = A.db()
        cur = conn.execute("INSERT INTO school_records(module_key,title,payload_json) VALUES('staff',?,?)",
                           (name, json.dumps({'full_name': name, 'position': position, 'phone': phone, 'employment_status': 'Active'})))
        conn.commit(); return cur.lastrowid


def test_give_access_from_staff_records():
    add_user('ga_admin', 'Administrator'); ag = Agent('ga_admin'); tok = ag.token()
    kg1 = _staff('Bakicha Jeniffer', 'Class Teacher: Basic 3')
    nur = _staff('Obore Comfort', 'Class Teacher: Nursery', '0557399331')
    odd = _staff('Ama Cook', 'Kitchen')
    page = ag.get('/users').get_data(as_text=True)
    assert 'Staff without sign-in access' in page and 'Bakicha Jeniffer' in page and 'Ama Cook' in page
    r = ag.c.post(f'/users/from-staff/{kg1}', data={'_csrf': tok, 'role': 'Class Teacher'})
    assert r.status_code == 302 and '/install-link' in r.headers['Location']
    r2 = ag.c.post(f'/users/from-staff/{nur}', data={'_csrf': tok, 'role': 'Class Teacher'})
    with A.app.app_context():
        conn = A.db()
        u = conn.execute("SELECT * FROM users WHERE full_name='Bakicha Jeniffer'").fetchone()
        u2 = conn.execute("SELECT * FROM users WHERE full_name='Obore Comfort'").fetchone()
        rec = json.loads(conn.execute('SELECT payload_json FROM school_records WHERE id=?', (kg1,)).fetchone()[0])
    assert u['username'] == 'bakicha.jeniffer' and u['role'] == 'Class Teacher' and u['assigned_class'] == 'Basic 3' and u['must_change_password'] == 1
    assert u2['assigned_class'] == 'Nursery' and u2['phone'] == '233557399331' and rec['username'] == 'bakicha.jeniffer'
    page = ag.get('/users').get_data(as_text=True)
    panel = page.split('Staff without sign-in access')[1].split('System users')[0]
    assert 'Bakicha Jeniffer' not in panel and 'Ama Cook' in panel          # no longer listed
    # a role must be chosen when the position does not say
    r = ag.c.post(f'/users/from-staff/{odd}', data={'_csrf': tok, 'role': ''})
    assert 'Choose a role' in ag.get(r.headers['Location']).get_data(as_text=True)
    # a new password without sending: shown once in the message
    r = ag.c.post(f"/users/{u['id']}/install-link", data={'_csrf': tok, 'new_password': '1'})
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and 'Shown once' in body and 'Temporary password' in body
    again = ag.get(f"/users/{u['id']}/install-link").get_data(as_text=True)
    assert 'Shown once' not in again


def test_only_administrators():
    add_user('ga_head', 'Headteacher'); h = Agent('ga_head')
    assert h.c.post('/users/from-staff/1', data={'_csrf': h.token()}).status_code == 403
