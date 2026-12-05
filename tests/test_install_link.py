"""New users get an install link, sent by WhatsApp, SMS or email."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401
from werkzeug.security import check_password_hash


def test_create_user_then_send_install_link(monkeypatch):
    add_user('il_admin', 'Administrator'); adm = Agent('il_admin')
    r = adm.c.post('/users', data={'_csrf': adm.token(), 'full_name': 'Efua Mensah', 'username': 'efua.mensah', 'role': 'Teacher', 'password': 'Temporary-Pass-2026',
                                   'phone': '024 400 0123', 'email': 'efua@example.com'})
    assert '/install-link' in r.headers['Location']                       # straight to the install-link page
    page = adm.get(r.headers['Location']).get_data(as_text=True)
    assert '/install?u=efua.mensah' in page and 'wa.me/233244000123' in page and '<svg class="qr"' in page and 'Temporary-Pass' not in page
    sent = {}
    monkeypatch.setattr(A.INT, 'send_sms', lambda pairs: sent.__setitem__('sms', pairs) or [{'ok': True, 'ref': 'S1'}])
    monkeypatch.setattr(A.INT, 'send_email', lambda to, subject, text: sent.__setitem__('email', (to, text)) or True)
    with A.app.app_context(): uid = A.db().execute("SELECT id FROM users WHERE username='efua.mensah'").fetchone()[0]
    r = adm.c.post(f'/users/{uid}/install-link', data={'_csrf': adm.token(), 'phone': '0244000123', 'email': 'efua@example.com', 'by_sms': '1'}, follow_redirects=True)
    assert 'Install link sent by SMS' in r.get_data(as_text=True) and 'Your password: the temporary one' in sent['sms'][0][1]
    r = adm.c.post(f'/users/{uid}/install-link', data={'_csrf': adm.token(), 'phone': '0244000123', 'email': 'efua@example.com', 'by_email': '1'}, follow_redirects=True)
    assert 'Install link sent by Email' in r.get_data(as_text=True) and sent['email'][0] == 'efua@example.com'
    r = adm.c.post(f'/users/{uid}/install-link', data={'_csrf': adm.token(), 'phone': '0244000123', 'by_sms': '1', 'new_password': '1'}, follow_redirects=True)
    body = r.get_data(as_text=True)
    assert 'Install link sent by SMS' in body and 'new temporary password' in body
    msg = sent['sms'][0][1]
    assert sent['sms'][0][0] == '233244000123' and '/install?u=efua.mensah' in msg and 'Temporary password:' in msg
    pw = msg.split('Temporary password: ')[1].split(' ')[0]
    with A.app.app_context():
        row = A.db().execute("SELECT password_hash,must_change_password FROM users WHERE id=?", (uid,)).fetchone()
    assert check_password_hash(row[0], pw) and row[1] == 1
    # the public install page and the prefilled sign-in
    c = A.app.test_client()
    assert 'Add to Home Screen' in c.get('/install?u=efua.mensah').get_data(as_text=True)
    assert 'value="efua.mensah"' in c.get('/login?u=efua.mensah').get_data(as_text=True)
    add_user('il_teacher', 'Teacher'); assert Agent('il_teacher').c.get(f'/users/{uid}/install-link').status_code == 403
