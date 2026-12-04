"""Only a Super Admin can delete a wrongly entered payment; totals recalculate and the audit log keeps the details."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def add_fee(receipt, sid, amount):
    with A.app.app_context():
        c = A.db()
        cur = c.execute("INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by) VALUES(?,?,?,?,?,?,?)",
                        (receipt, sid, amount, '2026-12-01', 'Cash', 'School fees', 'Test'))
        c.commit(); return cur.lastrowid


def fee_exists(fid):
    with A.app.app_context():
        return A.db().execute('SELECT 1 FROM fees WHERE id=?', (fid,)).fetchone() is not None


def test_super_admin_deletes_wrong_payment():
    sid = add_student('FDX1', 'Kofi', 'Wrong', 'Primary 1')
    with A.app.app_context():
        sid = A.db().execute("SELECT id FROM students WHERE admission_no='FDX1'").fetchone()['id']
    fid = add_fee('RFD-0001', sid, 1500)
    sa = add_user('fd_super', 'Administrator')
    with A.app.app_context():
        A.db().execute('UPDATE users SET super_admin=1 WHERE id=?', (sa,)); A.db().commit()
    add_user('fd_admin', 'Administrator'); add_user('fd_acct', 'Accountant')

    # plain admin and accountant: no form, and the route refuses
    for u in ('fd_admin', 'fd_acct'):
        ag = Agent(u); tok = ag.token()
        assert 'Delete payment' not in ag.get(f'/receipts/{fid}').get_data(as_text=True)
        r = ag.c.post(f'/receipts/{fid}/delete', data={'_csrf': tok, 'confirm': '1', 'reason': 'typo in amount'})
        assert r.status_code == 403 and fee_exists(fid)

    ag = Agent('fd_super'); tok = ag.token()
    assert 'Delete payment' in ag.get(f'/receipts/{fid}').get_data(as_text=True)
    ag.c.post(f'/receipts/{fid}/delete', data={'_csrf': tok, 'confirm': '1', 'reason': ''})
    assert fee_exists(fid)  # reason required
    ag.c.post(f'/receipts/{fid}/delete', data={'_csrf': tok, 'reason': 'typo in amount'})
    assert fee_exists(fid)  # confirmation required
    r = ag.c.post(f'/receipts/{fid}/delete', data={'_csrf': tok, 'confirm': '1', 'reason': 'typo in amount'}, follow_redirects=True)
    assert not fee_exists(fid) and b'RFD-0001' in r.data
    with A.app.app_context():
        log = A.db().execute("SELECT details FROM audit_log WHERE entity='fee' AND action='delete' ORDER BY id DESC").fetchone()['details']
    assert 'RFD-0001' in log and '1500.00' in log and 'typo in amount' in log


def test_mobile_money_receipt_cannot_be_deleted():
    with A.app.app_context():
        sid = A.db().execute("SELECT id FROM students WHERE admission_no='FDX1'").fetchone()['id']
    fid = add_fee('RFD-0002', sid, 200)
    with A.app.app_context():
        c = A.db(); c.execute("INSERT INTO momo_payments(reference,student_id,invoice_no,amount,phone,network,status,fee_id) VALUES('ref-fd',?,?,200,'0240000000','MTN','success',?)", (sid, 'INV-X', fid)); c.commit()
    ag = Agent('fd_super'); tok = ag.token()
    ag.c.post(f'/receipts/{fid}/delete', data={'_csrf': tok, 'confirm': '1', 'reason': 'trying anyway'})
    assert fee_exists(fid)
