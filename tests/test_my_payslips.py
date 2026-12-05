"""Staff see their own approved payslips, and only their own."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_my_payslips():
    add_user('mp_acct', 'Accountant'); acc = Agent('mp_acct'); tok = acc.token()
    add_user('mp_teacher', 'Teacher'); add_user('mp_cook', 'Storekeeper')
    acc.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Akosua Teacher', 'position': 'Teacher', 'employment_status': 'Active', 'username': 'mp_teacher', 'ssnit_number': 'C011'})
    acc.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Kwesi Store', 'position': 'Storekeeper', 'employment_status': 'Active'})
    for name, month, status in (('Akosua Teacher', '2026-10', 'Paid'), ('Akosua Teacher', '2026-11', 'Approved'), ('Akosua Teacher', '2026-12', 'Draft'), ('Kwesi Store', '2026-11', 'Approved')):
        acc.c.post('/modules/payroll/new', data={'_csrf': tok, 'staff_name': name, 'pay_month': month, 'basic_salary': '2000', 'payroll_status': status})
    with A.app.app_context():
        ids = {(r[0], r[1]): r[2] for r in A.db().execute("SELECT json_extract(payload_json,'$.staff_name'),json_extract(payload_json,'$.pay_month'),id FROM school_records WHERE module_key='payroll'")}
    t = Agent('mp_teacher')
    page = t.get('/my/payslips').get_data(as_text=True)
    assert '2026-10' in page and '2026-11' in page and '2026-12' not in page and 'Kwesi' not in page     # drafts hidden
    assert t.c.get(f"/payroll/{ids[('Akosua Teacher', '2026-11')]}/payslip").status_code == 200
    assert t.c.get(f"/payroll/{ids[('Akosua Teacher', '2026-12')]}/payslip").status_code == 404          # draft
    assert t.c.get(f"/payroll/{ids[('Kwesi Store', '2026-11')]}/payslip").status_code == 404             # someone else's
    assert 'not linked yet' in Agent('mp_cook').get('/my/payslips').get_data(as_text=True)               # name does not match the user
    add_user('mp_parent', 'Parent/Guardian'); assert Agent('mp_parent').c.get('/my/payslips').status_code == 403
    assert acc.c.get(f"/payroll/{ids[('Kwesi Store', '2026-11')]}/payslip").status_code == 200
