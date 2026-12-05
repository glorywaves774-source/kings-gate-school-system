"""Print one payslip or all of a month's payslips."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_print_one_and_all():
    add_user('pp_acct', 'Accountant'); ag = Agent('pp_acct'); tok = ag.token()
    ag.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Abena Print', 'position': 'Teacher', 'employment_status': 'Active', 'ssnit_number': 'C099', 'bank_name': 'GCB Bank', 'account_number': '1234'})
    for name, status in (('Abena Print', 'Approved'), ('Kojo Print', 'Paid'), ('Draft Print', 'Draft')):
        ag.c.post('/modules/payroll/new', data={'_csrf': tok, 'staff_name': name, 'pay_month': '2026-11', 'basic_salary': '2000', 'payroll_status': status})
    page = ag.get('/payroll/payslips?month=2026-11').get_data(as_text=True)
    assert page.count('payslip-sheet') == 2 and 'Abena Print' in page and 'Kojo Print' in page and 'Draft Print' not in page
    assert 'C099' in page and 'GCB Bank' in page and '1 draft payroll record is not included' in page and 'Print all 2 payslips' in page
    assert ag.get('/payroll/payslips?month=2026-11&drafts=1').get_data(as_text=True).count('payslip-sheet') == 3
    assert 'Print all payslips' in ag.get('/payroll/summary?month=2026-11').get_data(as_text=True)
    with A.app.app_context():
        rid = A.db().execute("SELECT id FROM school_records WHERE module_key='payroll' AND title LIKE 'Abena%' OR (module_key='payroll' AND payload_json LIKE '%Abena Print%')").fetchone()[0]
    assert 'data-autoprint' in ag.get(f'/payroll/{rid}/payslip?print=1').get_data(as_text=True)
    assert 'data-autoprint' not in ag.get(f'/payroll/{rid}/payslip').get_data(as_text=True)
    add_user('pp_teacher', 'Teacher'); assert Agent('pp_teacher').c.get('/payroll/payslips?month=2026-11').status_code == 403
