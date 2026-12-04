"""Dashboard shows a Fee arrears tile with the total still owed, for roles that see fees."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_arrears_tile():
    sid = add_student('AT1', 'Owe', 'Money', 'Basic 2')
    with A.app.app_context():
        c = A.db()
        c.execute("INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date) VALUES('AT-I1',?,'2026','Term 1','Fees',500,0,'2000-01-01')", (sid,))
        c.execute("INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by) VALUES('AT-R1',?,120,'2026-10-02','Cash','AT-I1','x')", (sid,))
        c.commit()
        _, totals = A._arrears_data()
    add_user('at_admin', 'Administrator'); add_user('at_teacher', 'Class Teacher', 'Basic 2')
    page = Agent('at_admin').get('/dashboard').get_data(as_text=True)
    assert 'Fee arrears' in page and f"GH₵ {totals['balance']:,.2f}" in page and 'overdue' in page and '/fees/arrears' in page
    assert totals['balance'] >= 380
    assert 'Fee arrears' not in Agent('at_teacher').get('/dashboard').get_data(as_text=True)


def test_accountant_sees_fee_tiles_on_fees_page():
    add_user('at_acct', 'Accountant')
    ag = Agent('at_acct')
    page = ag.get('/fees').get_data(as_text=True)
    assert 'Fee arrears' in page and 'Fees collected' in page and '/fees/arrears' in page
    assert ag.get('/dashboard').status_code == 200 and 'Fee arrears' in ag.get('/dashboard').get_data(as_text=True)   # Accountant has Proprietor-level access
