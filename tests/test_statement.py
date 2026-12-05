"""Statements of account (running balance, credit) and bill write-offs."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_statement_and_write_off():
    sid = add_student('ST-1', 'Ama', 'Ledger', 'Basic 5'); other = add_student('ST-2', 'Not', 'Mine', 'Basic 5')
    with A.app.app_context():
        c = A.db()
        c.execute("INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date,created_at) VALUES('ST-I1',?,'2026','Term 1','Fees',1000,100,'2026-10-01','2026-09-10')", (sid,))
        c.execute("INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by) VALUES('ST-R1',?,500,'2026-09-20','Cash','ST-I1','x')", (sid,))
        c.commit()
    add_user('st_acct', 'Accountant'); add_user('st_teacher', 'Class Teacher', 'Basic 5')
    ag = Agent('st_acct'); tok = ag.token()
    with A.app.app_context():
        lines, bal = A.statement_lines(sid)
    assert bal == 400 and [l['kind'] for l in lines] == ['Bill', 'Discount', 'Payment']
    page = ag.get(f'/students/{sid}/statement').get_data(as_text=True)
    assert 'STATEMENT OF ACCOUNT' in page and 'Balance owed' in page and '400.00' in page and 'Write off part of a bill' in page
    r = ag.c.post('/invoices/ST-I1/write-off', data={'_csrf': tok, 'amount': '500', 'reason': 'Hardship approved'}, follow_redirects=True)
    assert b'at most' in r.data
    ag.c.post('/invoices/ST-I1/write-off', data={'_csrf': tok, 'amount': '150', 'reason': 'Hardship approved by Proprietor'})
    with A.app.app_context():
        lines, bal = A.statement_lines(sid)
        rows, tot = A._arrears_data()
    assert bal == 250 and any(l['kind'] == 'Write-off' and l['credit'] == 150 for l in lines)
    assert next(r for r in rows if r['student']['id'] == sid)['balance'] == 250
    assert Agent('st_teacher').get(f'/students/{sid}/statement').status_code == 403
    # a parent sees only their own child's statement
    with A.app.app_context():
        c = A.db(); pid = add_user('st_parent', 'Parent/Guardian', student_id=sid)
        c.execute('INSERT OR IGNORE INTO parent_children(user_id,student_id) VALUES(?,?)', (pid, sid)); c.commit()
    par = Agent('st_parent')
    assert par.get(f'/students/{sid}/statement').status_code == 200 and par.get(f'/students/{other}/statement').status_code == 403
    assert 'Write off part' not in par.get(f'/students/{sid}/statement').get_data(as_text=True)
