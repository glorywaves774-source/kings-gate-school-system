"""Choosing a class limits each page to that class's pupils, payments, invoices and records."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def cid(name):
    with A.app.app_context():
        return A.db().execute('SELECT id FROM classes WHERE name=?', (name,)).fetchone()['id']


def test_class_filter_everywhere():
    six = add_student('CF6', 'Sixer', 'Pupil', 'Basic 6'); seven = add_student('CF7', 'Sevener', 'Pupil', 'Basic 7')
    with A.app.app_context():
        c = A.db()
        for sid, n, amt in ((six, '6', 300), (seven, '7', 777)):
            c.execute("INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date) VALUES(?,?,'2026','Term 1','Fees',1000,0,'2000-01-01')", (f'CF-I{n}', sid))
            c.execute("INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by) VALUES(?,?,?,date('now'),'Cash',?,'x')", (f'CF-R{n}', sid, amt, f'CF-I{n}'))
            c.execute("INSERT INTO school_records(module_key,title,payload_json,student_id,class_name,event_date) VALUES('attendance',?,?,?,?,date('now'))",
                      (f'CF att {n}', json.dumps({'student_id': sid, 'class_name': f'Basic {n}', 'attendance_status': 'Present'}), sid, f'Basic {n}'))
        c.commit()
    b6 = cid('Basic 6')
    for role in ('Administrator', 'Accountant'):
        add_user(f'cf_{role}', role)
        ag = Agent(f'cf_{role}')
        fees = ag.get(f'/fees?class_id={b6}').get_data(as_text=True)
        assert 'CF-R6' in fees and 'CF-R7' not in fees and 'Showing <b>Basic 6</b> only' in fees
        inv = ag.get(f'/invoices?class_id={b6}').get_data(as_text=True)
        assert 'CF-I6' in inv and 'CF-I7' not in inv
        pick = ag.get(f'/fees/new?class_id={b6}').get_data(as_text=True)
        assert 'Sixer' in pick and 'Sevener' not in pick
        everyone = ag.get('/fees').get_data(as_text=True)
        assert 'CF-R6' in everyone and 'CF-R7' in everyone      # no class chosen: all classes
    ag = Agent('cf_Administrator')
    att = ag.get(f'/modules/attendance?class_id={b6}').get_data(as_text=True)
    assert 'CF att 6' in att and 'CF att 7' not in att
    csv = ag.get(f'/modules/attendance/export.csv?class_id={b6}').get_data(as_text=True)
    assert 'CF att 6' in csv and 'CF att 7' not in csv
    stud = ag.get(f'/students?class_id={b6}').get_data(as_text=True)
    assert 'CF6 · Sixer' in stud and 'CF7 · Sevener' not in stud    # the pupil dropdown follows the class
    assert ag.get('/fees?class_id=999999').status_code == 404


def test_teacher_cannot_filter_other_class():
    add_user('cf_ct', 'Class Teacher', 'Basic 6')
    ag = Agent('cf_ct')
    assert ag.get(f"/modules/attendance?class_id={cid('Basic 7')}").status_code == 403
    page = ag.get('/modules/attendance').get_data(as_text=True)
    assert 'CF att 7' not in page
